"""The game board's material count (frontend/src/engine/pieceValues.ts) uses Game
Review's piece values; this keeps the two copies the same."""
import re
from pathlib import Path

from app.models.types import Country
from app.services.analysis_engine import JUDGE_VALUES, MATERIAL

SOURCE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "engine" / "pieceValues.ts"


def _frontend_values():
    text = SOURCE.read_text()
    table = text[text.index("PIECE_VALUES"):]
    table = table[: table.index("};")]
    values = {}
    for country, body in re.findall(r"(\w+): \{([^}]*)\}", table):
        values[country] = {kind: int(v) for kind, v in re.findall(r"(\w+): (-?\d+)", body)}
    standard = dict(re.findall(r"(\w+): (\d+)", text[text.index("STANDARD"):text.index("};")]))
    return values, {k: int(v) for k, v in standard.items()}


def test_frontend_piece_values_match_game_review():
    values, standard = _frontend_values()
    assert standard == {kind.value: value for kind, value in MATERIAL.items()}
    for country in Country:
        fitted = {kind.value: v for kind, v in JUDGE_VALUES.get(country, {}).items() if kind.value != "king"}
        assert values.get(country.value, {}) == fitted, country
