"""The Learn page's openings (frontend/src/data/openings.json) match the shipped opening book."""
import json
import math
from pathlib import Path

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
    for key, game in DATA["games"].items():
        positions, line = BOOK[key], ""
        for ply in game["plies"]:
            assert ply["uci"] == positions[line][0][0], (key, line)
            assert len(ply["board"]) == 64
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
