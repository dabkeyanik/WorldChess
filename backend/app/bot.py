"""
Claude-powered bot for World Chess variant.
Generates legal moves server-side, asks Claude to pick one, validates before applying.
"""

import os
import json
import random
from typing import List, Optional, Tuple

import anthropic

from .models.types import Color, PieceType
from .models.engine import GameEngine

_client: Optional[anthropic.AsyncAnthropic] = None


def _get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY environment variable is not set")
        _client = anthropic.AsyncAnthropic(api_key=api_key)
    return _client


# Static rules description — sent as a cached system prompt block.
# Put all static content here so the cache hit covers the expensive part.
RULES_PROMPT = """\
You are playing a custom chess variant called World Chess, where each player's pieces \
follow different rules based on their assigned country.

Standard chess rules apply unless overridden below.
IMPORTANT: The game ends when a player's royal piece is CAPTURED — there is no check or \
checkmate, the royal piece must actually be taken.

COUNTRY RULES

USA: No rooks. Pawns attack in place — when a pawn would capture diagonally, the enemy \
piece is removed but the pawn stays on its original square.

UK: No queen. King moves like a queen (any distance, any direction) but retains castling \
rights. Pawns can also capture directly forward (in addition to standard diagonal captures).

FRANCE: Pawns can always perform en passant against any adjacent enemy pawn (not only after \
a double pawn push). The queen is automatically removed from the board on France's move 15.

GERMANY: One bishop removed at setup (the one whose color differs from the king's square). \
Knights explode on capture: the knight is sacrificed and all enemy pieces in the 3×3 area \
around the target square are destroyed.

VATICAN CITY: Knights replaced by bishops. The pawns in front of those new bishops are \
removed. The King (the Pope) moves 1 or 2 squares in any of the 8 directions but cannot \
jump over pieces, and retains castling rights.

SAUDI ARABIA: Rooks replaced by knights. Bishops explode on capture: the bishop is \
sacrificed and all enemy pieces in the 3×3 area around the target square are destroyed.

INDIA: Bishops replaced by pawns. The same knight cannot move two turns in a row. Knights \
require 2 enemy attackers on their square to be captured.

JEFF: Rooks replaced by bishops. Queen moves like a rook (straight lines only). Queen \
explodes on capture: queen sacrificed, ALL pieces (both colors) in the 5×5 area destroyed.

JAPAN: Rooks and knights both replaced by bishops. All bishops explode on capture (3×3 \
blast, opponent pieces only). Pawns promote one rank early and can only become bishops.

NDONGO: King replaced by a second queen. Knights replaced by pawns (their rank-2 squares \
are also cleared). When one queen is captured, the surviving queen converts to a king. \
Royal piece must be captured to end the game.

RUSSIA: King (the Tsar) moves like a queen but retains castling rights. Pawns can retreat \
any number of squares backward along their file. When a Russian piece is captured it enters \
the "gulag"; if Russia later captures an enemy piece of the same type, the gulag piece \
revives at its original square.

AUSTRALIA: Pawns start on the 5th rank and move backward (toward rank 1 for white, rank 8 \
for black). Pawns promote at their own back rank. Any piece that captures an Australian \
bishop is poisoned and dies within 1-2 turns unless it returns to its starting rank.

MEXICO: Sliding pieces (rook, bishop, queen) can pass through their own pawns as if they \
were transparent. Mexican pawns on the 4th rank act as a wall — enemy pieces cannot cross \
any file where a Mexican pawn stands on that rank. Pawns cannot promote.

COLOMBIA: One pawn is secretly designated as the Cartel Boss. The Boss may move sideways \
one square once per game. If the Boss promotes, Colombia gains a queen and one captured pawn \
is revived. If the Boss is captured before promoting, all pawn promotion is disabled.

---
You will be given the board, the countries each player is using, and the full list of legal \
moves for your color. You MUST choose exactly one move from that list — never invent a move.
Respond with ONLY valid JSON and nothing else:
  Normal move:    {"from": "e2", "to": "e4"}
  With promotion: {"from": "e7", "to": "e8", "promotion": "queen"}
"""


def _board_to_text(engine: GameEngine) -> str:
    symbols = {
        ("pawn", "white"): "wP", ("rook", "white"): "wR",
        ("knight", "white"): "wN", ("bishop", "white"): "wB",
        ("queen", "white"): "wQ", ("king", "white"): "wK",
        ("pawn", "black"): "bP", ("rook", "black"): "bR",
        ("knight", "black"): "bN", ("bishop", "black"): "bB",
        ("queen", "black"): "bQ", ("king", "black"): "bK",
    }
    grid = [["." for _ in range(8)] for _ in range(8)]
    for row in engine.board.board:
        for piece in row:
            if piece:
                grid[piece.position.rank][piece.position.file] = symbols.get(
                    (piece.type.value, piece.color.value), "??"
                )
    lines = ["   a  b  c  d  e  f  g  h"]
    for rank in range(7, -1, -1):
        lines.append(f"{rank + 1}  {'  '.join(grid[rank])}")
    return "\n".join(lines)


def _legal_move_strings(engine: GameEngine, color: Color) -> List[str]:
    moves = []
    for piece in engine.board.get_all_pieces(color):
        for move in engine.get_effective_legal_moves(piece):
            s = f"{move.from_pos.to_notation()}-{move.to_pos.to_notation()}"
            if move.promotion_to:
                s += f"={move.promotion_to.value}"
            moves.append(s)
    return moves


async def pick_move(
    engine: GameEngine, bot_color: Color
) -> Optional[Tuple[str, str, Optional[PieceType]]]:
    """Ask Claude to pick a move. Returns (from_sq, to_sq, promotion) or None if no moves.
    Falls back to a random legal move if Claude returns an invalid or unparseable response."""
    legal = _legal_move_strings(engine, bot_color)
    if not legal:
        return None

    user_content = (
        f"White is playing as {engine.white_country.value}. "
        f"Black is playing as {engine.black_country.value}.\n"
        f"It is {bot_color.value}'s turn.\n\n"
        f"Board (wP=white pawn, bK=black king, dot=empty):\n"
        f"{_board_to_text(engine)}\n\n"
        f"Legal moves for {bot_color.value}:\n"
        + "\n".join(legal)
    )

    client = _get_client()
    response = await client.messages.create(
        model="claude-opus-4-7",
        max_tokens=128,
        system=[
            {
                "type": "text",
                "text": RULES_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": user_content}],
    )

    text = response.content[0].text.strip()
    from_sq = to_sq = promo_str = None
    try:
        start, end = text.find("{"), text.rfind("}") + 1
        data = json.loads(text[start:end])
        from_sq = data.get("from", "").strip()
        to_sq = data.get("to", "").strip()
        promo_str = data.get("promotion", "").strip().lower() or None
    except Exception:
        pass

    # Validate the move is in the legal list; fall back to random if not
    chosen = f"{from_sq}-{to_sq}" if from_sq and to_sq else None
    if not chosen or not any(m.startswith(chosen) for m in legal):
        chosen = random.choice(legal)
        parts = chosen.split("-")
        from_sq = parts[0]
        rest = parts[1]
        to_sq, _, promo_str = rest.partition("=")
        promo_str = promo_str or None

    promotion: Optional[PieceType] = None
    if promo_str:
        try:
            promotion = PieceType(promo_str)
        except ValueError:
            promotion = PieceType.QUEEN

    return from_sq, to_sq, promotion
