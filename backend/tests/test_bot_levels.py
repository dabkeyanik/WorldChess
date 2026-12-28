"""The eight named bot levels, their storage, and Beginner's deliberate mistakes."""

import asyncio
import random

import pytest

from app.models.engine import GameEngine
from app.models.session import GameSession, _meta_dict, _session_from_row
from app.models.types import Color, Country, Piece, PieceType, Position
from app.services import bot
from app.services.bot import BOT_LEVELS, _level, level_name, session_level

ORDER = ["beginner", "easy", "casual", "medium", "tough", "hard", "master", "grandmaster"]


def test_levels_are_ordered_weakest_to_strongest():
    assert list(BOT_LEVELS) == ORDER
    levels = [_level(name) for name in ORDER]
    for weaker, stronger in zip(levels, levels[1:]):
        assert weaker["depth"] <= stronger["depth"]
        assert weaker["seconds"] <= stronger["seconds"]
        assert weaker["spread"] >= stronger["spread"]
    # Every level is limited by work, not time, so it plays the same on any
    # machine; the time is only a safety cap. Master's budget is sized for
    # about 6 s on the free Render instance.
    assert all(level["nodes"] for level in levels)
    upper = [_level(name)["nodes"] for name in ORDER[3:]]
    assert upper == sorted(upper) and len(set(upper)) == len(upper)
    assert _level("master")["seconds"] >= 6.0
    # Only the two learner levels ever overlook an instant win.
    assert _level("beginner")["miss_win"] > _level("easy")["miss_win"] > 0
    assert all(_level(name)["miss_win"] == 0 for name in ORDER[2:])


def test_old_numeric_depths_keep_their_bots():
    assert [level_name(n) for n in (1, 2, 3, 4)] == ["beginner", "easy", "medium", "hard"]
    assert level_name(0) == "beginner" and level_name(99) == "hard"
    assert level_name("nonsense") == level_name(None) == "medium"


def test_sessions_saved_before_named_levels_read_their_old_depth():
    session = GameSession("old")
    del session.bot_level  # rows written by older code have no such field
    for depth, name in ((2, "easy"), (3, "medium"), (4, "hard")):
        session.bot_depth = depth
        assert session_level(session) == name


def test_bot_level_survives_a_save_and_load():
    session = GameSession("named")
    session.bot_level, session.bot_depth = "tough", 4
    loaded = _session_from_row(_meta_dict(session), None)
    assert session_level(loaded) == "tough"


def _instant_win_position():
    """White to move; Rh1xh8 captures the black king on the spot."""
    engine = GameEngine(Country.NORMAL, Country.UK, initial_time_seconds=10**6)
    board = engine.board
    board.board = [[None] * 8 for _ in range(8)]
    board.en_passant_target = None
    for kind, color, square in ((PieceType.KING, Color.WHITE, "a1"), (PieceType.ROOK, Color.WHITE, "h1"),
                                (PieceType.PAWN, Color.WHITE, "b2"),
                                (PieceType.KING, Color.BLACK, "h8"), (PieceType.PAWN, Color.BLACK, "a7")):
        board.place_piece(Piece(kind, color, Position.from_notation(square), has_moved=True))
    return engine


@pytest.mark.parametrize("level,low,high", [("beginner", 0.67, 0.83), ("easy", 0.22, 0.38)])
def test_learner_levels_overlook_instant_wins_at_their_rate(level, low, high):
    engine = _instant_win_position()
    rng = random.Random(1)
    missed = 0
    trials = 300
    for _ in range(trials):
        frm, to, _ = asyncio.run(bot.pick_move(engine, Color.WHITE, level=level, rng=rng))
        if (frm, to) != ("h1", "h8"):
            missed += 1
    # Beginner misses 75% of instant wins, Easy 30%.
    assert low < missed / trials < high


@pytest.mark.parametrize("level", ORDER[2:])
def test_other_levels_never_miss_an_instant_win(level):
    engine = _instant_win_position()
    rng = random.Random(2)
    for _ in range(40):
        frm, to, _ = asyncio.run(bot.pick_move(engine, Color.WHITE, level=level, rng=rng))
        assert (frm, to) == ("h1", "h8")


def test_beginners_random_moves_never_hand_over_an_instant_win():
    engine = GameEngine(Country.NORMAL, Country.GERMANY, initial_time_seconds=10**6)
    for seed in range(25):
        move = bot._safe_random_move(engine, Color.WHITE, random.Random(seed))
        sim = bot._copy_engine_for_search(engine)
        bot._apply_move_sim(sim, move)
        assert bot._find_winning_move(sim, Color.BLACK) is None


def test_every_level_plays_a_legal_move(monkeypatch):
    for name in ("hard", "master", "grandmaster"):  # their real thinking time adds nothing here
        monkeypatch.setitem(BOT_LEVELS, name, {**BOT_LEVELS[name], "seconds": 0.3})
    engine = GameEngine(Country.FRANCE, Country.JAPAN, initial_time_seconds=10**6)
    for name in ORDER:
        frm, to, _ = asyncio.run(bot.pick_move(engine, Color.WHITE, level=name, rng=random.Random(3)))
        piece = engine.board.get_piece(Position.from_notation(frm))
        assert piece is not None and piece.color == Color.WHITE
        assert any(m.to_pos == Position.from_notation(to) for m in engine.get_effective_legal_moves(piece))


def test_casual_searches_one_half_move_less_on_about_half_its_moves(monkeypatch):
    depths = []

    def fake_analysis(engine, max_depth, **kwargs):
        depths.append(max_depth)
        return {"best_move": None, "top_lines": []}

    monkeypatch.setattr(bot.analysis_engine, "analyze_position", fake_analysis)
    engine = GameEngine(Country.NORMAL, Country.UK)
    rng = random.Random(4)
    for _ in range(200):
        bot._run_search(engine, Color.WHITE, level="casual", rng=rng)
    assert set(depths) == {2, 3}
    assert 0.4 < depths.count(2) / len(depths) < 0.6
