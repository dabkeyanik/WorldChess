"""What the server sends the browser's copy of the Rust core (engine_core.review_plan,
core_position): the positions the server itself would analyze, with their history."""
import random

from app.models.engine import GameEngine
from app.models.types import Country
from app.services import analysis_engine, engine_core


def _game(seed: int, white: Country, black: Country, plies: int) -> GameEngine:
    rng = random.Random(seed)
    engine = GameEngine(white, black)
    for _ in range(plies):
        moves = [m for _, options in engine.get_legal_moves_for_player(engine.current_player) for m in options]
        if engine.game_over or not moves:
            break
        engine.make_move(rng.choice(moves))
    return engine


def test_plan_positions_are_the_recorded_plies():
    for seed, white, black in ((1, Country.GERMANY, Country.JAPAN), (2, Country.UK, Country.NORMAL),
                               (3, Country.FRANCE, Country.JAPAN), (4, Country.COLOMBIA, Country.JAPAN),
                               (5, Country.UK, Country.COLOMBIA)):
        engine = _game(seed, white, black, 24)
        plan = engine_core.review_plan(engine)
        assert len(plan["positions"]) == len(engine.move_history) + 1 == len(plan["plies"]) + 1
        history: set = set()
        for ply, step in enumerate(plan["positions"]):
            history = (history - set(step["remove"])) | set(step["add"])
            expected = engine_core.core_position(analysis_engine.position_at_ply(engine, ply))
            assert step["position"] == expected["position"], ply
            assert sorted(history) == expected["history"], ply


def test_settings_match_the_review():
    settings = engine_core.studio_settings()
    assert settings["config"][-2:] == [analysis_engine.SEARCH_VERSION, analysis_engine.EVALUATION_VERSION]
    for passes, values in (("refined_config", analysis_engine.REFINED_REVIEW), ("final_config", analysis_engine.FINAL_REVIEW)):
        assert settings[passes] == [*values, analysis_engine.SEARCH_VERSION, analysis_engine.EVALUATION_VERSION]
    # Each pass looks deeper than the one before it.
    assert settings["config"][0] < settings["refined_config"][0] < settings["final_config"][0]
    assert engine_core.review_plan(GameEngine(Country.NORMAL, Country.UK))["profile"] == settings["profile"]
