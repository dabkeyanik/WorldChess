"""
API routes for the World Chess backend
"""

import random as _random
import time

import asyncio, json
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional
from slowapi import Limiter
from slowapi.util import get_remote_address
from .models.types import Country, Color, Position, Move, PieceType
from .models.session import GameSession
from .models.users import UserDatabase
from .state import session_manager, session_events, matchmaking_queue, matchmaking_lock
from . import bot as _bot

try:
    _user_db = UserDatabase()
except Exception:
    _user_db = None


def _resolve_username(player_id: str) -> str:
    """Return display name for a player ID: registered username, Guest XXXXX, or Bot."""
    if player_id == BOT_PLAYER_ID:
        return "Bot"
    if player_id.startswith("player_"):
        return "Guest " + player_id[7:12].upper()
    if _user_db:
        try:
            user = _user_db.get_user_by_id(player_id)
            if user:
                return user.username
        except Exception:
            pass
    return "Guest " + player_id[:5].upper()

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
BOT_PLAYER_ID = "worldchess_bot"


class JoinRequest(BaseModel):
    player_id: str
    username: Optional[str] = None


class StartRequest(BaseModel):
    white_country: str
    black_country: str


class CartelBossRequest(BaseModel):
    player_color: str
    position: str


@router.get("/health")
@router.head("/health")
def health():
    return {"status": "ok"}


@router.get("/countries")
def get_countries():
    return {"countries": [c.value for c in Country]}


@router.post("/session")
@limiter.limit("20/minute")
async def create_session(request: Request):
    public = False
    try:
        body = await request.json()
        public = bool(body.get('public', False))
    except Exception:
        pass
    session = session_manager.create_session()
    session.public = public
    session_manager.save()
    return {"session_id": session.session_id, "status": session.status}


def notify_session(session_id: str):
    event = session_events.get(session_id)
    if event:
        event.set()


@router.get("/session/{session_id}/stream")
async def stream_session(session_id: str, player_id: Optional[str] = None):
    if not session_manager.get_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")

    event = session_events.setdefault(session_id, asyncio.Event())

    async def generator():
        try:
            while True:
                try:
                    await asyncio.wait_for(event.wait(), timeout=25)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                event.clear()
                session = session_manager.get_session(session_id)
                if not session:
                    yield "event: cancelled\ndata: {}\n\n"
                    break
                data = session.to_dict()
                gs = data.get("game_state")
                if gs:
                    if player_id == session.white_player_id:
                        gs["black_cartel_boss"] = None
                        gs["black_cartel_boss_target"] = None
                    elif player_id == session.black_player_id:
                        gs["white_cartel_boss"] = None
                        gs["white_cartel_boss_target"] = None
                    else:
                        gs["white_cartel_boss"] = None
                        gs["black_cartel_boss"] = None
                        gs["white_cartel_boss_target"] = None
                        gs["black_cartel_boss_target"] = None
                yield f"data: {json.dumps(data)}\n\n"
        finally:
            if not session_manager.get_session(session_id):
                session_events.pop(session_id, None)

    return StreamingResponse(generator(), media_type="text/event-stream")


@router.get("/session/{session_id}")
def get_session(session_id: str, player_id: Optional[str] = None):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    data = session.to_dict()
    # Redact the opponent's cartel boss and target to preserve secrecy
    gs = data.get("game_state")
    if gs:
        if player_id == session.white_player_id:
            gs["black_cartel_boss"] = None
            gs["black_cartel_boss_target"] = None
        elif player_id == session.black_player_id:
            gs["white_cartel_boss"] = None
            gs["white_cartel_boss_target"] = None
        else:
            gs["white_cartel_boss"] = None
            gs["black_cartel_boss"] = None
            gs["white_cartel_boss_target"] = None
            gs["black_cartel_boss_target"] = None
    return data


@limiter.limit("30/minute")
@router.post("/session/{session_id}/join")
def join_session(session_id: str, body: JoinRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.add_player(body.player_id):
        session.touch()
        player_color = "white" if session.white_player_id == body.player_id else "black"
        display_name = body.username.strip() if body.username else _resolve_username(body.player_id)
        if player_color == "white":
            session.white_username = display_name
        else:
            session.black_username = display_name
        session_manager.save()
        notify_session(session_id)
        return {"session_id": session_id, "player_color": player_color}
    # Session is full — join as spectator
    session.add_spectator(body.player_id)
    session.touch()
    return {"session_id": session_id, "player_color": "spectator"}


_DIFFICULTY_DEPTH = {"easy": 2, "medium": 3, "hard": 4}


class JoinBotRequest(BaseModel):
    difficulty: str = "medium"


@router.post("/session/{session_id}/join-bot")
def join_bot(session_id: str, body: JoinBotRequest = JoinBotRequest()):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.white_player_id and session.black_player_id:
        raise HTTPException(status_code=400, detail="Session is already full")
    diff_label = body.difficulty.capitalize()
    if session.white_player_id:
        session.black_player_id = BOT_PLAYER_ID
        session.bot_color = "black"
        session.black_username = f"Bot ({diff_label})"
    else:
        session.white_player_id = BOT_PLAYER_ID
        session.bot_color = "white"
        session.white_username = f"Bot ({diff_label})"
    session.bot_depth = _DIFFICULTY_DEPTH.get(body.difficulty, 3)
    session.touch()
    session_manager.save()
    notify_session(session_id)
    return {"bot_color": session.bot_color}


@router.post("/session/{session_id}/start")
def start_session(session_id: str, body: StartRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        white_country_enum = Country[body.white_country]
        black_country_enum = Country[body.black_country]
    except KeyError:
        raise HTTPException(status_code=400, detail="Invalid country")
    if not session.start_game(white_country_enum, black_country_enum):
        raise HTTPException(status_code=400, detail="Cannot start game")
    session.touch()
    session_manager.save()
    notify_session(session_id)
    return session.to_dict()


@limiter.limit("60/minute")
@router.post("/session/{session_id}/move")
async def make_move(session_id: str, request: Request):
    # 'from' is a reserved keyword so we read the raw JSON body
    data = await request.json()
    from_pos_str = data.get("from")
    to_pos_str = data.get("to")
    promotion_str = data.get("promotion_to")
    player_id = data.get("player_id")

    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")

    # Validate the requester is the current player
    current_color = session.engine.current_player
    expected_id = (session.white_player_id if current_color == Color.WHITE
                   else session.black_player_id)
    if player_id != expected_id:
        raise HTTPException(status_code=403, detail="It is not your turn")

    try:
        from_position = Position.from_notation(from_pos_str)
        to_position = Position.from_notation(to_pos_str)

        promotion_to = None
        if promotion_str:
            try:
                promotion_to = PieceType(promotion_str)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid promotion piece: {promotion_str}")

        move = Move(from_position, to_position, promotion_to=promotion_to)

        if session.engine.make_move(move):
            session.touch()
            now = time.time()
            if current_color == Color.WHITE:
                session.white_last_active = now
            else:
                session.black_last_active = now
            session_manager.save()
            notify_session(session_id)
            return session.engine.get_game_state()
        raise HTTPException(status_code=400, detail="Invalid move")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/session/{session_id}/cartel-boss")
def set_cartel_boss(session_id: str, body: CartelBossRequest):
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        color = Color.WHITE if body.player_color == "white" else Color.BLACK
        rules = session.engine.white_rules if color == Color.WHITE else session.engine.black_rules
        if not hasattr(rules, "set_cartel_boss"):
            raise HTTPException(status_code=400, detail="This country does not have a cartel boss")
        pos = Position.from_notation(body.position)
        piece = session.engine.board.get_piece(pos)
        if (not piece or piece.color != color
                or piece.type in (PieceType.QUEEN, PieceType.KING)):
            raise HTTPException(status_code=400, detail="Must be a non-royal piece of your color")
        rules.set_cartel_boss(piece)
        session.touch()
        session_manager.save()
        notify_session(session_id)
        return session.engine.get_game_state()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


class CountryChoiceRequest(BaseModel):
    player_color: str
    country: str


@router.post("/session/{session_id}/country")
def set_country_choice(session_id: str, body: CountryChoiceRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        Country[body.country]  # validate
    except KeyError:
        raise HTTPException(status_code=400, detail="Invalid country")
    if body.player_color == "white":
        session.white_country_choice = body.country
    else:
        session.black_country_choice = body.country
    session.touch()
    session_manager.save()
    notify_session(session_id)
    return {"ok": True}


class ReadyRequest(BaseModel):
    player_color: str
    country: str  # specific country name or "RANDOM"


class UnreadyRequest(BaseModel):
    player_color: str


def _resolve_countries(white_choice: str, black_choice: str):
    all_countries = list(Country)
    if white_choice == "RANDOM" and black_choice == "RANDOM":
        return tuple(_random.sample(all_countries, 2))
    if white_choice == "RANDOM":
        b = Country[black_choice]
        return _random.choice([c for c in all_countries if c != b]), b
    if black_choice == "RANDOM":
        w = Country[white_choice]
        return w, _random.choice([c for c in all_countries if c != w])
    w, b = Country[white_choice], Country[black_choice]
    if w == b:
        raise ValueError("Both players chose the same country")
    return w, b


@router.post("/session/{session_id}/ready")
def set_ready(session_id: str, body: ReadyRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.white_player_id or not session.black_player_id:
        raise HTTPException(status_code=400, detail="Both players must be connected first")

    # Validate and store this player's country choice atomically with ready
    if body.country != "RANDOM":
        try:
            Country[body.country]
        except KeyError:
            raise HTTPException(status_code=400, detail="Invalid country")

    if body.player_color == "white":
        session.white_country_choice = body.country
        session.white_ready = True
    else:
        session.black_country_choice = body.country
        session.black_ready = True

    # Auto-ready the bot with a random country if this is a bot game
    bot_color_attr = getattr(session, 'bot_color', None)
    if bot_color_attr == 'white' and not session.white_ready:
        session.white_country_choice = 'RANDOM'
        session.white_ready = True
    elif bot_color_attr == 'black' and not session.black_ready:
        session.black_country_choice = 'RANDOM'
        session.black_ready = True

    wc = getattr(session, 'white_country_choice', None)
    bc = getattr(session, 'black_country_choice', None)

    if session.white_ready and session.black_ready and wc and bc:
        try:
            w, b = _resolve_countries(wc, bc)
        except (ValueError, KeyError) as e:
            session.white_ready = False
            session.black_ready = False
            session.touch()
            session_manager.save()
            notify_session(session_id)
            raise HTTPException(status_code=400, detail=str(e))
        if not session.start_game(w, b):
            raise HTTPException(status_code=400, detail="Failed to start game")

    session.touch()
    session_manager.save()
    notify_session(session_id)
    return session.to_dict()


@router.post("/session/{session_id}/unready")
def set_unready(session_id: str, body: UnreadyRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if body.player_color == "white":
        session.white_ready = False
    else:
        session.black_ready = False
    session.touch()
    session_manager.save()
    notify_session(session_id)
    return {"ok": True}


class RematchRequest(BaseModel):
    player_color: str


@router.post("/session/{session_id}/rematch")
def rematch(session_id: str, body: RematchRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if not session.engine or not session.engine.game_over:
        raise HTTPException(status_code=400, detail="Game is not finished")

    player_color = body.player_color
    existing_id = getattr(session, 'rematch_session_id', None)
    if existing_id:
        return {"rematch_session_id": existing_id, "rematch_requested_by": None}

    # Bot game: accept immediately — bot never requests rematch itself
    bot_color = getattr(session, 'bot_color', None)
    if bot_color:
        new_session = GameSession()
        # Keep same sides so the human stays on the same color
        new_session.white_player_id = session.white_player_id
        new_session.black_player_id = session.black_player_id
        new_session.bot_color = bot_color
        new_session.bot_depth = getattr(session, 'bot_depth', 3)
        session_manager.sessions[new_session.session_id] = new_session
        session.rematch_session_id = new_session.session_id
        session.touch()
        session_manager.save()
        return {"rematch_session_id": new_session.session_id, "rematch_requested_by": None}

    requested_by = getattr(session, 'rematch_requested_by', None)
    if requested_by is None or requested_by == player_color:
        session.rematch_requested_by = player_color
        session.touch()
        session_manager.save()
        notify_session(session_id)
        return {"rematch_session_id": None, "rematch_requested_by": player_color}

    # Other player already requested — both agreed, create the rematch session
    new_session = GameSession()
    new_session.white_player_id = session.black_player_id
    new_session.black_player_id = session.white_player_id
    session_manager.sessions[new_session.session_id] = new_session
    session.rematch_session_id = new_session.session_id
    session.rematch_requested_by = None
    session.touch()
    session_manager.save()
    notify_session(session_id)
    return {"rematch_session_id": new_session.session_id, "rematch_requested_by": None}


@router.post("/session/{session_id}/rematch/decline")
def decline_rematch(session_id: str):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session.rematch_declined = True
    session.rematch_requested_by = None
    session.touch()
    session_manager.save()
    notify_session(session_id)
    return {"ok": True}


class ResignRequest(BaseModel):
    player_color: str


@router.post("/session/{session_id}/resign")
def resign(session_id: str, body: ResignRequest):
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.engine.game_over:
        raise HTTPException(status_code=400, detail="Game is already over")
    color = Color.WHITE if body.player_color == "white" else Color.BLACK
    opponent = Color.BLACK if color == Color.WHITE else Color.WHITE
    session.engine.game_over = True
    session.engine.winner = opponent
    session.status = "finished"
    session.touch()
    session_manager.save()
    notify_session(session_id)
    return session.engine.get_game_state()


class DrawRequest(BaseModel):
    player_color: str
    action: str  # "offer", "accept", "decline"


@limiter.limit("10/minute")
@router.post("/session/{session_id}/draw")
def draw_action(session_id: str, body: DrawRequest):
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.engine.game_over:
        raise HTTPException(status_code=400, detail="Game is already over")
    if body.action == "offer":
        session.draw_offered_by = body.player_color
        session.touch()

        # Bot auto-responds if it's a bot game
        bot_color_str = getattr(session, 'bot_color', None)
        if bot_color_str and session.engine:
            bot_clr = Color.WHITE if bot_color_str == 'white' else Color.BLACK
            opp_clr = Color.BLACK if bot_clr == Color.WHITE else Color.WHITE
            _VAL = {"queen": 900, "rook": 500, "bishop": 330, "knight": 320, "pawn": 100}
            score = (
                sum(_VAL.get(p.type.value, 0) for p in session.engine.board.get_all_pieces(bot_clr))
                - sum(_VAL.get(p.type.value, 0) for p in session.engine.board.get_all_pieces(opp_clr))
            )
            if score < -200:
                # Bot is losing — accept the draw
                session.engine.game_over = True
                session.engine.winner = None
                session.status = "finished"
                session.draw_offered_by = None
            else:
                # Bot is winning or equal — decline
                session.draw_offered_by = None

        session_manager.save()
        notify_session(session_id)
        return session.to_dict()
    elif body.action == "accept":
        if not getattr(session, 'draw_offered_by', None):
            raise HTTPException(status_code=400, detail="No draw offer pending")
        if session.draw_offered_by == body.player_color:
            raise HTTPException(status_code=400, detail="Cannot accept your own draw offer")
        session.engine.game_over = True
        session.engine.winner = None
        session.status = "finished"
        session.draw_offered_by = None
        session.touch()
        session_manager.save()
        notify_session(session_id)
        return session.to_dict()
    elif body.action == "decline":
        session.draw_offered_by = None
        session.touch()
        session_manager.save()
        notify_session(session_id)
        return session.to_dict()
    else:
        raise HTTPException(status_code=400, detail="Invalid action")


class BotMoveRequest(BaseModel):
    bot_color: str  # "white" or "black"


@router.post("/session/{session_id}/bot-move")
async def bot_move(session_id: str, body: BotMoveRequest):
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.engine.game_over:
        raise HTTPException(status_code=400, detail="Game is already over")

    bot_color = Color.WHITE if body.bot_color == "white" else Color.BLACK
    if session.engine.current_player != bot_color:
        raise HTTPException(status_code=400, detail="It is not the bot's turn")

    # Auto-select a random cartel boss for Colombia if the bot hasn't chosen one yet
    rules = session.engine.white_rules if bot_color == Color.WHITE else session.engine.black_rules
    if hasattr(rules, "cartel_boss") and not rules.cartel_boss_selected:
        eligible = [p for p in session.engine.board.get_all_pieces(bot_color)
                    if p.type not in (PieceType.QUEEN, PieceType.KING)]
        if eligible:
            rules.set_cartel_boss(_random.choice(eligible))

    # Bot has no time limit — reset its clock so it can never time out
    if bot_color == Color.WHITE:
        session.engine.white_time = 9999.0
    else:
        session.engine.black_time = 9999.0
    session.engine.turn_start = time.time()

    try:
        result = await _bot.pick_move(session.engine, bot_color, depth=getattr(session, 'bot_depth', 3))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    if result is None:
        raise HTTPException(status_code=400, detail="No legal moves available")

    from_sq, to_sq, promotion = result
    try:
        move = Move(Position.from_notation(from_sq), Position.from_notation(to_sq),
                    promotion_to=promotion)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Bot returned malformed move: {e}")

    if not session.engine.make_move(move):
        raise HTTPException(status_code=500, detail="Bot returned an illegal move")

    session.touch()
    session_manager.save()
    notify_session(session_id)
    return session.engine.get_game_state()


@router.delete("/session/{session_id}")
def cancel_session(session_id: str, player_id: Optional[str] = None):
    """Cancel a waiting session. Only the creator (white player) can do this."""
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.status != "waiting":
        raise HTTPException(status_code=400, detail="Can only cancel a waiting session")
    if player_id and session.white_player_id and session.white_player_id != player_id:
        raise HTTPException(status_code=403, detail="Only the session creator can cancel")
    session_manager.delete_session(session_id)
    session_events.pop(session_id, None)
    return {"ok": True}


@router.get("/lobby")
def get_lobby():
    """Return public sessions waiting for a second player."""
    return {"sessions": session_manager.get_public_waiting_sessions()}


_QUEUE_TTL = 120  # seconds before a stale queue entry is evicted


def _evict_stale_queue_entries():
    """Must be called while holding matchmaking_lock."""
    cutoff = time.time() - _QUEUE_TTL
    stale = [pid for pid, e in matchmaking_queue.items()
             if not e.get('matched') and e['joined_at'] < cutoff]
    for pid in stale:
        matchmaking_queue.pop(pid, None)


def _try_match(pid: str, entry: dict):
    """
    Attempt to pair pid with the oldest other waiting player.
    Must be called while holding matchmaking_lock.
    Returns a result dict if matched, else None.
    """
    waiting = [(p, e) for p, e in matchmaking_queue.items()
               if not e.get('matched') and p != pid]
    if not waiting:
        return None
    other_pid, other_entry = min(waiting, key=lambda x: x[1]['joined_at'])
    # Whoever joined first is white
    if entry['joined_at'] <= other_entry['joined_at']:
        white_pid, black_pid = pid, other_pid
        my_color, their_color = 'white', 'black'
    else:
        white_pid, black_pid = other_pid, pid
        my_color, their_color = 'black', 'white'
    session = session_manager.create_session()
    session.white_player_id = white_pid
    session.black_player_id = black_pid
    session.white_username = (matchmaking_queue.get(white_pid) or {}).get('username') or _resolve_username(white_pid)
    session.black_username = (matchmaking_queue.get(black_pid) or {}).get('username') or _resolve_username(black_pid)
    session.touch()
    session_manager.save()
    matchmaking_queue[other_pid] = {
        **other_entry,
        'matched': True,
        'session_id': session.session_id,
        'player_color': their_color,
    }
    matchmaking_queue.pop(pid, None)
    return {"matched": True, "session_id": session.session_id, "player_color": my_color}


class QuickMatchRequest(BaseModel):
    player_id: str
    username: Optional[str] = None


@router.post("/quickmatch")
@limiter.limit("30/minute")
def quick_match(request: Request, body: QuickMatchRequest):
    """Join the matchmaking queue. If another player is waiting, match immediately."""
    pid = body.player_id
    with matchmaking_lock:
        _evict_stale_queue_entries()

        # Already matched from a previous call — consume and return
        entry = matchmaking_queue.get(pid)
        if entry and entry.get('matched'):
            matchmaking_queue.pop(pid)
            return {"matched": True, "session_id": entry['session_id'],
                    "player_color": entry['player_color']}

        # Add to queue first, then try to match
        if not entry:
            display = (body.username.strip() if body.username else None) or _resolve_username(pid)
            matchmaking_queue[pid] = {'joined_at': time.time(), 'matched': False,
                                      'session_id': None, 'player_color': None,
                                      'username': display}
            entry = matchmaking_queue[pid]

        result = _try_match(pid, entry)
        if result:
            return result
        return {"matched": False}


@router.get("/quickmatch/status")
def quick_match_status(player_id: str):
    """Poll for a match — also actively matches if two players are both waiting."""
    with matchmaking_lock:
        _evict_stale_queue_entries()
        entry = matchmaking_queue.get(player_id)
        if not entry:
            return {"in_queue": False, "matched": False}
        if entry.get('matched'):
            matchmaking_queue.pop(player_id)
            return {"in_queue": True, "matched": True,
                    "session_id": entry['session_id'], "player_color": entry['player_color']}
        # Try to match with another waiting player (handles simultaneous POSTs)
        result = _try_match(player_id, entry)
        if result:
            return {**result, "in_queue": True}
        return {"in_queue": True, "matched": False}


@router.delete("/quickmatch")
def cancel_quickmatch(player_id: str):
    """Leave the matchmaking queue."""
    with matchmaking_lock:
        matchmaking_queue.pop(player_id, None)
    return {"ok": True}


_ABANDON_TIMEOUT = 300  # seconds (5 min) before an absent player forfeits


class HeartbeatRequest(BaseModel):
    player_id: str


@router.post("/session/{session_id}/heartbeat")
def session_heartbeat(session_id: str, body: HeartbeatRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    now = time.time()
    if session.white_player_id == body.player_id:
        session.white_last_active = now
    elif session.black_player_id == body.player_id:
        session.black_last_active = now
    return {"ok": True}


async def _auto_concede_loop():
    """Background task: forfeit a player who has been absent for 2 minutes in a live game."""
    while True:
        await asyncio.sleep(30)
        try:
            now = time.time()
            for session in list(session_manager.sessions.values()):
                if session.status != "playing" or session.bot_color:
                    continue
                white_gone = now - getattr(session, 'white_last_active', now) > _ABANDON_TIMEOUT
                black_gone = now - getattr(session, 'black_last_active', now) > _ABANDON_TIMEOUT
                if not white_gone and not black_gone:
                    continue
                # Both gone — just leave it; likely a server restart edge case
                if white_gone and black_gone:
                    continue
                winner_color = "black" if white_gone else "white"
                if session.engine:
                    session.engine.game_over = True
                    from .models.types import Color
                    session.engine.winner = Color.WHITE if winner_color == "white" else Color.BLACK
                    session.status = "finished"
                    session_manager.save()
                    notify_session(session.session_id)
        except Exception:
            pass


@router.get("/session/{session_id}/legal-moves/{piece_pos}")
def get_legal_moves(session_id: str, piece_pos: str):
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        pos = Position.from_notation(piece_pos)
        piece = session.engine.board.get_piece(pos)
        if not piece:
            raise HTTPException(status_code=400, detail="No piece at position")
        if piece.color != session.engine.current_player:
            raise HTTPException(status_code=400, detail="Not your piece")
        engine = session.engine
        legal = engine.get_effective_legal_moves(piece)
        return {"legal_moves": [m.to_pos.to_notation() for m in legal]}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
