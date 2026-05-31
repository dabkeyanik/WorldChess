"""Matchmaking queues: ranked, casual_random, casual_choice."""

import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from slowapi import Limiter
from slowapi.util import get_remote_address

from .auth import decode_token
from .state import (
    session_manager, session_events,
    ranked_queue, casual_random_queue, casual_choice_queue, queue_lock,
)

router = APIRouter(prefix='/queue', tags=['queue'])
limiter = Limiter(key_func=get_remote_address)

_QUEUE_TTL = 120

QUEUES = {
    'ranked': ranked_queue,
    'casual_random': casual_random_queue,
    'casual_choice': casual_choice_queue,
}


class JoinQueueBody(BaseModel):
    player_id: str
    username: Optional[str] = None


def _notify_session(session_id: str):
    ev = session_events.get(session_id)
    if ev:
        ev.set()


def _evict_stale(queue: dict):
    cutoff = time.time() - _QUEUE_TTL
    stale = [pid for pid, e in queue.items()
             if not e.get('matched') and e['joined_at'] < cutoff]
    for pid in stale:
        queue.pop(pid, None)


def _try_match(queue: dict, pid: str, entry: dict, game_type: str):
    waiting = [(p, e) for p, e in queue.items()
               if not e.get('matched') and p != pid]
    if not waiting:
        return None
    other_pid, other_entry = min(waiting, key=lambda x: x[1]['joined_at'])

    white_pid, black_pid = (
        (pid, other_pid) if entry['joined_at'] <= other_entry['joined_at']
        else (other_pid, pid)
    )
    white_entry = entry if white_pid == pid else other_entry
    black_entry = other_entry if white_pid == pid else entry

    session = session_manager.create_session()
    session.game_type = game_type
    session.white_player_id = white_pid
    session.black_player_id = black_pid
    session.white_username = white_entry.get('username') or white_pid[:8]
    session.black_username = black_entry.get('username') or black_pid[:8]
    session.touch()
    session_manager.save()
    _notify_session(session.session_id)

    my_color = 'white' if pid == white_pid else 'black'
    their_color = 'black' if my_color == 'white' else 'white'

    queue[other_pid] = {**other_entry, 'matched': True,
                        'session_id': session.session_id, 'player_color': their_color}
    queue.pop(pid, None)

    return {'matched': True, 'session_id': session.session_id, 'player_color': my_color}


@router.post('/{queue_type}')
@limiter.limit('30/minute')
def join_queue(request: Request, queue_type: str, body: JoinQueueBody):
    if queue_type not in QUEUES:
        raise HTTPException(400, 'Invalid queue type')

    if queue_type == 'ranked':
        auth = request.headers.get('Authorization', '')
        token = auth.removeprefix('Bearer ').strip()
        if not token or not decode_token(token):
            raise HTTPException(401, 'Ranked queue requires a logged-in account')

    queue = QUEUES[queue_type]
    pid = body.player_id

    with queue_lock:
        _evict_stale(queue)
        entry = queue.get(pid)
        if entry and entry.get('matched'):
            queue.pop(pid, None)
            return {'matched': True, 'session_id': entry['session_id'],
                    'player_color': entry['player_color']}
        if not entry:
            queue[pid] = {
                'joined_at': time.time(), 'matched': False,
                'session_id': None, 'player_color': None,
                'username': (body.username or '').strip() or pid[:8],
            }
            entry = queue[pid]
        result = _try_match(queue, pid, entry, queue_type)
        if result:
            return result
        return {'matched': False}


@router.get('/{queue_type}/status')
def queue_status(queue_type: str, player_id: str):
    if queue_type not in QUEUES:
        raise HTTPException(400, 'Invalid queue type')
    queue = QUEUES[queue_type]
    with queue_lock:
        _evict_stale(queue)
        entry = queue.get(player_id)
        if not entry:
            return {'in_queue': False, 'matched': False}
        if entry.get('matched'):
            queue.pop(player_id, None)
            return {'in_queue': True, 'matched': True,
                    'session_id': entry['session_id'], 'player_color': entry['player_color']}
        result = _try_match(queue, player_id, entry, queue_type)
        if result:
            return {**result, 'in_queue': True}
        return {'in_queue': True, 'matched': False}


@router.delete('/{queue_type}')
def leave_queue(queue_type: str, player_id: str):
    if queue_type not in QUEUES:
        raise HTTPException(400, 'Invalid queue type')
    with queue_lock:
        QUEUES[queue_type].pop(player_id, None)
    return {'ok': True}
