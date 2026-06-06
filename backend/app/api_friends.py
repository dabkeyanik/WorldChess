"""Friends, game invites, and SSE friends stream."""

import asyncio
import json
import time
import uuid

from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from slowapi import Limiter
from slowapi.util import get_remote_address

from .auth import require_user, decode_token
from .models.users import User
from .state import friend_events, user_db, sse_tickets

router = APIRouter(prefix='/friends', tags=['friends'])
limiter = Limiter(key_func=get_remote_address)


def _notify(uid: str):
    ev = friend_events.get(uid)
    if ev:
        ev.set()


def _snapshot(user: User) -> dict:
    return {
        'friends': user_db.get_friends(user.id),
        'incoming_requests': user_db.get_pending_requests(user.id),
        'outgoing_requests': user_db.get_outgoing_requests(user.id),
        'invites': user_db.get_pending_invites(user.id),
    }


@router.post('/sse-ticket')
async def get_sse_ticket(user: User = Depends(require_user)):
    ticket = str(uuid.uuid4())
    sse_tickets[ticket] = {'uid': user.id, 'expires': time.time() + 30}
    return {'ticket': ticket}


@router.get('/stream')
async def friends_stream(request: Request, ticket: str = ''):
    entry = sse_tickets.pop(ticket, None)
    if not entry or time.time() > entry['expires']:
        raise HTTPException(401, 'Invalid or expired ticket')
    user = user_db.get_user_by_id(entry['uid'])
    if not user:
        raise HTTPException(401, 'User not found')
    uid = user.id

    async def gen():
        ev = asyncio.Event()
        friend_events[uid] = ev
        try:
            yield f'data: {json.dumps(_snapshot(user))}\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    await asyncio.wait_for(ev.wait(), timeout=30)
                    ev.clear()
                    fresh = user_db.get_user_by_id(uid)
                    if fresh:
                        yield f'data: {json.dumps(_snapshot(fresh))}\n\n'
                except asyncio.TimeoutError:
                    yield ': keepalive\n\n'
        finally:
            friend_events.pop(uid, None)

    return StreamingResponse(
        gen(), media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )


@limiter.limit("20/minute")
@router.get('/search')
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


@limiter.limit("10/minute")
@router.post('/request')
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
        user_db.cancel_friend_request(req_id, user.id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    return {'ok': True}


@router.post('/request/{req_id}/decline')
async def decline_request(req_id: int, user: User = Depends(require_user)):
    try:
        user_db.decline_friend_request(req_id, user.id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    return {'ok': True}


@router.delete('/friend/{other_id}')
async def remove_friend(other_id: str, user: User = Depends(require_user)):
    user_db.remove_friend(user.id, other_id)
    _notify(other_id)
    return {'ok': True}


class InviteBody(BaseModel):
    to_id: str
    session_id: str


@limiter.limit("10/minute")
@router.post('/invite')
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
    return invite
