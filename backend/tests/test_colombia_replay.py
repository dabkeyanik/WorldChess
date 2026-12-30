"""Replays of a Colombia game (review, analysis, the browser's review plan) keep the
game's own target square and El Dorado piece instead of drawing a new target."""
import random

from app.models.engine import GameEngine
from app.models.types import Color, Country, Move, PieceType, Position
from app.services import analysis_engine, bot, engine_core


def _colombia(engine: GameEngine, color: Color):
    return engine.white_rules if color == Color.WHITE else engine.black_rules


def _state(engine: GameEngine, color: Color):
    rules = _colombia(engine, color)
    return (rules.target_square.to_notation() if rules.target_square else None,
            rules.cartel_boss.position.to_notation() if rules.cartel_boss else None,
            rules.cartel_boss_dead, rules.cartel_boss_selected)


def _random_game(seed: int, white: Country, black: Country, colombia: Color, plies: int):
    """A game of random moves; the Colombia side picks a random Boss before its first move.

    Returns the game and the Colombia side's state after each number of moves.
    """
    rng = random.Random(seed)
    engine = GameEngine(white, black)
    states = []
    for _ in range(plies):
        if engine.current_player == colombia and not _colombia(engine, colombia).cartel_boss_selected:
            pieces = [p for p in engine.board.get_all_pieces(colombia)
                      if p.type not in (PieceType.QUEEN, PieceType.KING)]
            engine.choose_cartel_boss(colombia, rng.choice(pieces))
        states.append(_state(engine, colombia))
        moves = [m for _, options in engine.get_legal_moves_for_player(engine.current_player) for m in options]
        if engine.game_over or not moves:
            break
        engine.make_move(rng.choice(moves))
    else:
        states.append(_state(engine, colombia))
    return engine, states


def test_replays_keep_the_target_and_the_boss():
    for seed, white, black, colombia in ((1, Country.COLOMBIA, Country.JAPAN, Color.WHITE),
                                         (2, Country.UK, Country.COLOMBIA, Color.BLACK),
                                         (3, Country.COLOMBIA, Country.GERMANY, Color.WHITE)):
        engine, states = _random_game(seed, white, black, colombia, 30)
        engine = GameEngine.from_persistence_dict(engine.to_persistence_dict())
        plies = len(engine.move_history)
        assert plies >= 10
        for ply in range(plies + 1):
            want = states[ply]
            for replay in (analysis_engine.position_at_ply(engine, ply), bot.position_at_ply(engine, ply)):
                assert _state(replay, colombia) == want, (seed, ply)
        plan = engine_core.review_plan(engine)
        assert len(plan["plies"]) == plies
        for ply, step in enumerate(plan["positions"]):
            expected = engine_core.core_position(analysis_engine.position_at_ply(engine, ply))
            assert step["position"] == expected["position"], (seed, ply)


def _boss_reaches_target() -> GameEngine:
    """White Colombia's knight from b1 reaches its target c8, becomes a queen and takes on b7."""
    engine = GameEngine(Country.COLOMBIA, Country.NORMAL)
    engine.white_rules.target_square = Position.from_notation("c8")
    engine.cartel_setup["white"]["target"] = "c8"
    engine.choose_cartel_boss(Color.WHITE, engine.board.get_piece(Position.from_notation("b1")))
    for frm, to in (("b1", "a3"), ("h7", "h6"), ("a3", "b5"), ("h6", "h5"), ("b5", "d6"),
                    ("h5", "h4"), ("d6", "c8"), ("g7", "g6"), ("c8", "b7"), ("g6", "g5")):
        assert engine.make_move(Move(Position.from_notation(frm), Position.from_notation(to))), (frm, to)
    assert engine.board.get_piece(Position.from_notation("b7")).type == PieceType.QUEEN
    return engine


def _queen_on_b7(engine: GameEngine) -> bool:
    piece = analysis_engine.position_at_ply(engine, 10).board.get_piece(Position.from_notation("b7"))
    return piece is not None and piece.type == PieceType.QUEEN


def test_a_boss_that_reached_its_target_replays():
    engine = GameEngine.from_persistence_dict(_boss_reaches_target().to_persistence_dict())
    assert _queen_on_b7(engine)
    assert len(engine_core.review_plan(engine)["plies"]) == 10
    assert bot.position_at_ply(engine, 10).board.get_piece(Position.from_notation("b7")).type == PieceType.QUEEN


def test_games_saved_before_the_setup_was_kept_are_inferred():
    engine, states = _random_game(1, Country.COLOMBIA, Country.JAPAN, Color.WHITE, 30)
    data = engine.to_persistence_dict()
    data.pop("cartel_setup")
    legacy = GameEngine.from_persistence_dict(data)
    assert legacy.cartel_setup is None
    assert states[-1][1] is not None   # El Dorado is alive, so it can be traced back
    assert _state(analysis_engine.position_at_ply(legacy, len(legacy.move_history)), Color.WHITE) == states[-1]

    data = _boss_reaches_target().to_persistence_dict()
    data.pop("cartel_setup")
    legacy = GameEngine.from_persistence_dict(data)
    assert legacy._infer_cartel_setup()["white"] == {"target": "c8", "boss": [{"ply": 0, "square": "b1"}]}
    assert _queen_on_b7(legacy)
