"""
API routes for the World Chess backend
"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import Optional
from slowapi import Limiter
from slowapi.util import get_remote_address
from .models.types import Country, Color, Position, Move, PieceType
from .models.session import GameSession
from .state import session_manager

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)


class JoinRequest(BaseModel):
    player_id: str


class StartRequest(BaseModel):
    white_country: str
    black_country: str


class GulagRequest(BaseModel):
    player_color: str
    position: Optional[str] = None


class CartelBossRequest(BaseModel):
    player_color: str
    position: str


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/countries")
def get_countries():
    return {"countries": [c.value for c in Country]}


@router.post("/session")
@limiter.limit("20/minute")
def create_session(request: Request):
    session = session_manager.create_session()  # save() called inside
    return {"session_id": session.session_id, "status": session.status}


@router.get("/session/{session_id}")
def get_session(session_id: str, player_id: Optional[str] = None):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    data = session.to_dict()
    # Redact the opponent's cartel boss to preserve secrecy
    gs = data.get("game_state")
    if gs:
        if player_id == session.white_player_id:
            gs["black_cartel_boss"] = None
        elif player_id == session.black_player_id:
            gs["white_cartel_boss"] = None
        else:
            gs["white_cartel_boss"] = None
            gs["black_cartel_boss"] = None
    return data


@router.post("/session/{session_id}/join")
def join_session(session_id: str, body: JoinRequest):
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.add_player(body.player_id):
        session.touch()
        session_manager.save()
        player_color = "white" if session.white_player_id == body.player_id else "black"
        return {"session_id": session_id, "player_color": player_color}
    # Session is full — join as spectator
    session.add_spectator(body.player_id)
    session.touch()
    return {"session_id": session_id, "player_color": "spectator"}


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
    return session.to_dict()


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
            session_manager.save()
            return session.engine.get_game_state()
        raise HTTPException(status_code=400, detail="Invalid move")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/session/{session_id}/gulag")
def set_gulag(session_id: str, body: GulagRequest):
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        color = Color.WHITE if body.player_color == "white" else Color.BLACK
        rules = session.engine.white_rules if color == Color.WHITE else session.engine.black_rules
        if not hasattr(rules, "set_gulag"):
            raise HTTPException(status_code=400, detail="This country does not have a gulag")
        if body.position:
            pos = Position.from_notation(body.position)
            piece = session.engine.board.get_piece(pos)
            if not piece or piece.color != color:
                raise HTTPException(status_code=400, detail="No valid piece at that position")
            rules.set_gulag(piece)
        else:
            rules.set_gulag(None)
        session.touch()
        session_manager.save()
        return session.engine.get_game_state()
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
        if not piece or piece.color != color or piece.type.value != "pawn":
            raise HTTPException(status_code=400, detail="No valid pawn at that position")
        rules.set_cartel_boss(piece)
        session.touch()
        session_manager.save()
        return session.engine.get_game_state()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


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

    requested_by = getattr(session, 'rematch_requested_by', None)
    if requested_by is None or requested_by == player_color:
        session.rematch_requested_by = player_color
        session.touch()
        session_manager.save()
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
    return {"ok": True}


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
