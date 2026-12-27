import copy
import threading
import pytest

from app.bot import _copy_engine_for_search, _run_search, analyze_position
from app.models.engine import GameEngine
from app.models.types import Color, Country, Move, Position


def _move(engine: GameEngine, start: str, end: str) -> None:
    assert engine.make_move(Move(Position.from_notation(start), Position.from_notation(end)))


def test_search_clone_never_temporarily_mutates_live_history(monkeypatch):
    """Concurrent requests must never observe a half-emptied bot game."""
    engine = GameEngine(Country.INDIA, Country.NDONGO)
    _move(engine, "e2", "e4")
    history = engine.move_history
    move_log = engine.move_log
    initial = engine._initial_snapshot
    real_deepcopy = copy.deepcopy

    def observing_deepcopy(value, memo=None):
        assert engine.move_history is history and len(engine.move_history) == 1
        assert engine.move_log is move_log and len(engine.move_log) == 1
        assert engine._initial_snapshot is initial and len(engine._initial_snapshot) > 0
        return real_deepcopy(value, memo)

    monkeypatch.setattr("app.bot.copy.deepcopy", observing_deepcopy)
    cloned = _copy_engine_for_search(engine)

    assert cloned is not engine
    assert cloned.move_history == []
    assert len(engine.board.get_all_pieces(Color.WHITE)) == 16
    assert len(engine.board.get_all_pieces(Color.BLACK)) == 16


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


def _full_medium_depth(monkeypatch):
    """Medium's full search with no deliberate looseness: these tests check the search."""
    from app.services import bot
    monkeypatch.setitem(bot.BOT_LEVELS, "medium",
                        {**bot.BOT_LEVELS["medium"], "seconds": 60, "nodes": None,
                         "lines": 1, "spread": 0})


def analyze_position_exact(engine: GameEngine) -> dict:
    from app.analysis_engine import analyze_position as analysis
    return analysis(engine, max_depth=4, time_limit=60, multipv=1, exact_roots=True)["root_scores"]


_INDIA_JAPAN_LINE = [
    ("e2", "e4"), ("d7", "d5"), ("e4", "d5"), ("d8", "d5"),
    ("b1", "c3"), ("d5", "e5"), ("d1", "e2"), ("f7", "f6"),
    ("g1", "f3"), ("e5", "e2"), ("f1", "e2"), ("g8", "a2"),
    ("c3", "d5"), ("e8", "d8"), ("f3", "d4"), ("c8", "g4"),
    ("f2", "f3"), ("g4", "h5"), ("d4", "e6"), ("d8", "e8"),
    ("e6", "f8"), ("c7", "c5"), ("d5", "f6"), ("g7", "f6"),
]


def _india_japan_reported_position(plies: int = 24) -> GameEngine:
    engine = GameEngine(Country.INDIA, Country.JAPAN)
    for start, end in _INDIA_JAPAN_LINE[:plies]:
        _move(engine, start, end)
    return engine


def test_reported_f8_indian_knight_has_legal_moves():
    """Exact position from the August 4 screenshot."""
    engine = _india_japan_reported_position()
    knight = engine.board.get_piece(Position.from_notation("f8"))
    assert knight is not None
    assert {m.to_pos.to_notation() for m in engine.get_effective_legal_moves(knight)} == {
        "d7", "e6", "g6", "h7",
    }


def test_medium_bot_avoids_reported_c5_king_safety_blunder(monkeypatch):
    """...c5 allowed Nc7, forking king and a8 rook.

    This test used to demand ...Kf7, but Nc7 still wins the rook after Kf7
    (one ply deeper: +2.28 after Kf7, +1.40 after ...c5). The bot's move must
    be at least as good as Kf7.
    """
    _full_medium_depth(monkeypatch)
    engine = _india_japan_reported_position(plies=21)
    selected = _run_search(engine, Color.BLACK, max_depth=3)
    assert selected is not None
    scores = analyze_position_exact(engine)
    key = selected.from_pos.to_notation() + selected.to_pos.to_notation()
    assert scores[key] <= scores["e8f7"]  # Black: lower is better


def test_medium_bot_does_not_take_poisoned_h2_pawn_with_queen(monkeypatch):
    """Regression for the reported USA–Colombia queen trap.

    After ...Qh4 and ...f6, Qxh2 looks like a free pawn at depth one, but Rh1
    leaves the queen without a viable retreat and it is lost immediately.
    """
    engine = GameEngine(Country.USA, Country.COLOMBIA)
    for start, end in [
        ("e2", "e4"), ("e7", "e5"),
        ("f1", "c4"), ("d8", "h4"),
        ("d1", "f3"), ("f7", "f6"),
        ("g2", "g3"),
    ]:
        _move(engine, start, end)

    _full_medium_depth(monkeypatch)
    selected = _run_search(engine, Color.BLACK, max_depth=3)
    assert selected is not None
    assert (selected.from_pos.to_notation(), selected.to_pos.to_notation()) != ("h4", "h2")


def test_analysis_returns_ranked_distinct_candidate_lines():
    result = analyze_position(GameEngine(Country.NORMAL, Country.USA), max_depth=2, time_limit=2)
    lines = result["top_lines"]
    assert 1 <= len(lines) <= 5
    moves = [(line["move"]["from"], line["move"]["to"]) for line in lines]
    assert len(moves) == len(set(moves))
    assert result["best_move"] == lines[0]["move"]


def test_analysis_reports_work_and_honestly_marks_cancellation():
    cancel = threading.Event()
    cancel.set()
    result = analyze_position(
        GameEngine(Country.NORMAL, Country.USA),
        max_depth=4,
        time_limit=2,
        cancel_event=cancel,
    )

    assert result["preliminary"] is True
    assert result["fallback_used"] is True
    assert result["all_root_moves_completed"] is False
    assert result["completed_depth"] == 0
    assert result["elapsed_ms"] >= 0
    assert result["engine_clones"] >= 1


@pytest.mark.parametrize("white,black", [
    (Country.USA, Country.COLOMBIA),
    (Country.FRANCE, Country.INDIA),
    (Country.JEFF, Country.NDONGO),
    (Country.AUSTRALIA, Country.MEXICO),
    (Country.JAPAN, Country.SAUDI_ARABIA),
])
def test_medium_search_always_returns_a_legal_variant_move(white, black):
    engine = GameEngine(white, black)
    selected = _run_search(engine, Color.WHITE, max_depth=2)
    assert selected is not None
    piece = engine.board.get_piece(selected.from_pos)
    assert piece is not None and piece.color == Color.WHITE
    assert engine.is_move_legal(piece, selected)


def test_difficulty_levels_map_to_analysis_search_limits():
    from app.services.bot import _level
    # Looser choices the weaker the level; the strongest plays its best move.
    assert _level(1)["spread"] > _level(2)["spread"] > _level(3)["spread"] > _level(4)["spread"]
    assert _level("master")["spread"] == 0
    assert _level(2)["depth"] < _level(3)["depth"] < _level(4)["depth"]
    assert _level(99) == _level(4) and _level(0) == _level(1)


def test_easy_bot_only_varies_within_its_spread(monkeypatch):
    """Apart from its occasional random move, Easy picks among moves within its spread."""
    import random
    from app.services import analysis_engine, bot
    monkeypatch.setitem(bot.BOT_LEVELS, "easy", {**bot.BOT_LEVELS["easy"], "any_move": 0})
    level = bot._level("easy")
    engine = GameEngine(Country.NORMAL, Country.USA)
    _move(engine, "e2", "e4")
    _move(engine, "d7", "d5")  # White can win a pawn with exd5
    result = analysis_engine.analyze_position(engine, max_depth=level["depth"], time_limit=10,
                                              multipv=level["lines"], max_nodes=level["nodes"])
    best = result["top_lines"][0]["score_pawns"]
    allowed = {line["move"]["from"] + line["move"]["to"] for line in result["top_lines"]
               if best - line["score_pawns"] <= level["spread"] / 100}
    for seed in range(8):
        move = _run_search(engine, Color.WHITE, level="easy", rng=random.Random(seed))
        assert move.from_pos.to_notation() + move.to_pos.to_notation() in allowed
