from app.models.engine import GameEngine
from app.models.types import Country, Move, Position


def move(engine: GameEngine, source: str, target: str) -> None:
    assert engine.make_move(Move(Position.from_notation(source), Position.from_notation(target)))


def test_threefold_repetition_ends_game_and_survives_persistence():
    engine = GameEngine(Country.NORMAL, Country.UK)
    cycle = (("g1", "f3"), ("g8", "f6"), ("f3", "g1"), ("f6", "g8"))
    for _ in range(2):
        for source, target in cycle:
            move(engine, source, target)

    restored = GameEngine.from_persistence_dict(engine.to_persistence_dict())
    for source, target in cycle:
        if restored.game_over:
            break
        move(restored, source, target)

    assert restored.game_over
    assert restored.winner is None
    assert restored.termination_reason == "draw_repetition"
