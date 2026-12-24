"""Correctness and contract tests for the Studio-only reversible search."""

import pytest

from app.analysis_engine import SearchPosition, analyze_position
from app.models.engine import GameEngine
from app.models.types import Color, Country


@pytest.mark.parametrize("white,black", [
    (Country.FRANCE, Country.AUSTRALIA),
    (Country.AUSTRALIA, Country.USA),
    (Country.COLOMBIA, Country.RUSSIA),
    (Country.JEFF, Country.NDONGO),
    (Country.GERMANY, Country.JAPAN),
    (Country.INDIA, Country.MEXICO),
])
def test_make_unmake_restores_every_persisted_variant_field(white, black):
    source = GameEngine(white, black)
    position = SearchPosition(source)
    original = position.engine.to_persistence_dict()
    original_hash = position.hash

    for move in position.moves()[:8]:
        position.make(move)
        position.unmake()
        assert position.hash == original_hash
        assert position.engine.to_persistence_dict() == original


def test_analysis_is_multipv_measurable_and_does_not_mutate_source():
    engine = GameEngine(Country.AUSTRALIA, Country.COLOMBIA)
    original = engine.to_persistence_dict()
    result = analyze_position(engine, max_depth=2, time_limit=1, multipv=5)

    assert engine.to_persistence_dict() == original
    assert result["engine"] == "WorldChess Reversible Analysis"
    assert result["completed_depth"] == 2
    assert result["requested_depth"] == 2
    assert result["selective_depth"] >= 2
    assert result["nodes"] > 0
    assert result["nodes_per_second"] > 0
    assert result["engine_clones"] == 1
    assert len(result["top_lines"]) == 5
    assert len({(line["move"]["from"], line["move"]["to"])
                for line in result["top_lines"]}) == 5
    assert all(line["principal_variation"] for line in result["top_lines"])


def test_reusable_analysis_cache_returns_completed_position_immediately():
    engine = GameEngine(Country.NORMAL, Country.USA)
    first = analyze_position(engine, max_depth=2, time_limit=1, multipv=4)
    second = analyze_position(engine, max_depth=2, time_limit=1, multipv=4)

    assert first["completed_depth"] == 2
    assert second["cache_hit"] is True
    assert second["elapsed_ms"] == 0
    assert second["best_move"] == first["best_move"]


# --- Search regressions found by replaying engine self-play games -----------

import time

from app.analysis_engine import INF, Context, _quiescence
from app.models.types import Position


def _played(white, black, *moves):
    """Play ``from-to`` moves through the real game rules."""
    engine = GameEngine(white, black, initial_time_seconds=10**6)
    for text in moves:
        frm, to = (Position.from_notation(part) for part in text.split("-"))
        move = next(m for m in engine.get_effective_legal_moves(engine.board.get_piece(frm))
                    if m.to_pos == to)
        engine.turn_start = time.time()
        assert engine.make_move(move), text
    return engine


def _move(position, text):
    frm, to = (Position.from_notation(part) for part in text.split("-"))
    return next(m for m in position.moves() if m.from_pos == frm and m.to_pos == to)


def test_quiescence_resolves_captures_below_deep_leaves():
    # 1.e4 d6 2.Qg4?? hangs the queen to ...Bxg4. The capture search used to
    # compare the ply from the root against its own limit, so every leaf at
    # depth 4 or more was scored without looking at a single capture.
    position = SearchPosition(_played(Country.NORMAL, Country.MEXICO, "e2-e4", "d7-d6", "d1-g4"))
    ctx = Context(time.monotonic() + 30, None, 0)
    stand_pat, _ = _quiescence(position, -INF, INF, ctx, ply=0, qply=99)
    resolved, line = _quiescence(position, -INF, INF, ctx, ply=8)

    assert resolved < stand_pat - 600
    assert line and line[0].to_pos == Position.from_notation("g4")


@pytest.mark.parametrize("white,black", [
    (Country.NORMAL, Country.MEXICO),
    (Country.FRANCE, Country.GERMANY),
    (Country.UK, Country.SAUDI_ARABIA),
])
def test_root_pruning_keeps_the_exact_best_score(white, black):
    engine = _played(white, black, "e2-e4", "e7-e5")
    pruned = analyze_position(engine, max_depth=3, time_limit=60, multipv=1)
    exact = analyze_position(engine, max_depth=3, time_limit=60, multipv=1, exact_roots=True)

    assert pruned["completed_depth"] == exact["completed_depth"] == 3
    assert pruned["score"] == exact["score"]
    assert len(exact["root_scores"]) == len(SearchPosition(engine).moves())
    # Moves refuted by the narrow window are not reported with a fake score.
    assert all(score == exact["root_scores"][key] for key, score in pruned["root_scores"].items())


def test_returning_to_a_game_position_scores_as_a_draw():
    # After 1.Nf3 Nf6 2.Ng1 Ng8 3.Nf3 Nf6 4.Ng1, ...Ng8 repeats a position
    # the game has already reached; repeating it once more would be a draw.
    engine = _played(Country.NORMAL, Country.MEXICO, "g1-f3", "g8-f6", "f3-g1", "f6-g8",
                     "g1-f3", "g8-f6", "f3-g1")
    position = SearchPosition(engine)
    position.make(_move(position, "f6-g8"))
    assert position.is_repetition()
    position.unmake()
    position.make(_move(position, "f6-h5"))
    assert not position.is_repetition()

    result = analyze_position(engine, max_depth=1, time_limit=10, multipv=5, exact_roots=True)
    assert result["root_scores"]["f6g8"] == 0


def test_repeating_a_position_inside_the_search_line_scores_as_a_draw():
    position = SearchPosition(_played(Country.NORMAL, Country.MEXICO, "g1-f3", "g8-f6"))
    for text in ("f3-g1", "f6-g8", "g1-f3"):
        position.make(_move(position, text))
        assert not position.is_repetition()
    # Back to the position at the root, then one more knight move repeats
    # the position reached after the first move of the line.
    position.make(_move(position, "g8-f6"))
    assert position.is_repetition()
    position.make(_move(position, "f3-g1"))
    assert position.is_repetition()


def test_irreversible_moves_end_the_repetition_window():
    position = SearchPosition(_played(Country.NORMAL, Country.MEXICO, "g1-f3", "g8-f6"))
    for text in ("f3-g1", "f6-g8", "e2-e4", "e7-e5"):
        position.make(_move(position, text))
    assert not position.is_repetition()
