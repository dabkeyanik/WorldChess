"""Friends, game invites, and SSE friends stream."""

import asyncio
import json
import uuid

from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..auth import require_user
from ..models.users import User
from ..rate_limit import limiter
from ..state import user_db, coordination
from ..repositories.coordination import wait_for_event

router = APIRouter(prefix='/friends', tags=['friends'])

_TICKET_TTL = 30   # seconds
_FRIENDS_CHANNEL = "notify:friends:{uid}"


def _notify(uid: str):
    """Push a friends-update event to any active SSE subscriber for this user."""
    coordination.publish(_FRIENDS_CHANNEL.format(uid=uid))


def _snapshot(user: User) -> dict:
    return {
        'friends': user_db.get_friends(user.id),
        'incoming_requests': user_db.get_pending_requests(user.id),
        'outgoing_requests': user_db.get_outgoing_requests(user.id),
        'invites': user_db.get_pending_invites(user.id),
    }


_PRESENCE_RECHECK = 20  # seconds between online-status checks on a quiet stream


def _online_ids(snapshot: dict) -> frozenset:
    return frozenset(f['id'] for f in snapshot['friends'] if f['online'])


async def _event_wait(channel: str, after_id: int, timeout: float):
    return await wait_for_event(coordination, channel, after_id, timeout)


@router.post('/sse-ticket')
async def get_sse_ticket(user: User = Depends(require_user)):
    """Issue a short-lived, single-use ticket that authorises one SSE connection."""
    ticket = str(uuid.uuid4())
    coordination.issue_ticket(ticket, 'friends', {'uid': user.id}, _TICKET_TTL)
    return {'ticket': ticket}


@router.get('/stream')
async def friends_stream(request: Request, ticket: str = ''):
    entry = coordination.consume_ticket(ticket, 'friends')
    if not entry:
        raise HTTPException(401, 'Invalid or expired ticket')
    user = user_db.get_user_by_id(entry['uid'])
    if not user:
        raise HTTPException(401, 'User not found')
    uid = user.id
    channel = _FRIENDS_CHANNEL.format(uid=uid)

    async def gen():
        cursor = await asyncio.to_thread(coordination.latest_event_id, channel)
        snapshot = _snapshot(user)
        online = _online_ids(snapshot)
        yield f'data: {json.dumps(snapshot)}\n\n'
        while True:
            if await request.is_disconnected(): break
            event_id = await _event_wait(channel, cursor, timeout=_PRESENCE_RECHECK)
            if event_id is not None:
                cursor = event_id
            fresh = user_db.get_user_by_id(uid)
            if not fresh:
                yield ': keepalive\n\n'; continue
            # Online status changes with time, not with an event, so a quiet
            # interval re-checks it and sends only if someone came or went.
            snapshot = _snapshot(fresh)
            now_online = _online_ids(snapshot)
            if event_id is not None or now_online != online:
                online = now_online
                yield f'data: {json.dumps(snapshot)}\n\n'
            else:
                yield ': keepalive\n\n'

    return StreamingResponse(
        gen(), media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )


@router.get('/search')
@limiter.limit("60/minute")
async def search(request: Request, q: str, user: User = Depends(require_user)):
    if len(q) < 2:
        return {'users': []}
    if len(q) == 6 and q.upper().replace('-', '').isalnum():
        found = user_db.get_user_by_friend_code(q.upper())
        if found and found.id != user.id:
            return {'users': [found.to_dict()]}
        return {'users': []}
    results = user_db.search_users(q, exclude_id=user.id)
    return {'users': [u.to_dict() for u in results]}


class FriendRequestBody(BaseModel):
    target_id: str


@router.post('/request')
@limiter.limit("10/minute")
async def send_request(request: Request, body: FriendRequestBody, user: User = Depends(require_user)):
    try:
        req = user_db.send_friend_request(user.id, body.target_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _notify(body.target_id)
    _notify(user.id)
    return req


@router.post('/request/{req_id}/accept')
async def accept_request(req_id: int, user: User = Depends(require_user)):
    try:
        req = user_db.accept_friend_request(req_id, user.id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    _notify(req['from_id'])
    _notify(user.id)
    return req


@router.delete('/request/{req_id}')
async def cancel_request(req_id: int, user: User = Depends(require_user)):
    try:
        req = user_db.cancel_friend_request(req_id, user.id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    _notify(req['to_id'])
    _notify(user.id)
    return {'ok': True}


@router.post('/request/{req_id}/decline')
async def decline_request(req_id: int, user: User = Depends(require_user)):
    try:
        req = user_db.decline_friend_request(req_id, user.id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    _notify(req['from_id'])
    _notify(user.id)
    return {'ok': True}


@router.delete('/friend/{other_id}')
async def remove_friend(other_id: str, user: User = Depends(require_user)):
    user_db.remove_friend(user.id, other_id)
    _notify(other_id)
    _notify(user.id)
    return {'ok': True}


class InviteBody(BaseModel):
    to_id: str
    session_id: str


@router.post('/invite')
@limiter.limit("10/minute")
async def send_invite(request: Request, body: InviteBody, user: User = Depends(require_user)):
    friends = user_db.get_friends(user.id)
    if not any(f['id'] == body.to_id for f in friends):
        raise HTTPException(403, 'Not friends with this player')
    invite = user_db.create_invite(user.id, body.to_id, body.session_id)
    _notify(body.to_id)
    return invite


class InviteRespondBody(BaseModel):
    status: str


@router.post('/invite/{invite_id}/respond')
async def respond_invite(invite_id: int, body: InviteRespondBody, user: User = Depends(require_user)):
    if body.status not in ('accepted', 'declined'):
        raise HTTPException(400, 'status must be accepted or declined')
    try:
        invite = user_db.respond_invite(invite_id, user.id, body.status)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    _notify(invite['from_id'])
    _notify(user.id)
    return invite
