"""The Learn page's openings (frontend/src/data/openings.json) match the shipped opening book."""
import json
import math
from pathlib import Path

from app.services import opening_book

ROOT = Path(__file__).resolve().parents[2]
DATA = json.loads((ROOT / "frontend" / "src" / "data" / "openings.json").read_text())
BOOK = json.loads((ROOT / "backend" / "app" / "data" / "opening_book.json").read_text())["book"]


def test_every_opening_is_named_and_has_games():
    assert len(DATA["openings"]) > 40
    for opening in DATA["openings"]:
        assert opening["idea"], opening["id"]
        assert opening["games"], opening["id"]
        for key in opening["games"]:
            assert key in DATA["games"]


def test_lessons_follow_the_book():
    """Every taught move, main line and variation, is a book move (the searched book
    plus the Learn lines), and main lines follow the searched book while it lasts."""
    lines = json.loads((ROOT / "backend" / "app" / "data" / "opening_lines.json").read_text())["book"]
    merged = opening_book.merge(BOOK, lines)
    for key, game in DATA["games"].items():
        positions, line = merged[key], ""
        for ply in game["plies"]:
            assert len(ply["board"]) == 64
            searched = BOOK[key].get(line)
            if searched:
                assert ply["uci"] == searched[0][0], (key, line)
            assert ply["uci"] in [m[0] for m in positions.get(line, [])], (key, line)
            line = (line + " " + ply["uci"]).strip()
        for variation in game.get("variations", []):
            line = " ".join(p["uci"] for p in game["plies"][:variation["at"]])
            for ply in variation["plies"]:
                assert ply["uci"] in [m[0] for m in positions.get(line, [])], (key, line)
                line = (line + " " + ply["uci"]).strip()


def test_taught_lines_leave_the_country_a_fair_chance():
    """No lesson ends with the country close to lost by Game Review's winning chance."""
    countries = set()
    for opening in DATA["openings"]:
        countries.add(opening["country"])
        for key in opening["games"]:
            white = 0.5 + 0.5 * math.tanh(DATA["games"][key]["plies"][-1]["eval"] / 12.5)
            chance = white if opening["side"] == "white" else 1 - white
            assert chance >= 0.35, (opening["id"], key, round(chance, 2))
    assert len(countries) == 15


def test_bots_keep_to_the_close_book_moves(monkeypatch):
    """A variation's move up to a pawn worse is Book for Game Review, but bots don't play it."""
    import random
    from app.models.engine import GameEngine
    from app.models.types import Country
    engine = GameEngine(Country.NORMAL, Country.UK)
    book = {"NORMAL|UK": {"": [["b1c3", 0.40], ["g1f3", 0.20], ["a2a3", -0.30]]}}
    monkeypatch.setattr(opening_book, "_book", lambda: book)
    picks = {opening_book._uci(opening_book.choose_book_move(engine, random.Random(seed))) for seed in range(60)}
    assert picks == {"b1c3", "g1f3"}
    weak = next(m for p in engine.board.get_all_pieces(engine.current_player)
                for m in engine.get_effective_legal_moves(p) if opening_book._uci(m) == "a2a3")
    assert opening_book.is_book_move(engine, weak)
