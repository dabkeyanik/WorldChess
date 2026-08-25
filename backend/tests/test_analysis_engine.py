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
