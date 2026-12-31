"""Auth endpoints: profile setup, me, heartbeat."""

import re

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from ..auth import require_user, get_token_payload
from ..models.users import User
from ..state import user_db
from ..services import analysis_engine, analysis_gateway
from ..services import bot

router = APIRouter(prefix='/auth', tags=['auth'])


def _interactive_analysis_budget(depth: int) -> float:
    return {1: .18, 2: .45, 3: 1.2, 4: 2.5, 5: 5.0}[depth]

_USERNAME_RE = re.compile(r'^[a-zA-Z0-9_-]{2,30}$')


class ProfileBody(BaseModel):
    username: str


@router.post('/profile', status_code=201)
async def create_profile(body: ProfileBody, payload: dict = Depends(get_token_payload)):
    uid = payload['sub']
    email = payload.get('email', '')
    existing = user_db.get_user_by_id(uid)
    if existing:
        return existing.to_dict()
    username = body.username.strip()
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, 'Username must be 2–30 chars: letters, numbers, _ or -')
    try:
        user = user_db.create_user(uid, username, email)
    except Exception as exc:
        msg = str(exc).lower()
        if 'username' in msg:
            raise HTTPException(409, 'Username already taken')
        raise HTTPException(500, 'Profile creation failed')
    return user.to_dict()


@router.get('/me')
async def me(payload: dict = Depends(get_token_payload)):
    uid = payload['sub']
    user = user_db.get_user_by_id(uid)
    if not user:
        raise HTTPException(404, 'Profile not found')
    return user.to_dict()


@router.post('/heartbeat')
async def heartbeat(user: User = Depends(require_user)):
    user_db.update_last_seen(user.id)
    return {'ok': True}


@router.get('/me/games')
async def my_games(payload: dict = Depends(get_token_payload)):
    uid = payload['sub']
    user = user_db.get_user_by_id(uid)
    if not user:
        raise HTTPException(404, 'Profile not found')
    return {'games': user_db.get_game_history(uid, limit=50)}


@router.get('/users/{username}')
async def public_profile(username: str):
    user = user_db.get_user_by_username(username)
    if not user:
        raise HTTPException(404, 'Player not found')
    games = user_db.get_game_history(user.id, limit=50)
    # The record counts games against people; bot games are listed but not counted.
    human = [game for game in games if game['game_type'] != 'bot']
    wins = sum(game['outcome'] == 'win' for game in human)
    draws = sum(game['outcome'] == 'draw' for game in human)
    return {
        'username': user.username,
        'rating': round(user.glicko_rating),
        'rating_deviation': round(user.glicko_rd),
        'last_seen': user.last_seen,
        'games_played': len(human),
        'wins': wins,
        'draws': draws,
        'losses': len(human) - wins - draws,
        'games': games,
    }


@router.get('/games/{game_id}')
async def archived_game(game_id: int):
    snapshot = user_db.get_archived_game(game_id)
    if not snapshot:
        raise HTTPException(404, 'This game predates permanent analysis storage')
    session = snapshot.get('session', snapshot)
    return {**session, 'archive_game_id': game_id}


@router.get('/games/{game_id}/analysis')
async def archived_game_analysis(game_id: int, depth: int = 3, ply: int | None = None):
    """Analyze an archived game by replaying its authoritative variant state."""
    snapshot = user_db.get_archived_game(game_id)
    engine_state = snapshot.get('engine_state') if snapshot else None
    if not engine_state:
        raise HTTPException(404, 'This game predates variant-aware analysis storage')
    if depth < 1 or depth > 5:
        raise HTTPException(400, 'Analysis depth must be between 1 and 5')
    from ..models.engine import GameEngine
    import asyncio
    engine = GameEngine.from_persistence_dict(engine_state)
    if ply is not None:
        try:
            engine = analysis_engine.position_at_ply(engine, ply)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    # Do not let parallel review prefetches cancel one another.  Cancellation
    # remains scoped to a duplicate request for this exact position/depth.
    job_key = f"archive:{game_id}:ply:{ply if ply is not None else 'final'}:depth:{depth}"
    cancel = bot.begin_analysis_job(job_key)
    try:
        result = await analysis_gateway.analyze(
            engine, depth, _interactive_analysis_budget(depth), 5, cancel
        )
        result['engine_state'] = engine.to_persistence_dict()
        return result
    finally:
        bot.finish_analysis_job(job_key, cancel)


@router.get('/games/{game_id}/position-state')
async def archived_game_position_state(game_id: int, ply: int):
    """The full game state at a recorded ply of an archived game, to branch from it."""
    snapshot = user_db.get_archived_game(game_id)
    engine_state = snapshot.get('engine_state') if snapshot else None
    if not engine_state:
        raise HTTPException(404, 'This game predates variant-aware analysis storage')
    from ..models.engine import GameEngine
    import asyncio
    try:
        engine = await asyncio.to_thread(analysis_engine.position_at_ply, GameEngine.from_persistence_dict(engine_state), ply)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {'engine_state': engine.to_persistence_dict()}


@router.get('/games/{game_id}/move-notes')
async def archived_game_move_notes(game_id: int, ply: int):
    """Positional reasons for one move of an archived game (move_notes.game_reasons)."""
    snapshot = user_db.get_archived_game(game_id)
    engine_state = snapshot.get('engine_state') if snapshot else None
    if not engine_state:
        raise HTTPException(404, 'This game predates variant-aware analysis storage')
    from ..models.engine import GameEngine
    from ..services import move_notes
    import asyncio
    try:
        reasons = await asyncio.to_thread(move_notes.notes_at_ply, GameEngine.from_persistence_dict(engine_state), ply)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {'reasons': reasons}


@router.get('/games/{game_id}/review-plan')
async def archived_game_review_plan(game_id: int):
    """What the browser needs to review an archived game itself."""
    snapshot = user_db.get_archived_game(game_id)
    engine_state = snapshot.get('engine_state') if snapshot else None
    if not engine_state:
        raise HTTPException(404, 'This game predates variant-aware analysis storage')
    from ..models.engine import GameEngine
    from ..services import engine_core
    import asyncio
    return await asyncio.to_thread(engine_core.review_plan, GameEngine.from_persistence_dict(engine_state))


@router.get('/games/{game_id}/review')
async def archived_game_review(game_id: int):
    snapshot = user_db.get_archived_game(game_id)
    engine_state = snapshot.get('engine_state') if snapshot else None
    if not engine_state:
        raise HTTPException(404, 'This game predates variant-aware analysis storage')
    from ..models.engine import GameEngine
    import asyncio
    engine = GameEngine.from_persistence_dict(engine_state)
    return await analysis_gateway.review(engine)
