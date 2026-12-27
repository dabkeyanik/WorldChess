"""The Learn page's openings (frontend/src/data/openings.json) match the shipped opening book."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = json.loads((ROOT / "frontend" / "src" / "data" / "openings.json").read_text())
BOOK = json.loads((ROOT / "backend" / "app" / "data" / "opening_book.json").read_text())["book"]


def test_every_opening_is_named_and_has_games():
    assert len(DATA["openings"]) > 40
    for opening in DATA["openings"]:
        assert opening["idea"], opening["id"]
        assert len(opening["games"]) >= 2
        for key in opening["games"]:
            assert key in DATA["games"]


def test_lessons_follow_the_book():
    for key, game in DATA["games"].items():
        positions, line = BOOK[key], ""
        for ply in game["plies"]:
            assert ply["uci"] == positions[line][0][0], (key, line)
            assert len(ply["board"]) == 64
            line = (line + " " + ply["uci"]).strip()
