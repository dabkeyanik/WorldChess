from app.bot import _run_search
from app.models.engine import GameEngine
from app.models.types import Color, Country, Move, Position


def _move(engine: GameEngine, start: str, end: str) -> None:
    assert engine.make_move(Move(Position.from_notation(start), Position.from_notation(end)))


def test_medium_bot_does_not_repeat_observed_knight_blunder():
    """Regression for the reported France–India game.

    The old evaluator played Ne5-d3 with no sufficient attack. White's queen
    and c2 pawn could legally take the protected Indian knight, losing it for
    no compensation.
    """
    engine = GameEngine(Country.FRANCE, Country.INDIA)
    for start, end in [
        ("e2", "e4"), ("g8", "f6"),
        ("b1", "c3"), ("f6", "e4"),
        ("d1", "e2"), ("e4", "c3"),
        ("d2", "c3"), ("b8", "c6"),
        ("c1", "e3"), ("a7", "a5"),
        ("e1", "c1"), ("c6", "e5"),
        ("f2", "f4"),
    ]:
        _move(engine, start, end)

    selected = _run_search(engine, Color.BLACK, max_depth=2)

    assert selected is not None
    assert (selected.from_pos.to_notation(), selected.to_pos.to_notation()) != ("e5", "d3")
