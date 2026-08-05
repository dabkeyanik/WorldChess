"""Matchmaking queues: ranked, casual_random, casual_choice.

Queue state lives in Redis hashes (`queue:ranked`, etc.).
A Lua script atomically evicts stale entries, then either matches the caller
with the longest-waiting opponent or enqueues them.  When a match is found the
caller's Python creates the session and drops a short-lived Redis key for the
opponent so their next status-poll can pick it up.
"""

import json
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from slowapi import Limiter
from slowapi.util import get_remote_address

from .auth import decode_token
from .state import session_manager, redis_sync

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
# Lua script — atomic enqueue-or-match
# ---------------------------------------------------------------------------
# Returns a JSON string: {"match": false} or
# {"match": true, "other_pid": "...", "other_username": "...",
#  "my_joined_at": 0.0, "other_joined_at": 0.0}
# ---------------------------------------------------------------------------
_LUA_ENQUEUE_OR_MATCH = """
local key      = KEYS[1]
local pid      = ARGV[1]
local entry    = ARGV[2]
local cutoff   = tonumber(ARGV[3])

-- 1. Evict stale entries
local all = redis.call('HGETALL', key)
for i = 1, #all, 2 do
    local e = cjson.decode(all[i+1])
    if e['joined_at'] < cutoff then
        redis.call('HDEL', key, all[i])
    end
end

-- 2. Find oldest unmatched opponent
local all2 = redis.call('HGETALL', key)
local best_pid   = nil
local best_time  = math.huge
local best_entry = nil
for i = 1, #all2, 2 do
    local p = all2[i]
    if p ~= pid then
        local e = cjson.decode(all2[i+1])
        if e['joined_at'] < best_time then
            best_time  = e['joined_at']
            best_pid   = p
            best_entry = all2[i+1]
        end
    end
end

if best_pid then
    -- Match: remove both atomically
    local my_raw = redis.call('HGET', key, pid)
    local my_e   = cjson.decode(my_raw or entry)
    local other_e = cjson.decode(best_entry)
    redis.call('HDEL', key, pid)
    redis.call('HDEL', key, best_pid)
    return cjson.encode({
        match          = true,
        other_pid      = best_pid,
        other_username = other_e['username'],
        my_joined_at   = my_e['joined_at'],
        other_joined_at = other_e['joined_at']
    })
end

-- 3. Enqueue (upsert so re-joins don't reset their position)
if not redis.call('HEXISTS', key, pid) then
    redis.call('HSET', key, pid, entry)
end
return cjson.encode({match = false})
"""

_enqueue_script = redis_sync.register_script(_LUA_ENQUEUE_OR_MATCH)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _match_key(queue_type: str, player_id: str) -> str:
    return f"queue_match:{queue_type}:{player_id}"


def _entry_json(username: str) -> str:
    return json.dumps({"joined_at": time.time(), "username": username})


def _ttl_cutoff() -> str:
    return str(time.time() - _QUEUE_TTL)


def _require_ranked_identity(request: Request, queue_type: str, player_id: str) -> None:
    if queue_type != 'ranked':
        return
    token = request.headers.get('Authorization', '').removeprefix('Bearer ').strip()
    payload = decode_token(token) if token else None
    if not payload:
        raise HTTPException(401, 'Ranked queue requires a logged-in account')
    if payload.get('sub') != player_id:
        raise HTTPException(403, 'Queue player does not match authenticated account')


def _try_match(queue_type: str, pid: str, username: str):
    """Run the Lua script; if a match is found create the session and store
    result keys for both players.  Returns a FastAPI-ready dict or None."""
    result = json.loads(
        _enqueue_script(
            keys=[QUEUE_KEYS[queue_type]],
            args=[pid, _entry_json(username), _ttl_cutoff()],
        )
    )
    if not result.get("match"):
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
    redis_sync.setex(
        _match_key(queue_type, other_pid),
        _MATCH_KEY_TTL,
        json.dumps({
            "session_id": session.session_id,
            "player_color": their_color,
            "player_token": their_token,
        }),
    )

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
    username = (body.username or '').strip() or pid[:8]

    # Check if this player already has a pending match result
    key = _match_key(queue_type, pid)
    raw = redis_sync.get(key)
    if raw:
        redis_sync.delete(key)
        data = json.loads(raw)
        return {"matched": True, **data}

    result = _try_match(queue_type, pid, username)
    if result:
        return result
    return {"matched": False}


@router.get('/{queue_type}/status')
def queue_status(request: Request, queue_type: str, player_id: str):
    if queue_type not in QUEUE_KEYS:
        raise HTTPException(400, 'Invalid queue type')
    _require_ranked_identity(request, queue_type, player_id)

    pid = player_id

    # Fast path: match result already stored by the other player's join call
    key = _match_key(queue_type, pid)
    raw = redis_sync.get(key)
    if raw:
        redis_sync.delete(key)
        data = json.loads(raw)
        return {"in_queue": True, "matched": True, **data}

    # Check we're still in the queue, then try to match
    in_queue = redis_sync.hexists(QUEUE_KEYS[queue_type], pid)
    if not in_queue:
        return {"in_queue": False, "matched": False}

    # Re-use same logic: enqueue is a no-op if already present
    username = pid[:8]
    raw_entry = redis_sync.hget(QUEUE_KEYS[queue_type], pid)
    if raw_entry:
        username = json.loads(raw_entry).get("username", pid[:8])

    result = _try_match(queue_type, pid, username)
    if result:
        return {"in_queue": True, **result}
    return {"in_queue": True, "matched": False}


@router.delete('/{queue_type}')
def leave_queue(request: Request, queue_type: str, player_id: str):
    if queue_type not in QUEUE_KEYS:
        raise HTTPException(400, 'Invalid queue type')
    _require_ranked_identity(request, queue_type, player_id)
    redis_sync.hdel(QUEUE_KEYS[queue_type], player_id)
    redis_sync.delete(_match_key(queue_type, player_id))
    return {'ok': True}
