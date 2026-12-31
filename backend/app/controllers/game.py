"""
API routes for the World Chess backend
"""

import random as _random
import time
import logging
import uuid
import zlib
from contextlib import asynccontextmanager, contextmanager

import asyncio, json
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional
from ..models.types import Country, Color, Position, Move, PieceType, Piece
from ..models.engine import GameEngine
from ..models.session import GameSession

from ..state import session_manager, coordination, user_db as _user_db
from ..repositories.coordination import wait_for_event
from ..services import bot as _bot
from ..services import analysis_engine as _analysis
from ..services import analysis_gateway as _analysis_gateway
from ..telemetry import event
from ..rate_limit import limiter

log = logging.getLogger(__name__)


def _resolve_username(player_id: str) -> str:
    """Return display name for a player ID: registered username, Guest XXXXX, or Bot."""
    if player_id == BOT_PLAYER_ID:
        return "Bot"
    if player_id.startswith("player_"):
        return "Guest " + player_id[7:12].upper()
    try:
        user = _user_db.get_user_by_id(player_id)
        if user:
            return user.username
    except Exception:
        log.exception("Failed to resolve username for player %s", player_id)
    return "Guest " + player_id[:5].upper()

router = APIRouter()


def _interactive_analysis_budget(depth: int) -> float:
    """Keep navigation responsive; completed iterations are still published."""
    return {1: .18, 2: .45, 3: 1.2, 4: 2.5, 5: 5.0}[depth]
BOT_PLAYER_ID = "worldchess_bot"


def _finalize_engine_result(session) -> bool:
    """Keep the session lifecycle in sync with an engine-ended game."""
    if not session.engine:
        return False
    # get_game_state also performs authoritative clock-expiry detection.
    session.engine.get_game_state()
    if not session.engine.game_over or session.status == "finished":
        return False
    session.status = "finished"
    session.touch()
    _apply_elo(session)
    return True


class JoinRequest(BaseModel):
    player_id: str
    username: Optional[str] = None
    player_token: Optional[str] = None
    # Seat credential from the finished game, proving identity when claiming
    # a reserved rematch seat.
    previous_player_token: Optional[str] = None


def _verify_player(session, player_color: str, player_id: str, request: Request):
    expected = session.white_player_id if player_color == "white" else session.black_player_id
    if player_id != expected:
        raise HTTPException(status_code=403, detail="Not your action")
    if not session.verify_player_token(player_color, request.headers.get("x-player-token")):
        raise HTTPException(status_code=403, detail="Invalid player seat credential")


class CartelBossRequest(BaseModel):
    player_color: str
    position: str
    player_id: str


class LabPiece(BaseModel):
    type: str
    color: str
    position: str
    has_moved: bool = False


class LabAnalysisRequest(BaseModel):
    white_country: str
    black_country: str
    side_to_move: str
    pieces: list[LabPiece]
    depth: int = 3
    engine_state: Optional[dict] = None
    analysis_key: Optional[str] = None


class LabMoveRequest(LabAnalysisRequest):
    from_square: str
    to_square: str
    promotion: Optional[str] = None


class LabLegalMovesRequest(LabAnalysisRequest):
    from_square: str


def _engine_from_lab(body: LabAnalysisRequest) -> GameEngine:
    if body.engine_state:
        engine = GameEngine.from_persistence_dict(body.engine_state)
        engine.white_time = engine.black_time = 999999.0
        engine.turn_start = time.time()
        return engine
    engine = GameEngine(Country(body.white_country), Country(body.black_country))
    engine.board.board = [[None for _ in range(8)] for _ in range(8)]
    seen = set()
    for item in body.pieces:
        pos = Position.from_notation(item.position)
        if item.position in seen:
            raise ValueError("Two pieces occupy the same square")
        seen.add(item.position)
        engine.board.place_piece(Piece(PieceType(item.type), Color(item.color), pos, has_moved=item.has_moved))
    engine.current_player = Color(body.side_to_move)
    engine.game_over = False
    engine.winner = None
    engine._initial_snapshot = engine._get_pieces_snapshot()
    return engine


@router.get("/health")
@router.head("/health")
def health():
    return {"status": "ok"}


@router.get("/countries")
def get_countries():
    return {"countries": [c.value for c in Country]}


@router.post("/analysis/lab")
async def analyze_lab(body: LabAnalysisRequest):
    if body.depth < 1 or body.depth > 5:
        raise HTTPException(400, "Analysis depth must be between 1 and 5")
    if len(body.pieces) > 64:
        raise HTTPException(400, "A board cannot contain more than 64 pieces")
    try:
        engine = _engine_from_lab(body)
    except (ValueError, KeyError) as exc:
        raise HTTPException(400, f"Invalid lab position: {exc}") from exc
    job_key = f"lab:{body.analysis_key or uuid.uuid4().hex}"
    cancel = _bot.begin_analysis_job(job_key)
    try:
        return await _analysis_gateway.analyze(
            engine, body.depth, _interactive_analysis_budget(body.depth), 5, cancel
        )
    finally:
        _bot.finish_analysis_job(job_key, cancel)


@router.post("/analysis/lab-position")
async def lab_position(body: LabAnalysisRequest):
    """A Studio position as the browser's copy of the core searches it (no search here)."""
    from ..services import engine_core
    if len(body.pieces) > 64:
        raise HTTPException(400, "A board cannot contain more than 64 pieces")
    try:
        engine = _engine_from_lab(body)
    except (ValueError, KeyError) as exc:
        raise HTTPException(400, f"Invalid lab position: {exc}") from exc
    return {**engine_core.core_position(engine), **engine_core.studio_settings()}


@router.post("/analysis/move")
async def play_lab_move(body: LabMoveRequest):
    try:
        engine = _engine_from_lab(body)
        move = Move(Position.from_notation(body.from_square), Position.from_notation(body.to_square),
                    PieceType(body.promotion) if body.promotion else None)
        if not engine.make_move(move):
            raise HTTPException(400, "That move is not legal in this variant position")
        return {"game_state": engine.get_game_state(), "engine_state": engine.to_persistence_dict()}
    except HTTPException:
        raise
    except (ValueError, KeyError) as exc:
        raise HTTPException(400, f"Could not play analysis move: {exc}") from exc


@router.post("/analysis/legal-moves")
async def lab_legal_moves(body: LabLegalMovesRequest):
    try:
        engine = _engine_from_lab(body)
        piece = engine.board.get_piece(Position.from_notation(body.from_square))
        if not piece or piece.color != engine.current_player:
            return {"moves": []}
        return {"moves": [move.to_pos.to_notation() for move in engine.get_effective_legal_moves(piece)]}
    except (ValueError, KeyError) as exc:
        raise HTTPException(400, f"Could not calculate legal moves: {exc}") from exc


@router.get("/analysis/setup")
async def analysis_setup(white_country: str, black_country: str):
    """Return the authoritative opening army for a country matchup."""
    try:
        engine = GameEngine(Country(white_country), Country(black_country))
    except ValueError as exc:
        raise HTTPException(400, f"Invalid country matchup: {exc}") from exc
    return {"pieces": engine.get_game_state()["pieces"]}


def clock_is_allowed(initial_time: int, increment: int, public: bool) -> bool:
    """A listed clock, or 0+0 (untimed), which only private friend games may use."""
    if initial_time == 0 and increment == 0:
        return not public
    return initial_time in (60, 180, 300, 600, 900, 1800) and increment in (0, 1, 2, 3, 5, 10, 15, 30)


@router.post("/session")
@limiter.limit("20/minute")
async def create_session(request: Request):
    public = False
    initial_time = 900
    increment = 0
    try:
        body = await request.json()
        public = bool(body.get('public', False))
        initial_time = int(body.get('time_seconds', 900))
        increment = int(body.get('increment_seconds', 0))
    except Exception:
        # An empty body is valid for private sessions.
        pass
    if not clock_is_allowed(initial_time, increment, public):
        raise HTTPException(400, "Unsupported time control")
    session = session_manager.create_session()
    session.initial_time_seconds = initial_time
    session.increment_seconds = increment
    session.public = public
    session_manager.save(session)
    return {"session_id": session.session_id, "status": session.status}


def notify_session(session_id: str):
    """Publish an update event to all SSE subscribers for this session."""
    coordination.publish(f"notify:session:{session_id}")


@router.get("/session/{session_id}/analysis")
async def analyze_session(session_id: str, depth: int = 3, ply: Optional[int] = None):
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(404, "Game position not found")
    _require_finished_for_analysis(session)
    if depth < 1 or depth > 5:
        raise HTTPException(400, "Analysis depth must be between 1 and 5")
    # Analyze an isolated copy in a worker so live games and API responses stay
    # responsive while the search explores country-specific move trees.
    engine = session.engine
    if ply is not None:
        try:
            engine = _analysis.position_at_ply(session.engine, ply)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    # Each recorded position is an independent analysis job.  Using one key
    # for the entire session made a background prefetch cancel whichever ply
    # the player was currently inspecting (and vice versa).
    job_key = f"session:{session_id}:ply:{ply if ply is not None else 'live'}:depth:{depth}"
    cancel = _bot.begin_analysis_job(job_key)
    try:
        result = await _analysis_gateway.analyze(
            engine, depth, _interactive_analysis_budget(depth), 5, cancel
        )
        result["engine_state"] = engine.to_persistence_dict()
        return result
    finally:
        _bot.finish_analysis_job(job_key, cancel)


@router.get("/session/{session_id}/review")
async def review_session(session_id: str):
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(404, "Game record not found")
    _require_finished_for_analysis(session)
    return await _analysis_gateway.review(session.engine)


@router.get("/session/{session_id}/position-state")
async def session_position_state(session_id: str, ply: int):
    """The full game state at a recorded ply, to branch from it in Studio."""
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(404, "Game record not found")
    _require_finished_for_analysis(session)
    try:
        engine = await asyncio.to_thread(_analysis.position_at_ply, session.engine, ply)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"engine_state": engine.to_persistence_dict()}


@router.get("/session/{session_id}/move-notes")
async def session_move_notes(session_id: str, ply: int):
    """Positional reasons for one move of a finished game (move_notes.game_reasons):
    read off the board, no search."""
    from ..services import move_notes
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(404, "Game record not found")
    _require_finished_for_analysis(session)
    try:
        return {"reasons": await asyncio.to_thread(move_notes.notes_at_ply, session.engine, ply)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/session/{session_id}/review-plan")
async def review_plan_session(session_id: str):
    """What the browser needs to review the game itself (engine_core.review_plan)."""
    from ..services import engine_core
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(404, "Game record not found")
    _require_finished_for_analysis(session)
    return await asyncio.to_thread(engine_core.review_plan, session.engine)


def _require_finished_for_analysis(session) -> None:
    """Engine analysis of a live game is cheating, and its engine_state would
    reveal secret rule state such as Colombia's El Dorado piece."""
    if session.status != "finished" and not session.engine.game_over:
        raise HTTPException(403, "Analysis is available once the game has ended")


# How long a game action waits for another action on the same game (a move,
# heartbeat, ready-up...) before giving up with 409.  Bot searches hold the lock
# for up to ~10 s, but humans never act during the bot's turn.
_LOCK_WAIT_SECONDS = 5.0


@contextmanager
def _locked_session(session_id: str, *, require_engine: bool = False,
                    wait: float = _LOCK_WAIT_SECONDS):
    """Lock a game, load its authoritative row, and yield that object.

    Every state change must happen inside this block and finish with
    ``session_manager.save(session)`` on the yielded object, so concurrent
    actions are serialized and no change is written over a stale copy.
    """
    with coordination.session_lock(f"session:{session_id}", timeout=wait) as acquired:
        if not acquired:
            raise HTTPException(status_code=409, detail="Another game action is already processing")
        session = session_manager.reload_from_db(session_id)
        if not session or (require_engine and not session.engine):
            raise HTTPException(status_code=404, detail="Session not found")
        yield session


def _sync_engine_result(session):
    """Persist a clock- or engine-ended game found while reading; return the fresh session."""
    if not session.engine:
        return session
    session.engine.get_game_state()
    if not session.engine.game_over or session.status == "finished":
        return session
    try:
        with _locked_session(session.session_id) as fresh:
            if _finalize_engine_result(fresh):
                session_manager.save(fresh)
                notify_session(fresh.session_id)
            return fresh
    except HTTPException:
        return session


@asynccontextmanager
async def _session_mutation_lock(session_id: str, wait: float = _LOCK_WAIT_SECONDS):
    """Serialize game mutations across Uvicorn workers (async endpoints).

    In local mode (one server process) the lock is in memory."""
    lock = coordination.session_lock(f"session:{session_id}", timeout=wait)
    acquired = await asyncio.to_thread(lock.__enter__)
    if not acquired:
        await asyncio.to_thread(lock.__exit__, None, None, None)
        raise HTTPException(status_code=409, detail="Another game action is already processing")
    try:
        yield
    finally:
        await asyncio.to_thread(lock.__exit__, None, None, None)


async def _event_wait(channel: str, after_id: int, timeout: float):
    return await wait_for_event(coordination, channel, after_id, timeout)


class SessionStreamTicketRequest(BaseModel):
    player_id: str


@router.post("/session/{session_id}/stream-ticket")
def create_session_stream_ticket(request: Request, session_id: str,
                                 body: SessionStreamTicketRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    viewer_color = ("white" if body.player_id == session.white_player_id else
                    "black" if body.player_id == session.black_player_id else None)
    if viewer_color and not session.verify_player_token(viewer_color, request.headers.get("x-player-token")):
        raise HTTPException(status_code=403, detail="Invalid player seat credential")
    ticket = uuid.uuid4().hex
    coordination.issue_ticket(ticket, 'session', {"session_id": session_id, "viewer_color": viewer_color}, 30)
    return {"ticket": ticket}


def _gzip_events(events):
    """Compress a server-sent event stream, flushing after every event.

    Each update carries the whole game with a board snapshot per move, so it
    grows to ~150 KB by move 80; compressed it is ~3 KB. A sync flush after
    each event makes the browser receive it at once instead of when a
    compression buffer fills. (Render's proxy compresses ordinary responses
    but not event streams.)
    """
    async def compressed():
        compressor = zlib.compressobj(6, zlib.DEFLATED, 31)  # 31: gzip framing
        async for chunk in events:
            yield compressor.compress(chunk.encode()) + compressor.flush(zlib.Z_SYNC_FLUSH)
        yield compressor.flush()
    return compressed()


def _trim_history(data: dict, already_sent: int) -> int:
    """Leave out board snapshots this stream connection has already sent.

    Each history entry carries the whole board after that move, and every
    update repeats the full history. Entries the client received earlier on
    this connection go without ``pieces``; the client keeps its copies. The
    first entry (start position) and the newest are always complete. Returns
    how many entries the client now has.
    """
    history = (data.get("game_state") or {}).get("move_history")
    if not history:
        return 0
    if len(history) >= already_sent:
        for i in range(1, min(already_sent, len(history) - 1)):
            history[i] = {k: v for k, v in history[i].items() if k != "pieces"}
    return len(history)


def _accepts_gzip(request: Request) -> bool:
    return any(part.split(";")[0].strip().lower() == "gzip"
               for part in request.headers.get("accept-encoding", "").split(","))


@router.get("/session/{session_id}/stream")
async def stream_session(request: Request, session_id: str, ticket: str):
    initial_session = session_manager.get_session(session_id)
    if not initial_session:
        raise HTTPException(status_code=404, detail="Session not found")
    ticket_data = coordination.consume_ticket(ticket, 'session')
    if not ticket_data:
        raise HTTPException(status_code=401, detail="Invalid or expired stream ticket")
    if ticket_data.get("session_id") != session_id:
        raise HTTPException(status_code=403, detail="Stream ticket is for another session")
    viewer_color = ticket_data.get("viewer_color")

    channel = f"notify:session:{session_id}"

    async def generator():
        sent = 0  # history entries this connection has delivered in full

        def stream_data(session: GameSession) -> dict:
            nonlocal sent
            data = _session_view(session, viewer_color)
            sent = _trim_history(data, sent)
            return data

        cursor = await asyncio.to_thread(coordination.latest_event_id, channel)
        # A reconnect may begin after the event that triggered it. Always send
        # the current authoritative state first so terminal events (draws,
        # resignations, rematches) cannot be lost at the cursor boundary.
        current = await asyncio.to_thread(session_manager.reload_from_db, session_id)
        if not current:
            yield "event: cancelled\ndata: {}\n\n"
            return
        yield f"data: {json.dumps(stream_data(current))}\n\n"
        while True:
            event_id = await _event_wait(channel, cursor, timeout=25)
            if event_id is not None:
                cursor = event_id
            else:
                yield ": ping\n\n"
                continue
            # Another server's update is read from Postgres; this process's own
            # is already in memory (SESSION_CACHE=local).
            session = await asyncio.to_thread(session_manager.reload_from_db, session_id,
                                              not coordination.published_here(channel, event_id))
            if not session:
                yield "event: cancelled\ndata: {}\n\n"
                break
            session = await asyncio.to_thread(_sync_engine_result, session)
            yield f"data: {json.dumps(stream_data(session))}\n\n"

    # no-transform: proxies must pass each compressed event straight through.
    headers = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
    if _accepts_gzip(request):
        headers["Content-Encoding"] = "gzip"
        return StreamingResponse(_gzip_events(generator()), media_type="text/event-stream",
                                 headers=headers)
    return StreamingResponse(generator(), media_type="text/event-stream", headers=headers)


@router.get("/session/{session_id}")
def get_session(request: Request, session_id: str, player_id: Optional[str] = None):
    # Render routes requests across workers, each with a local cache. Refresh
    # reads so a different worker cannot return an older board position.
    session = session_manager.reload_from_db(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session = _sync_engine_result(session)
    viewer_color = ("white" if player_id == session.white_player_id else
                    "black" if player_id == session.black_player_id else None)
    if viewer_color and not session.verify_player_token(viewer_color, request.headers.get("x-player-token")):
        viewer_color = None
    return _session_view(session, viewer_color)


def _redact_secrets(game_state: Optional[dict], viewer_color: Optional[str]) -> Optional[dict]:
    """Hide every El Dorado piece and target except the viewer's own."""
    if game_state:
        for color in ("white", "black"):
            if color != viewer_color:
                game_state[f"{color}_cartel_boss"] = None
                game_state[f"{color}_cartel_boss_target"] = None
    return game_state


def _state_for(session, viewer_color: Optional[str]) -> dict:
    """The game state as returned to one seat after its own action."""
    return _redact_secrets(session.engine.get_game_state(), viewer_color)


def _session_view(session, viewer_color: Optional[str]) -> dict:
    """The session as one seat (or a spectator, ``None``) may see it.

    Hides the opponent's El Dorado piece and target, and adds the viewer's own
    queued premoves, which nobody else ever receives.
    """
    data = session.to_dict()
    _redact_secrets(data.get("game_state"), viewer_color)
    if viewer_color in ("white", "black"):
        data["my_premoves"] = list(_premove_queue(session, viewer_color))
    return data


# ── Premoves ──────────────────────────────────────────────────────────────
# A player may queue moves during the opponent's turn. The first is played on
# the server the moment the opponent's move is applied, inside the same lock
# and save, so it costs no time on the clock. A premove that has become
# illegal cancels the whole queue: the later ones were planned on top of it.

# One premove at a time; a new one replaces it. (The queue code allows more:
# raise this to let players chain premoves.)
MAX_PREMOVES = 1


def _premove_queue(session, color: str) -> list:
    queues = getattr(session, "premoves", None)
    if not isinstance(queues, dict):
        queues = session.premoves = {"white": [], "black": []}
    return queues.setdefault(color, [])


def _clear_premoves(session) -> None:
    session.premoves = {"white": [], "black": []}


def _play_premove(session_id: str, session) -> bool:
    """Play the side to move's next premove, if any. Returns True if played."""
    engine = session.engine
    if engine.game_over:
        _clear_premoves(session)
        return False
    color = engine.current_player.value
    queue = _premove_queue(session, color)
    if not queue:
        return False
    if engine.needs_cartel_boss(engine.current_player):
        queue.clear()
        return False
    planned = queue.pop(0)
    try:
        promotion = PieceType(planned["promotion"]) if planned.get("promotion") else None
        move = Move(Position.from_notation(planned["from"]), Position.from_notation(planned["to"]),
                    promotion_to=promotion)
        played = engine.make_move(move)
    except (KeyError, ValueError):
        played = False
    if not played:
        queue.clear()
        event("game.premove_cancelled", session_id=session_id, color=color,
              from_square=planned.get("from"), to_square=planned.get("to"))
        return False
    if color == "white":
        session.white_last_active = time.time()
    else:
        session.black_last_active = time.time()
    event("game.premove_played", session_id=session_id, color=color,
          from_square=planned["from"], to_square=planned["to"],
          move_count=len(engine.move_history), queued=len(queue))
    if engine.game_over:
        _clear_premoves(session)
    return True


class PremoveRequest(BaseModel):
    player_id: str
    from_square: str = Field(alias="from")
    to_square: str = Field(alias="to")
    promotion_to: Optional[str] = None


def _premove_seat(session, player_id: str, request: Request) -> str:
    color = ("white" if player_id == session.white_player_id else
             "black" if player_id == session.black_player_id else None)
    if color is None or not session.verify_player_token(color, request.headers.get("x-player-token")):
        raise HTTPException(status_code=403, detail="Invalid player seat credential")
    return color


@router.post("/session/{session_id}/premove")
@limiter.limit("120/minute")
def add_premove(request: Request, session_id: str, body: PremoveRequest):
    """Queue a move to play as soon as the opponent has moved."""
    with _locked_session(session_id) as session:
        if not session.engine or session.engine.game_over or session.status != "playing":
            raise HTTPException(status_code=400, detail="The game is not in progress")
        color = _premove_seat(session, body.player_id, request)
        if session.engine.current_player.value == color:
            raise HTTPException(status_code=409, detail="It is your turn: make the move instead")
        try:
            Position.from_notation(body.from_square)
            Position.from_notation(body.to_square)
            if body.promotion_to:
                PieceType(body.promotion_to)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid square or promotion piece")
        if body.from_square == body.to_square:
            raise HTTPException(status_code=400, detail="A premove must go somewhere")
        queue = _premove_queue(session, color)
        if len(queue) >= MAX_PREMOVES:
            del queue[:len(queue) - MAX_PREMOVES + 1]  # the newest premove replaces the oldest
        queue.append({"from": body.from_square, "to": body.to_square, "promotion": body.promotion_to})
        session_manager.save(session)
        return {"premoves": list(queue)}


@router.delete("/session/{session_id}/premove")
def clear_premoves(request: Request, session_id: str, player_id: str):
    """Cancel all of this player's queued premoves."""
    with _locked_session(session_id) as session:
        color = _premove_seat(session, player_id, request)
        _premove_queue(session, color).clear()
        session_manager.save(session)
        return {"premoves": []}


@router.post("/session/{session_id}/join")
@limiter.limit("30/minute")
def join_session(request: Request, session_id: str, body: JoinRequest):
    if body.player_id == BOT_PLAYER_ID:
        raise HTTPException(status_code=403, detail="Reserved player id")
    with _locked_session(session_id) as session:
        own_color = ("white" if body.player_id == session.white_player_id else
                     "black" if body.player_id == session.black_player_id else None)
        claim = bool(own_color and session.seat_reserved_without_credential(own_color)
                     and _proves_rematch_identity(session, body.player_id,
                                                  body.previous_player_token))
        added, player_color, issued_token = session.add_player(
            body.player_id, body.player_token, claim_reserved=claim)
        if added:
            session.touch()
            # Presence starts at the moment the seat is taken.  Otherwise a
            # lobby older than the pre-game timeout looks abandoned the instant
            # the second player arrives.
            if player_color == "white":
                session.white_last_active = time.time()
            else:
                session.black_last_active = time.time()
            supplied = body.username.strip() if body.username and body.username.strip() else None
            current = session.white_username if player_color == "white" else session.black_username
            name = supplied or current or _resolve_username(body.player_id)
            rating = rd = None
            try:
                u = _user_db.get_user_by_id(body.player_id) if _user_db else None
                if u:
                    rating, rd = u.glicko_rating, u.glicko_rd
            except Exception:
                log.exception("Failed to load rating for %s", body.player_id)
            if player_color == "white":
                session.white_username = name
                if rating is not None:
                    session.white_glicko_rating, session.white_glicko_rd = rating, rd
            else:
                session.black_username = name
                if rating is not None:
                    session.black_glicko_rating, session.black_glicko_rd = rating, rd
            session_manager.save(session)
            notify_session(session_id)
            return {"session_id": session_id, "player_color": player_color,
                    "player_token": issued_token or body.player_token}
        if own_color:
            raise HTTPException(status_code=403, detail="This player seat requires its private credential")
        # Session is full — join as spectator
        session.add_spectator(body.player_id)
        session.touch()
        session_manager.save(session)
        return {"session_id": session_id, "player_color": "spectator"}


def _proves_rematch_identity(session, player_id: str, previous_token: Optional[str]) -> bool:
    """A reserved rematch seat is claimed by showing the seat credential the
    same player held in the finished game.  Player ids alone are public."""
    original_id = getattr(session, "rematch_of", None)
    if not original_id or not previous_token:
        return False
    original = session_manager.reload_from_db(original_id)
    if not original:
        return False
    color = ("white" if original.white_player_id == player_id else
             "black" if original.black_player_id == player_id else None)
    return bool(color) and original.verify_player_token(color, previous_token)


class JoinBotRequest(BaseModel):
    difficulty: str = "medium"


@router.post("/session/{session_id}/join-bot")
@limiter.limit("5/minute")
def join_bot(request: Request, session_id: str, body: JoinBotRequest = JoinBotRequest()):
    with _locked_session(session_id) as session:
        if session.status != "waiting":
            raise HTTPException(status_code=409, detail="Game has already started")
        if session.white_player_id and session.black_player_id:
            raise HTTPException(status_code=400, detail="Session is already full")
        # Only the seated host may fill the empty seat with a bot.
        host_color = "white" if session.white_player_id else "black" if session.black_player_id else None
        if not host_color:
            raise HTTPException(status_code=400, detail="Join the session before adding a bot")
        if not session.verify_player_token(host_color, request.headers.get("x-player-token")):
            raise HTTPException(status_code=403, detail="Only the player who created this game can add a bot")
        if body.difficulty not in _bot.BOT_LEVELS:
            raise HTTPException(status_code=400, detail="Unknown bot difficulty")
        level = _bot.BOT_LEVELS[body.difficulty]
        diff_label = level["label"]
        if session.white_player_id:
            session.black_player_id = BOT_PLAYER_ID
            session.bot_color = "black"
            session.black_username = f"Bot ({diff_label})"
        else:
            session.white_player_id = BOT_PLAYER_ID
            session.bot_color = "white"
            session.white_username = f"Bot ({diff_label})"
        session.bot_level = body.difficulty
        session.bot_depth = level["legacy"]
        session.touch()
        session_manager.save(session)
        notify_session(session_id)
        return {"bot_color": session.bot_color}


@router.post("/session/{session_id}/start")
@limiter.limit("10/minute")
def start_session(request: Request, session_id: str):
    # Legacy endpoint used to let any caller bypass the ready flow and reset a
    # live game. All starts now go through /ready (or the ranked ban phase).
    raise HTTPException(status_code=410, detail="Use the player ready flow to start games")


@router.post("/session/{session_id}/move")
@limiter.limit("60/minute")
async def make_move(session_id: str, request: Request):
    # 'from' is a reserved keyword so we read the raw JSON body
    data = await request.json()
    data["_player_token"] = request.headers.get("x-player-token")
    async with _session_mutation_lock(session_id):
        session = await asyncio.to_thread(session_manager.reload_from_db, session_id)
        return await asyncio.to_thread(_make_move_impl, session_id, data, session)


def _make_move_impl(session_id: str, data: dict, session=None):
    from_pos_str = data.get("from")
    to_pos_str = data.get("to")
    promotion_str = data.get("promotion_to")
    player_id = data.get("player_id")

    if session is None:
        session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")

    # Validate the requester is the current player
    current_color = session.engine.current_player
    expected_id = (session.white_player_id if current_color == Color.WHITE
                   else session.black_player_id)
    if player_id != expected_id:
        raise HTTPException(status_code=403, detail="It is not your turn")
    if not session.verify_player_token(current_color.value, data.get("_player_token")):
        raise HTTPException(status_code=403, detail="Invalid player seat credential")
    if session.engine.flag_if_out_of_time():
        # The clock ran out before this move arrived: the game is lost on time,
        # even if the move would have captured the king.
        session.status = "finished"
        _apply_elo(session)
        session.touch()
        session_manager.save(session)
        notify_session(session_id)
        event("game.ended", session_id=session_id, reason="timeout",
              winner=session.engine.winner.value)
        raise HTTPException(status_code=409, detail="Your time ran out")
    if session.engine.needs_cartel_boss(current_color):
        raise HTTPException(status_code=409, detail="Choose your El Dorado piece first")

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
            _play_premove(session_id, session)
            if session.engine.game_over:
                session.status = "finished"
                _apply_elo(session)
            session.touch()
            now = time.time()
            if current_color == Color.WHITE:
                session.white_last_active = now
            else:
                session.black_last_active = now
            session_manager.save(session)
            notify_session(session_id)
            event("game.move", session_id=session_id, player_id=player_id,
                  color=current_color.value, from_square=from_pos_str, to_square=to_pos_str,
                  move_count=len(session.engine.move_history), game_over=session.engine.game_over,
                  termination=session.engine.termination_reason)
            return _state_for(session, current_color.value)
        piece = session.engine.board.get_piece(from_position)
        if piece is None:
            reason = f"No piece exists on {from_pos_str}; the board may have changed"
        elif piece.color != current_color:
            reason = f"The piece on {from_pos_str} does not belong to the side to move"
        else:
            legal = [m.to_pos.to_notation() for m in session.engine.get_effective_legal_moves(piece)]
            reason = (f"{to_pos_str} is not legal from {from_pos_str}. "
                      f"Legal destinations: {', '.join(legal) if legal else 'none'}")
        log.warning("Rejected move session=%s player=%s move=%s-%s reason=%s",
                    session_id, player_id, from_pos_str, to_pos_str, reason)
        event("game.move_rejected", session_id=session_id, player_id=player_id,
              color=current_color.value, from_square=from_pos_str, to_square=to_pos_str,
              reason=reason)
        raise HTTPException(status_code=409, detail=reason)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/session/{session_id}/cartel-boss")
@limiter.limit("5/minute")
def set_cartel_boss(request: Request, session_id: str, body: CartelBossRequest):
    with _locked_session(session_id, require_engine=True) as session:
        _verify_player(session, body.player_color, body.player_id, request)
        try:
            color = Color.WHITE if body.player_color == "white" else Color.BLACK
            rules = session.engine.white_rules if color == Color.WHITE else session.engine.black_rules
            if not hasattr(rules, "set_cartel_boss"):
                raise HTTPException(status_code=400, detail="This country does not have an El Dorado piece")
            if rules.cartel_boss_selected:
                raise HTTPException(status_code=409, detail="Your El Dorado piece is already chosen")
            if session.engine.game_over or session.status != "playing":
                raise HTTPException(status_code=400, detail="The game is not in progress")
            pos = Position.from_notation(body.position)
            piece = session.engine.board.get_piece(pos)
            if (not piece or piece.color != color
                    or piece.type in (PieceType.QUEEN, PieceType.KING)):
                raise HTTPException(status_code=400, detail="Must be a non-royal piece of your color")
            session.engine.choose_cartel_boss(color, piece)
            session.touch()
            session_manager.save(session)
            notify_session(session_id)
            return _state_for(session, body.player_color)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))


class CountryChoiceRequest(BaseModel):
    player_color: str
    country: str
    player_id: str


@router.post("/session/{session_id}/country")
@limiter.limit("20/minute")
def set_country_choice(request: Request, session_id: str, body: CountryChoiceRequest):
    with _locked_session(session_id) as session:
        if session.status != "waiting":
            raise HTTPException(status_code=409, detail="Game has already started")
        _verify_player(session, body.player_color, body.player_id, request)
        try:
            Country[body.country]  # validate
        except KeyError:
            raise HTTPException(status_code=400, detail="Invalid country")
        if body.player_color == "white":
            session.white_country_choice = body.country
        else:
            session.black_country_choice = body.country
        session.touch()
        session_manager.save(session)
        notify_session(session_id)
        return {"ok": True}


class ReadyRequest(BaseModel):
    player_color: str
    country: str  # specific country name or "RANDOM"
    player_id: str


class UnreadyRequest(BaseModel):
    player_color: str
    player_id: str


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
@limiter.limit("20/minute")
def set_ready(request: Request, session_id: str, body: ReadyRequest):
    with _locked_session(session_id) as session:
        if session.status != "waiting" or session.engine is not None:
            raise HTTPException(status_code=409, detail="Game has already started")
        if not session.white_player_id or not session.black_player_id:
            raise HTTPException(status_code=400, detail="Both players must be connected first")
        _verify_player(session, body.player_color, body.player_id, request)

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
            except (ValueError, KeyError):
                # Only the player who just readied is turned back; the one who
                # chose first stays ready instead of being silently reset.
                if body.player_color == "white":
                    session.white_ready = False
                else:
                    session.black_ready = False
                session.touch()
                session_manager.save(session)
                notify_session(session_id)
                raise HTTPException(
                    status_code=400,
                    detail="Your opponent already chose that country. Pick a different one.")
            if not session.start_game(w, b):
                raise HTTPException(status_code=400, detail="Failed to start game")
            event("game.started", session_id=session_id, white_country=w.value,
                  black_country=b.value, game_type=session.game_type,
                  time_seconds=session.initial_time_seconds,
                  increment_seconds=session.increment_seconds)

        session.touch()
        session_manager.save(session)
        notify_session(session_id)
        return _session_view(session, body.player_color)


@router.post("/session/{session_id}/unready")
@limiter.limit("20/minute")
def set_unready(request: Request, session_id: str, body: UnreadyRequest):
    with _locked_session(session_id) as session:
        if session.status != "waiting" or session.engine is not None:
            raise HTTPException(status_code=409, detail="Game has already started")
        _verify_player(session, body.player_color, body.player_id, request)
        if body.player_color == "white":
            session.white_ready = False
        else:
            session.black_ready = False
        session.touch()
        session_manager.save(session)
        notify_session(session_id)
        return {"ok": True}


class RematchRequest(BaseModel):
    player_color: str
    player_id: str


def _build_pvp_rematch_session(session: GameSession) -> GameSession:
    """Create a rematch with the same rules and authoritative swapped seats."""
    rematch = GameSession(
        initial_time_seconds=getattr(session, "initial_time_seconds", 900),
        increment_seconds=getattr(session, "increment_seconds", 0),
    )
    original_mode = getattr(session, "game_type", None)
    if original_mode not in {"ranked", "casual_random", "casual_choice"}:
        # Very old persisted games predate game_type. A recorded ban proves it
        # used the random/ban flow; never silently convert that rematch to the
        # country-choice lobby.
        original_mode = "casual_random" if (
            getattr(session, "white_ban", None) or getattr(session, "black_ban", None)
        ) else "casual_choice"
    rematch.game_type = original_mode
    rematch.public = False
    rematch.rematch_of = session.session_id
    # Swap colors while preserving identities. Token hashes intentionally start
    # empty: each known player claims their reserved seat through /join and
    # receives a fresh private credential.
    rematch.white_player_id = session.black_player_id
    rematch.black_player_id = session.white_player_id
    rematch.white_username = session.black_username or _resolve_username(session.black_player_id)
    rematch.black_username = session.white_username or _resolve_username(session.white_player_id)
    rematch.white_glicko_rating = session.black_glicko_rating
    rematch.white_glicko_rd = session.black_glicko_rd
    rematch.black_glicko_rating = session.white_glicko_rating
    rematch.black_glicko_rd = session.white_glicko_rd
    return rematch


@router.post("/session/{session_id}/rematch")
@limiter.limit("5/minute")
def rematch(request: Request, session_id: str, body: RematchRequest):
    with _locked_session(session_id) as session:
        if not session.engine or not session.engine.game_over:
            raise HTTPException(status_code=400, detail="Game is not finished")
        _verify_player(session, body.player_color, body.player_id, request)

        player_color = body.player_color
        existing_id = getattr(session, 'rematch_session_id', None)
        if existing_id:
            return {"rematch_session_id": existing_id, "rematch_requested_by": None}

        # Bot game: accept immediately — bot never requests rematch itself
        bot_color = getattr(session, 'bot_color', None)
        if bot_color:
            new_session = GameSession(
                initial_time_seconds=getattr(session, "initial_time_seconds", 900),
                increment_seconds=getattr(session, "increment_seconds", 0),
            )
            new_session.game_type = getattr(session, "game_type", "casual_choice")
            human_color = 'black' if bot_color == 'white' else 'white'
            human_id = session.black_player_id if human_color == 'black' else session.white_player_id
            # Same seats as before.  The human's seat is reserved without a
            # credential and claimed through /join with the finished game's
            # seat token, exactly like a PvP rematch.  The bot seat never has a
            # credential, so nobody can act as the bot.
            new_session.white_player_id = BOT_PLAYER_ID if bot_color == 'white' else human_id
            new_session.black_player_id = BOT_PLAYER_ID if bot_color == 'black' else human_id
            new_session.rematch_of = session.session_id
            new_session.bot_color = bot_color
            new_session.bot_depth = getattr(session, 'bot_depth', 3)
            new_session.bot_level = _bot.session_level(session)
            # Keep the bot's label, e.g. "Bot (Medium)", across rematches.
            new_session.white_username = ((session.white_username or "Bot") if bot_color == "white" else
                                          session.white_username or _resolve_username(human_id))
            new_session.black_username = ((session.black_username or "Bot") if bot_color == "black" else
                                          session.black_username or _resolve_username(human_id))
            session_manager.save(new_session)
            session.rematch_session_id = new_session.session_id
            session.touch()
            session_manager.save(session)
            notify_session(session_id)
            return {"rematch_session_id": new_session.session_id, "rematch_requested_by": None}

        requested_by = getattr(session, 'rematch_requested_by', None)
        if requested_by is None or requested_by == player_color:
            session.rematch_requested_by = player_color
            session.touch()
            session_manager.save(session)
            notify_session(session_id)
            opponent_id = session.black_player_id if player_color == 'white' else session.white_player_id
            if opponent_id and opponent_id != BOT_PLAYER_ID:
                try:
                    if _user_db.get_user_by_id(body.player_id) and _user_db.get_user_by_id(opponent_id):
                        _user_db.create_invite(body.player_id, opponent_id, session_id, 'rematch')
                        from .friends import _notify
                        _notify(opponent_id)
                except Exception:
                    log.exception("Failed to create persistent rematch notification for %s", session_id)
            return {"rematch_session_id": None, "rematch_requested_by": player_color}

        # Other player already requested — both agreed. Preserve the exact queue
        # mode/time control and reserve swapped seats for the same two identities.
        new_session = _build_pvp_rematch_session(session)
        session_manager.save(new_session)
        session.rematch_session_id = new_session.session_id
        session.rematch_requested_by = None
        session.touch()
        session_manager.save(session)
        try:
            _user_db.resolve_rematch_invites(session_id, 'accepted')
            from .friends import _notify
            _notify(session.white_player_id)
            _notify(session.black_player_id)
        except Exception:
            log.exception("Failed to resolve rematch notification for %s", session_id)
        notify_session(session_id)
        return {"rematch_session_id": new_session.session_id, "rematch_requested_by": None}


class DeclineRematchRequest(BaseModel):
    player_color: str
    player_id: str


@router.post("/session/{session_id}/rematch/decline")
@limiter.limit("5/minute")
def decline_rematch(request: Request, session_id: str, body: DeclineRematchRequest):
    with _locked_session(session_id) as session:
        _verify_player(session, body.player_color, body.player_id, request)
        session.rematch_declined = True
        session.rematch_requested_by = None
        session.touch()
        session_manager.save(session)
        try:
            _user_db.resolve_rematch_invites(session_id, 'declined')
            from .friends import _notify
            _notify(session.white_player_id)
            _notify(session.black_player_id)
        except Exception:
            log.exception("Failed to resolve declined rematch notification for %s", session_id)
        notify_session(session_id)
        return {"ok": True}


class ResignRequest(BaseModel):
    player_color: str
    player_id: str


@router.post("/session/{session_id}/resign")
@limiter.limit("5/minute")
def resign(request: Request, session_id: str, body: ResignRequest):
    with _locked_session(session_id, require_engine=True) as session:
        if session.engine.game_over:
            raise HTTPException(status_code=400, detail="Game is already over")
        _verify_player(session, body.player_color, body.player_id, request)
        color = Color.WHITE if body.player_color == "white" else Color.BLACK
        opponent = Color.BLACK if color == Color.WHITE else Color.WHITE
        session.engine.game_over = True
        session.engine.winner = opponent
        session.engine.termination_reason = "resignation"
        session.status = "finished"
        _apply_elo(session)
        session.touch()
        session_manager.save(session)
        notify_session(session_id)
        event("game.ended", session_id=session_id, reason="resignation",
              winner=opponent.value, resigned=body.player_color)
        return _state_for(session, body.player_color)


class DrawRequest(BaseModel):
    player_color: str
    action: str  # "offer", "accept", "decline"
    player_id: str


@router.post("/session/{session_id}/draw")
@limiter.limit("10/minute")
def draw_action(request: Request, session_id: str, body: DrawRequest):
    with _locked_session(session_id, require_engine=True) as session:
        if session.engine.game_over:
            raise HTTPException(status_code=400, detail="Game is already over")
        _verify_player(session, body.player_color, body.player_id, request)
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
                    session.engine.termination_reason = "draw_agreement"
                    session.status = "finished"
                    session.draw_offered_by = None
                    _apply_elo(session)  # keeps the game in the player's history
                    event("game.ended", session_id=session_id, reason="draw_agreement")
                else:
                    # Bot is winning or equal — decline
                    session.draw_offered_by = None

            session_manager.save(session)
            notify_session(session_id)
            event("game.draw_action", session_id=session_id, action="offer",
                  player_color=body.player_color, game_over=session.engine.game_over)
            return _session_view(session, body.player_color)
        elif body.action == "accept":
            if not getattr(session, 'draw_offered_by', None):
                raise HTTPException(status_code=400, detail="No draw offer pending")
            if session.draw_offered_by == body.player_color:
                raise HTTPException(status_code=400, detail="Cannot accept your own draw offer")
            session.engine.game_over = True
            session.engine.winner = None
            session.engine.termination_reason = "draw_agreement"
            session.status = "finished"
            session.draw_offered_by = None
            _apply_elo(session)
            session.touch()
            session_manager.save(session)
            notify_session(session_id)
            event("game.ended", session_id=session_id, reason="draw_agreement")
            return _session_view(session, body.player_color)
        elif body.action == "decline":
            if not getattr(session, 'draw_offered_by', None):
                raise HTTPException(status_code=400, detail="No draw offer pending")
            if session.draw_offered_by == body.player_color:
                raise HTTPException(status_code=400, detail="Cannot decline your own draw offer")
            session.draw_offered_by = None
            session.touch()
            session_manager.save(session)
            notify_session(session_id)
            return _session_view(session, body.player_color)
        else:
            raise HTTPException(status_code=400, detail="Invalid action")


class BotMoveRequest(BaseModel):
    bot_color: str  # "white" or "black"


@router.post("/session/{session_id}/bot-move")
@limiter.limit("60/minute")
async def bot_move(request: Request, session_id: str, body: BotMoveRequest):
    session = await asyncio.to_thread(session_manager.reload_from_db, session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")
    _verify_bot_turn_caller(session, body.bot_color, request)
    # Think without the game's lock: holding it (and the pooled database
    # connection behind it) through a search of up to several seconds would
    # let a few bot games exhaust the pool. The move is applied under the lock
    # only if the game has not moved on in the meantime.
    choice = await _choose_bot_move(session_id, session, body)
    async with _session_mutation_lock(session_id):
        fresh = await asyncio.to_thread(session_manager.reload_from_db, session_id)
        if not fresh or not fresh.engine:
            raise HTTPException(status_code=404, detail="Session not found")
        # Saving and notifying are blocking database calls: keep them off
        # the event loop, which serves every other player.
        return await asyncio.to_thread(_apply_bot_move, session_id, fresh, choice)


def _verify_bot_turn_caller(session, bot_color: str, request: Request) -> None:
    """Only the human in a bot game may ask the bot to move, and only for the bot."""
    if not session.bot_color or session.bot_color != bot_color:
        raise HTTPException(status_code=403, detail="This side is not played by the bot")
    human_color = "black" if session.bot_color == "white" else "white"
    if not session.verify_player_token(human_color, request.headers.get("x-player-token")):
        raise HTTPException(status_code=403, detail="Invalid player seat credential")


class _BotChoice:
    __slots__ = ("color", "move", "plies", "boss_square")

    def __init__(self, color, move, plies, boss_square):
        self.color, self.move, self.plies, self.boss_square = color, move, plies, boss_square


async def _choose_bot_move(session_id: str, session, body: BotMoveRequest) -> _BotChoice:
    """Search a private snapshot of the game for the bot's move. Takes no lock."""
    if session.engine.game_over:
        raise HTTPException(status_code=400, detail="Game is already over")

    bot_color = Color.WHITE if body.bot_color == "white" else Color.BLACK
    if session.engine.current_player != bot_color:
        raise HTTPException(status_code=400, detail="It is not the bot's turn")

    # Search a private snapshot.  Even if a future evaluator accidentally
    # mutates its input, the authoritative session board cannot be damaged.
    search_engine = GameEngine.from_persistence_dict(session.engine.to_persistence_dict())

    # Colombia: the bot secretly picks its El Dorado piece before its first move.
    # Chosen on the snapshot now; recorded on the real game when the move is.
    boss_square = None
    rules = search_engine.white_rules if bot_color == Color.WHITE else search_engine.black_rules
    if hasattr(rules, "cartel_boss") and not rules.cartel_boss_selected:
        eligible = [p for p in search_engine.board.get_all_pieces(bot_color)
                    if p.type not in (PieceType.QUEEN, PieceType.KING)]
        if eligible:
            boss = _random.choice(eligible)
            rules.set_cartel_boss(boss)
            boss_square = boss.position.to_notation()

    level = _bot.session_level(session)
    # Leave room past the level's own thinking time (Master thinks 6 s) for
    # the instant-win check and waiting for a free search slot. The search
    # itself shortens its think to finish before this deadline.
    timeout = max(10.0, _bot.search_seconds(level) + 8.0)
    deadline = time.monotonic() + timeout
    try:
        result = await asyncio.wait_for(
            _analysis_gateway.bot_move(search_engine, bot_color, level, deadline),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        # A bot turn must never strand a game. Search is already cooperative,
        # but this outer deadline also covers executor starvation or an
        # unexpected variant branch. Fall back to a legal random move.
        event("bot.search_timeout", session_id=session_id, color=bot_color.value,
              level=level)
        result = _bot._random_move(search_engine, bot_color)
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
    event("bot.choice", session_id=session_id, color=bot_color.value, level=level)
    return _BotChoice(bot_color, move, len(session.engine.move_history), boss_square)


def _apply_bot_move(session_id: str, session, choice: _BotChoice):
    """Play a chosen bot move on the authoritative game, if it is still current."""
    engine = session.engine
    if (engine.game_over or engine.current_player != choice.color
            or len(engine.move_history) != choice.plies):
        raise HTTPException(status_code=409, detail="The game moved on while the bot was thinking")

    rules = engine.white_rules if choice.color == Color.WHITE else engine.black_rules
    if choice.boss_square and hasattr(rules, "cartel_boss") and not rules.cartel_boss_selected:
        boss = engine.board.get_piece(Position.from_notation(choice.boss_square))
        if boss is not None:
            engine.choose_cartel_boss(choice.color, boss)

    pieces_before = (
        len(engine.board.get_all_pieces(Color.WHITE)),
        len(engine.board.get_all_pieces(Color.BLACK)),
    )
    if not engine.make_move(choice.move):
        raise HTTPException(status_code=500, detail="Bot returned an illegal move")

    from_sq, to_sq = choice.move.from_pos.to_notation(), choice.move.to_pos.to_notation()
    pieces_after = (
        len(engine.board.get_all_pieces(Color.WHITE)),
        len(engine.board.get_all_pieces(Color.BLACK)),
    )
    event("bot.board_integrity", session_id=session_id, color=choice.color.value,
          pieces_before=pieces_before, pieces_after=pieces_after,
          from_square=from_sq, to_square=to_sq)
    _play_premove(session_id, session)

    if engine.game_over:
        session.status = "finished"
        _apply_elo(session)
    session.touch()
    session_manager.save(session)
    notify_session(session_id)
    event("bot.move", session_id=session_id, color=choice.color.value,
          from_square=from_sq, to_square=to_sq, level=_bot.session_level(session))
    return _state_for(session, "black" if choice.color == Color.WHITE else "white")


async def _bot_move_impl(session_id: str, body: BotMoveRequest, session=None):
    """Choose and play the bot's move on ``session`` (no lock; tests and tools)."""
    if session is None:
        session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")
    choice = await _choose_bot_move(session_id, session, body)
    return _apply_bot_move(session_id, session, choice)


@router.delete("/session/{session_id}")
def cancel_session(request: Request, session_id: str, player_id: Optional[str] = None):
    """Cancel a waiting session for both seats and notify the other client."""
    with _locked_session(session_id) as session:
        if session.status != "waiting":
            raise HTTPException(status_code=400, detail="Can only cancel a waiting session")
        if not player_id:
            raise HTTPException(status_code=400, detail="Player ID is required")
        color = ("white" if player_id == session.white_player_id else
                 "black" if player_id == session.black_player_id else None)
        if not color:
            raise HTTPException(status_code=403, detail="Player is not part of this session")
        if not session.verify_player_token(color, request.headers.get("x-player-token")):
            raise HTTPException(status_code=403, detail="Invalid player seat credential")
        session_manager.delete_session(session_id)
        # Streams reload after this notification, observe the deleted row, and emit
        # the dedicated `cancelled` event to every remaining lobby/ban client.
        notify_session(session_id)
        return {"ok": True}


@router.get("/lobby")
def get_lobby():
    """Return public sessions waiting for a second player."""
    return {"sessions": session_manager.get_public_waiting_sessions()}


@router.get("/leaderboard")
def get_leaderboard():
    return {"leaderboard": _user_db.get_leaderboard(50)}


# ── Glicko-2 ──────────────────────────────────────────────────────────────────

import math as _math

_G2_SCALE = 173.7178
_G2_TAU   = 0.5   # volatility constraint; 0.3–1.2 recommended, 0.5 is typical


def _g2_g(phi: float) -> float:
    return 1 / _math.sqrt(1 + 3 * phi ** 2 / _math.pi ** 2)


def _g2_E(mu: float, mu_j: float, phi_j: float) -> float:
    return 1 / (1 + _math.exp(-_g2_g(phi_j) * (mu - mu_j)))


def _glicko2_update(r: float, rd: float, sigma: float,
                    r_opp: float, rd_opp: float, score: float):
    """
    Single-game Glicko-2 update (treating each game as its own rating period).

    Parameters are in Glicko-1 scale (r≈1500, rd≈30–350).
    Returns (new_r, new_rd, new_sigma).
    """
    # Convert to Glicko-2 internal scale
    mu     = (r     - 1500) / _G2_SCALE
    phi    = rd              / _G2_SCALE
    mu_j   = (r_opp - 1500) / _G2_SCALE
    phi_j  = rd_opp          / _G2_SCALE

    g_j = _g2_g(phi_j)
    E_j = _g2_E(mu, mu_j, phi_j)

    # Estimated variance
    v = 1 / (g_j ** 2 * E_j * (1 - E_j))

    # Improvement delta
    delta = v * g_j * (score - E_j)

    # Update volatility via Illinois algorithm
    a = _math.log(sigma ** 2)

    def f(x: float) -> float:
        ex   = _math.exp(x)
        tmp  = phi ** 2 + v + ex
        return (ex * (delta ** 2 - tmp)) / (2 * tmp ** 2) - (x - a) / (_G2_TAU ** 2)

    A = a
    if delta ** 2 > phi ** 2 + v:
        B = _math.log(delta ** 2 - phi ** 2 - v)
    else:
        k = 1
        while f(a - k * _G2_TAU) < 0:
            k += 1
        B = a - k * _G2_TAU

    fA, fB = f(A), f(B)
    for _ in range(100):
        C  = A + (A - B) * fA / (fB - fA)
        fC = f(C)
        if fC * fB <= 0:
            A, fA = B, fB
        else:
            fA /= 2
        B, fB = C, fC
        if abs(B - A) < 1e-6:
            break

    sigma_new = _math.exp(A / 2)

    # New phi
    phi_star  = _math.sqrt(phi ** 2 + sigma_new ** 2)
    phi_new   = 1 / _math.sqrt(1 / phi_star ** 2 + 1 / v)

    # New mu
    mu_new = mu + phi_new ** 2 * g_j * (score - E_j)

    # Convert back to Glicko-1 scale; enforce minimum RD of 30
    return (
        _G2_SCALE * mu_new + 1500,
        max(_G2_SCALE * phi_new, 30.0),
        sigma_new,
    )


def _archive_bot_game(session) -> None:
    """Keep a signed-in player's finished bot game in their history (unrated)."""
    human_color = "black" if session.bot_color == "white" else "white"
    human_uid = session.white_player_id if human_color == "white" else session.black_player_id
    try:
        from ..state import user_db as _udb
        human = _udb.get_user_by_id(human_uid) if human_uid else None
        if not human:
            session.elo_applied = True
            return  # a guest's game has no history to go to
        winner = session.engine.get_game_state().get('winner')
        rating = human.glicko_rating
        _udb.record_game(
            white_id=session.white_player_id, black_id=session.black_player_id,
            white_username=getattr(session, 'white_username', None),
            black_username=getattr(session, 'black_username', None),
            result=winner or 'draw', game_type='bot',
            white_before=rating if human_color == "white" else None,
            black_before=rating if human_color == "black" else None,
            white_after=rating if human_color == "white" else None,
            black_after=rating if human_color == "black" else None,
            played_at=time.time(), session_id=session.session_id,
            game_snapshot={"session": session.to_dict(),
                           "engine_state": session.engine.to_persistence_dict()},
        )
        session.white_elo_change = 0
        session.black_elo_change = 0
        session.elo_applied = True
    except Exception:
        log.exception("Failed to archive bot game %s", session.session_id)


def _apply_glicko2(session) -> None:
    """Archive every human game; update ratings only for ranked games."""
    if getattr(session, 'elo_applied', False):
        return
    if not session.engine or not session.engine.game_over:
        return
    white_uid = session.white_player_id
    black_uid = session.black_player_id
    if not white_uid or not black_uid:
        return
    if session.bot_color:
        _archive_bot_game(session)
        return
    try:
        from ..state import user_db as _udb
        w = _udb.get_user_by_id(white_uid)
        b = _udb.get_user_by_id(black_uid)
        if not w or not b:
            return
        gs  = session.engine.get_game_state()
        winner = gs.get('winner')
        if winner == 'white':
            w_score, b_score = 1.0, 0.0
        elif winner == 'black':
            w_score, b_score = 0.0, 1.0
        else:
            w_score, b_score = 0.5, 0.5

        w_r_before = w.glicko_rating
        b_r_before = b.glicko_rating

        game_type = getattr(session, 'game_type', 'casual_choice')
        snapshot = {
            "session": session.to_dict(),
            "engine_state": session.engine.to_persistence_dict(),
        }
        if game_type != 'ranked':
            _udb.record_game(
                white_id=white_uid, black_id=black_uid,
                white_username=getattr(session, 'white_username', None),
                black_username=getattr(session, 'black_username', None),
                result=winner or 'draw', game_type=game_type,
                white_before=w_r_before, black_before=b_r_before,
                white_after=w_r_before, black_after=b_r_before,
                played_at=time.time(), session_id=session.session_id,
                game_snapshot=snapshot,
            )
            session.white_elo_change = 0
            session.black_elo_change = 0
            session.elo_applied = True
            return

        w_r_new, w_rd_new, w_vol_new = _glicko2_update(
            w.glicko_rating, w.glicko_rd, w.volatility,
            b.glicko_rating, b.glicko_rd, w_score,
        )
        b_r_new, b_rd_new, b_vol_new = _glicko2_update(
            b.glicko_rating, b.glicko_rd, b.volatility,
            w.glicko_rating, w.glicko_rd, b_score,
        )

        _udb.update_glicko2(white_uid, w_r_new, w_rd_new, w_vol_new)
        _udb.update_glicko2(black_uid, b_r_new, b_rd_new, b_vol_new)
        _udb.record_game(
            white_id=white_uid, black_id=black_uid,
            white_username=getattr(session, 'white_username', None),
            black_username=getattr(session, 'black_username', None),
            result=winner or 'draw',
            game_type='ranked',
            white_before=w_r_before, black_before=b_r_before,
            white_after=w_r_new,    black_after=b_r_new,
            played_at=time.time(),  session_id=session.session_id,
            game_snapshot=snapshot,
        )

        session.white_elo_change = round(w_r_new - w_r_before)
        session.black_elo_change = round(b_r_new - b_r_before)
        session.elo_applied = True
    except Exception:
        log.exception("Failed to apply rating result for session %s", session.session_id)


# Keep old name as alias so existing call-sites don't break
_apply_elo = _apply_glicko2


# ── Ban ───────────────────────────────────────────────────────────────────────

class BanRequest(BaseModel):
    player_color: str
    country: str
    player_id: str


@router.post("/session/{session_id}/ban")
def submit_ban(request: Request, session_id: str, body: BanRequest):
    with _locked_session(session_id) as session:
        if getattr(session, 'game_type', 'casual_choice') == 'casual_choice':
            raise HTTPException(400, "This session does not use bans")
        if session.status != 'waiting':
            raise HTTPException(400, "Game already started")
        _verify_player(session, body.player_color, body.player_id, request)
        try:
            Country[body.country]
        except KeyError:
            raise HTTPException(400, "Invalid country")

        if body.player_color == 'white':
            session.white_ban = body.country
        else:
            session.black_ban = body.country

        wb = getattr(session, 'white_ban', None)
        bb = getattr(session, 'black_ban', None)
        if wb and bb:
            all_countries = list(Country)
            banned = {Country[wb], Country[bb]}
            available = [c for c in all_countries if c not in banned]
            if len(available) < 2:
                available = all_countries
            w_country, b_country = _random.sample(available, 2)
            session.white_country_choice = w_country.value
            session.black_country_choice = b_country.value
            session.white_ready = True
            session.black_ready = True
            if not session.start_game(w_country, b_country):
                raise HTTPException(500, "Failed to start game")

        session.touch()
        session_manager.save(session)
        notify_session(session_id)
        return _session_view(session, body.player_color)



_ABANDON_TIMEOUT = 300  # seconds (5 min) before an absent player forfeits
_WAITING_ABANDON_TIMEOUT = 45  # pre-game lobbies should fail fast, without rating changes


class HeartbeatRequest(BaseModel):
    player_id: str


def _apply_abandonment_if_due(session, now: float) -> bool:
    """Finish an active PvP game once exactly one player has exceeded the absence limit."""
    if session.status != "playing" or getattr(session, "bot_color", None) or not session.engine:
        return False
    white_gone = now - getattr(session, "white_last_active", now) >= _ABANDON_TIMEOUT
    black_gone = now - getattr(session, "black_last_active", now) >= _ABANDON_TIMEOUT
    if white_gone == black_gone:
        return False
    from ..models.types import Color
    winner_color = "black" if white_gone else "white"
    session.engine.game_over = True
    session.engine.winner = Color.WHITE if winner_color == "white" else Color.BLACK
    session.engine.termination_reason = "abandonment"
    session.status = "finished"
    _apply_elo(session)
    session_manager.save(session)
    notify_session(session.session_id)
    event("game.ended", session_id=session.session_id, reason="abandonment",
          winner=winner_color)
    return True


@router.post("/session/{session_id}/heartbeat")
@limiter.limit("20/minute")
async def session_heartbeat(request: Request, session_id: str, body: HeartbeatRequest):
    # Heartbeats used to save a worker-local cached engine. On multi-worker
    # Render deployments that could overwrite a newer move/clock every 30s.
    # Serialize with moves and reload the authoritative row before changing
    # presence metadata.
    return await asyncio.to_thread(_heartbeat_impl, request, session_id, body)


def _heartbeat_impl(request: Request, session_id: str, body: HeartbeatRequest):
    with _locked_session(session_id) as session:
        now = time.time()
        if session.white_player_id == body.player_id:
            if not session.verify_player_token("white", request.headers.get("x-player-token")):
                raise HTTPException(status_code=403, detail="Invalid player seat credential")
        elif session.black_player_id == body.player_id:
            if not session.verify_player_token("black", request.headers.get("x-player-token")):
                raise HTTPException(status_code=403, detail="Invalid player seat credential")
        else:
            raise HTTPException(status_code=403, detail="Player is not part of this session")

        # Ban and country-selection sessions are not real games yet. If one
        # participant closes the page instead of using Leave, the remaining
        # participant's heartbeat authoritatively closes the lobby. No win,
        # loss, clock result, or rating change is recorded.
        if session.status == "waiting" and session.white_player_id and session.black_player_id:
            opponent_last_active = (session.black_last_active
                                    if session.white_player_id == body.player_id
                                    else session.white_last_active)
            if now - opponent_last_active >= _WAITING_ABANDON_TIMEOUT:
                session_manager.delete_session(session_id)
                notify_session(session_id)
                return {"ok": True, "cancelled": True, "reason": "pregame_departure"}

        if _apply_abandonment_if_due(session, now):
            return {"ok": True, "game_over": True, "reason": "abandonment"}
        if session.white_player_id == body.player_id:
            session.white_last_active = now
        else:
            session.black_last_active = now
        session.touch()
        session_manager.save(session)
        notify_session(session_id)
        return {"ok": True}


def _abandonment_due(session, now: float) -> bool:
    if session.status != "playing" or getattr(session, "bot_color", None) or not session.engine:
        return False
    white_gone = now - getattr(session, "white_last_active", now) >= _ABANDON_TIMEOUT
    black_gone = now - getattr(session, "black_last_active", now) >= _ABANDON_TIMEOUT
    return white_gone != black_gone


def _concede_if_due(session_id: str) -> bool:
    """Re-check abandonment on the authoritative row under the game lock, so a
    forfeit can never overwrite a move or heartbeat that just landed."""
    try:
        with _locked_session(session_id, wait=1.0) as session:
            return _apply_abandonment_if_due(session, time.time())
    except HTTPException:
        return False


async def _auto_concede_loop():
    """Background task: forfeit a player who has been absent for 5 minutes in a live game."""
    while True:
        await asyncio.sleep(30)
        # One database advisory lock elects a single worker for each cycle.
        lock = coordination.advisory_lock("leader:concede_loop")
        acquired = await asyncio.to_thread(lock.__enter__)
        if not acquired:
            await asyncio.to_thread(lock.__exit__, None, None, None)
            continue
        try:
            now = time.time()
            sessions = await asyncio.to_thread(session_manager.get_active_playing_sessions)
            for session in sessions:
                if _abandonment_due(session, now):
                    await asyncio.to_thread(_concede_if_due, session.session_id)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Auto-concede loop failed")
        finally:
            await asyncio.to_thread(lock.__exit__, None, None, None)


@router.get("/session/{session_id}/legal-moves/{piece_pos}")
async def get_legal_moves(session_id: str, piece_pos: str):
    # Always calculate from the authoritative position. Previously a request
    # routed to a stale worker could reject a perfectly legal piece selection.
    # Each save is a single-row UPSERT, so a fresh read always sees one complete
    # turn.  Taking the move lock here made selections collide with moves and
    # heartbeats and fail with 409.
    session = await asyncio.to_thread(session_manager.reload_from_db, session_id)
    return await asyncio.to_thread(_legal_moves_impl, session, piece_pos)


def _legal_moves_impl(session, piece_pos: str):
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
