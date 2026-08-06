"""Matchmaking queues: ranked, casual_random, casual_choice.

Queue state lives in Redis hashes (`queue:ranked`, etc.). Redis WATCH/MULTI
transactions atomically evict stale entries, then either match the caller with
the longest-waiting opponent or enqueue them. When a match is found the
caller's Python creates the session and drops a short-lived Redis key for the
opponent so their next status poll can pick it up.
"""

import json
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from slowapi import Limiter
from slowapi.util import get_remote_address
from redis.exceptions import RedisError, WatchError

from .auth import decode_token
from .state import session_manager, redis_sync
from .telemetry import event

router = APIRouter(prefix='/queue', tags=['queue'])
limiter = Limiter(key_func=get_remote_address)

_QUEUE_TTL = 120  # seconds before an unmatched entry is evicted
_MATCH_KEY_TTL = 120  # seconds the match-result key lives in Redis

QUEUE_KEYS = {
    'ranked':        'queue:ranked',
    'casual_random': 'queue:casual_random',
    'casual_choice': 'queue:casual_choice',
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _match_key(queue_type: str, player_id: str) -> str:
    return f"queue_match:{queue_type}:{player_id}"


def _entry_json(username: str, time_seconds: int = 900, increment_seconds: int = 0) -> str:
    return json.dumps({"joined_at": time.time(), "username": username,
                       "time_seconds": time_seconds, "increment_seconds": increment_seconds})


def _queue_username(player_id: str, supplied: Optional[str]) -> str:
    name = (supplied or '').strip()
    if name:
        return name
    if player_id.startswith('player_'):
        return 'Guest ' + player_id[7:12].upper()
    return player_id[:8]


def _decode_entry(raw: str, fallback_username: str) -> dict:
    try:
        entry = json.loads(raw)
        return {
            "joined_at": float(entry["joined_at"]),
            "username": str(entry.get("username") or fallback_username),
            "time_seconds": int(entry.get("time_seconds", 900)),
            "increment_seconds": int(entry.get("increment_seconds", 0)),
        }
    except (TypeError, ValueError, KeyError, json.JSONDecodeError):
        return {"joined_at": 0.0, "username": fallback_username,
                "time_seconds": 900, "increment_seconds": 0}


def _claim_or_enqueue(queue_type: str, pid: str, username: str,
                      time_seconds: int = 900, increment_seconds: int = 0) -> Optional[dict]:
    """Atomically claim the oldest opponent or persist this player.

    WATCH/MULTI works on ordinary Redis deployments and avoids the production
    Lua compatibility failure that acknowledged enqueues without retaining the
    hash entry. Contending requests retry from a fresh snapshot.
    """
    key = QUEUE_KEYS[queue_type]
    new_raw = _entry_json(username, time_seconds, increment_seconds)
    cutoff = time.time() - _QUEUE_TTL

    for _ in range(8):
        with redis_sync.pipeline() as pipe:
            try:
                pipe.watch(key)
                snapshot = pipe.hgetall(key)
                valid = {}
                stale = []
                for queued_pid, raw in snapshot.items():
                    entry = _decode_entry(raw, queued_pid[:8])
                    if entry["joined_at"] < cutoff:
                        stale.append(queued_pid)
                    else:
                        valid[queued_pid] = (raw, entry)

                opponents = [
                    (entry[1]["joined_at"], queued_pid, entry)
                    for queued_pid, entry in valid.items()
                    if queued_pid != pid
                    and entry[1]["time_seconds"] == time_seconds
                    and entry[1]["increment_seconds"] == increment_seconds
                ]
                opponent = min(opponents, default=None)
                my_raw, my_entry = valid.get(pid, (new_raw, _decode_entry(new_raw, username)))

                pipe.multi()
                if stale:
                    pipe.hdel(key, *stale)
                if opponent:
                    _, other_pid, (other_raw, other_entry) = opponent
                    pipe.hdel(key, pid, other_pid)
                else:
                    # Re-polling preserves the original queue time.
                    pipe.hset(key, pid, my_raw)
                pipe.execute()

                if not opponent:
                    # Some misconfigured Redis proxies acknowledge a write but
                    # do not retain it. Never tell the UI it is searching when
                    # its entry has already vanished.
                    if redis_sync.hget(key, pid) != my_raw:
                        raise RedisError("Redis did not retain matchmaking entry")
                    return None
                return {
                    "other_pid": other_pid,
                    "other_username": other_entry["username"],
                    "my_joined_at": my_entry["joined_at"],
                    "other_joined_at": other_entry["joined_at"],
                    "time_seconds": time_seconds,
                    "increment_seconds": increment_seconds,
                }
            except WatchError:
                continue
    raise RedisError("Matchmaking queue remained busy after repeated retries")


def _require_ranked_identity(request: Request, queue_type: str, player_id: str) -> None:
    if queue_type != 'ranked':
        return
    token = request.headers.get('Authorization', '').removeprefix('Bearer ').strip()
    payload = decode_token(token) if token else None
    if not payload:
        raise HTTPException(401, 'Ranked queue requires a logged-in account')
    if payload.get('sub') != player_id:
        raise HTTPException(403, 'Queue player does not match authenticated account')


def _try_match(queue_type: str, pid: str, username: str,
               time_seconds: int = 900, increment_seconds: int = 0):
    """Claim a queue opponent and create a credentialed game session."""
    result = _claim_or_enqueue(queue_type, pid, username, time_seconds, increment_seconds)
    if not result:
        return None

    other_pid      = result["other_pid"]
    other_username = result.get("other_username") or other_pid[:8]
    my_jat         = result["my_joined_at"]
    other_jat      = result["other_joined_at"]

    # Whoever joined first plays white
    if my_jat <= other_jat:
        white_pid, black_pid = pid, other_pid
        white_user, black_user = username, other_username
        my_color, their_color = "white", "black"
    else:
        white_pid, black_pid = other_pid, pid
        white_user, black_user = other_username, username
        my_color, their_color = "black", "white"

    session = session_manager.create_session()
    session.game_type = queue_type
    session.initial_time_seconds = result["time_seconds"]
    session.increment_seconds = result["increment_seconds"]

    # Reserve both seats through the normal admission path.  Assigning the
    # player ids directly leaves the seats without credential hashes, so the
    # subsequent /join request rejects both matched players as impostors.
    white_added, white_color, white_token = session.add_player(white_pid)
    black_added, black_color, black_token = session.add_player(black_pid)
    if not (white_added and black_added and white_color == "white" and black_color == "black"):
        raise RuntimeError("Could not reserve matchmaking session seats")

    session.white_username  = white_user
    session.black_username  = black_user
    session.touch()
    session_manager.save(session.session_id)

    # Store result for the opponent (they may be polling /status)
    their_token = white_token if their_color == "white" else black_token
    my_token = white_token if my_color == "white" else black_token
    opponent_key = _match_key(queue_type, other_pid)
    opponent_result = json.dumps({
        "session_id": session.session_id,
        "player_color": their_color,
        "player_token": their_token,
    })
    redis_sync.setex(opponent_key, _MATCH_KEY_TTL, opponent_result)
    if redis_sync.get(opponent_key) != opponent_result:
        raise RedisError("Redis did not retain opponent match result")

    event("matchmaking.matched", queue=queue_type, session_id=session.session_id,
          white_player=white_pid, black_player=black_pid,
          time_seconds=result["time_seconds"], increment_seconds=result["increment_seconds"])
    return {
        "matched": True,
        "session_id": session.session_id,
        "player_color": my_color,
        "player_token": my_token,
    }


# ---------------------------------------------------------------------------
# Request body
# ---------------------------------------------------------------------------

class JoinQueueBody(BaseModel):
    player_id: str
    username: Optional[str] = None
    time_seconds: int = 900
    increment_seconds: int = 0


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post('/{queue_type}')
@limiter.limit('30/minute')
def join_queue(request: Request, queue_type: str, body: JoinQueueBody):
    if queue_type not in QUEUE_KEYS:
        raise HTTPException(400, 'Invalid queue type')

    _require_ranked_identity(request, queue_type, body.player_id)

    pid      = body.player_id
    username = _queue_username(pid, body.username)
    if body.time_seconds not in (60, 180, 300, 600, 900, 1800) or body.increment_seconds not in (0, 1, 2, 3, 5, 10, 15, 30):
        raise HTTPException(400, 'Unsupported time control')

    try:
        # Check if this player already has a pending match result.
        key = _match_key(queue_type, pid)
        raw = redis_sync.get(key)
        if raw:
            redis_sync.delete(key)
            data = json.loads(raw)
            return {"matched": True, **data}

        result = _try_match(queue_type, pid, username, body.time_seconds, body.increment_seconds)
        if result:
            return result
        event("matchmaking.joined", queue=queue_type, player_id=pid,
              time_seconds=body.time_seconds, increment_seconds=body.increment_seconds)
        return {"matched": False}
    except RedisError as exc:
        event("matchmaking.storage_error", queue=queue_type, operation="join",
              error=type(exc).__name__)
        raise HTTPException(503, "Matchmaking storage is temporarily unavailable") from exc


@router.get('/{queue_type}/status')
def queue_status(request: Request, queue_type: str, player_id: str):
    if queue_type not in QUEUE_KEYS:
        raise HTTPException(400, 'Invalid queue type')
    _require_ranked_identity(request, queue_type, player_id)

    pid = player_id

    try:
        # Fast path: match result already stored by the other player's join call
        key = _match_key(queue_type, pid)
        raw = redis_sync.get(key)
        if raw:
            redis_sync.delete(key)
            data = json.loads(raw)
            return {"in_queue": True, "matched": True, **data}

        raw_entry = redis_sync.hget(QUEUE_KEYS[queue_type], pid)
        if not raw_entry:
            return {"in_queue": False, "matched": False}
        entry = _decode_entry(raw_entry, pid[:8])
        username = entry["username"]

        result = _try_match(queue_type, pid, username,
                            entry["time_seconds"], entry["increment_seconds"])
        if result:
            return {"in_queue": True, **result}
        return {"in_queue": True, "matched": False}
    except RedisError as exc:
        event("matchmaking.storage_error", queue=queue_type, operation="status",
              error=type(exc).__name__)
        raise HTTPException(503, "Matchmaking storage is temporarily unavailable") from exc


@router.delete('/{queue_type}')
def leave_queue(request: Request, queue_type: str, player_id: str):
    if queue_type not in QUEUE_KEYS:
        raise HTTPException(400, 'Invalid queue type')
    _require_ranked_identity(request, queue_type, player_id)
    redis_sync.hdel(QUEUE_KEYS[queue_type], player_id)
    redis_sync.delete(_match_key(queue_type, player_id))
    event("matchmaking.left", queue=queue_type, player_id=player_id)
    return {'ok': True}
