"""Opening book: deeply searched first moves for every pairing of countries.

Built offline (see docs/OPENING_BOOK.md) by searching the first four moves of
each side for all 210 pairings of two different countries with the judge
evaluation (a mirror match has no book). Positions are keyed
by the moves played from the standard start, so a game set up by hand never
matches. Each entry lists one to three moves within 0.30 pawns of the best.

The Learn page's lines go further: four more moves of best play after each main
line, and variations up to a pawn worse at the book moves. Those positions are in
opening_lines.json (written by scripts/build_openings.py) and count as book too:
Game Review labels their moves Book. Bots still choose only among moves within
BOT_MARGIN of the best, so a variation's weaker move doesn't weaken them.
"""
import json
import os
import random
from functools import lru_cache
from typing import List, Optional

from ..models.engine import GameEngine
from ..models.types import Move

BOOK_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "opening_book.json")
LINES_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "opening_lines.json")
BOT_MARGIN = 0.30   # pawns
# Levels that play from the book. Beginner, Easy and Casual are meant to make
# mistakes from the first move, so they think for themselves.
BOOK_LEVELS = frozenset({"medium", "tough", "hard", "master", "grandmaster"})


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)["book"]
    except (OSError, ValueError, KeyError):
        return {}


def merge(book: dict, lines: dict) -> dict:
    """The searched book with the Learn lines' positions and moves added."""
    merged = {pairing: {key: list(moves) for key, moves in positions.items()} for pairing, positions in book.items()}
    for pairing, positions in lines.items():
        target = merged.setdefault(pairing, {})
        for key, moves in positions.items():
            known = target.setdefault(key, [])
            for uci, score in moves:
                if all(entry[0] != uci for entry in known):
                    known.append([uci, score])
    return merged


@lru_cache(maxsize=1)
def _book() -> dict:
    return merge(_load(BOOK_PATH), _load(LINES_PATH))


def _uci(move: Move) -> str:
    promotion = move.promotion_to.value if move.promotion_to else ""
    return move.from_pos.to_notation() + move.to_pos.to_notation() + promotion


def history_key(engine: GameEngine, moves: Optional[List[Move]] = None) -> str:
    played = moves if moves is not None else [move for move, _ in engine.move_history]
    return " ".join(_uci(move) for move in played)


@lru_cache(maxsize=None)
def _standard_start(white: str, black: str) -> tuple:
    from ..models.types import Country
    snapshot = GameEngine(Country(white), Country(black))._initial_snapshot
    return tuple(sorted(tuple(sorted(item.items())) for item in snapshot))


def _starts_from_todays_setup(engine: GameEngine) -> bool:
    """False for a game that began from another setup (an older rule set), which the book doesn't cover."""
    start = getattr(engine, "_initial_snapshot", None)
    if not start:
        return True
    current = tuple(sorted(tuple(sorted(item.items())) for item in start))
    return current == _standard_start(engine.white_country.value, engine.black_country.value)


def book_moves(engine: GameEngine) -> List[dict]:
    """Book moves for the position on ``engine``, best first, or []."""
    pairing = _book().get(f"{engine.white_country.value}|{engine.black_country.value}")
    if not pairing or not _starts_from_todays_setup(engine):
        return []
    return [{"move": uci, "score": score} for uci, score in pairing.get(history_key(engine), [])]


def is_book_move(engine: GameEngine, move: Move) -> bool:
    """Whether ``move`` is a book move in the position on ``engine``."""
    return any(entry["move"] == _uci(move) for entry in book_moves(engine))


def choose_book_move(engine: GameEngine, rng: Optional[random.Random] = None) -> Optional[Move]:
    """A legal book move, picked at random among the book's choices, or None."""
    entries = book_moves(engine)
    if not entries:
        return None
    sign = 1 if engine.current_player.value == "white" else -1
    best = max(entry["score"] * sign for entry in entries)
    entries = [entry for entry in entries if best - entry["score"] * sign <= BOT_MARGIN + 1e-9]
    legal = {}
    for piece in engine.board.get_all_pieces(engine.current_player):
        for move in engine.get_effective_legal_moves(piece):
            legal[_uci(move)] = move
    options = [legal[entry["move"]] for entry in entries if entry["move"] in legal]
    return (rng or random).choice(options) if options else None
