"""Per-country evaluation: the judge profile for Review and Studio, the play profile for bots."""
import random
from app.models.engine import GameEngine
from app.models.types import Color, Country, PieceType, Position
from app.services import analysis_engine as ae


def test_judge_sees_the_uk_start_as_better_than_play_does():
    engine = GameEngine(Country.UK, Country.NORMAL)
    play = ae.analyze_position(engine, 1, 5, multipv=1)
    judge = ae.analyze_position(engine, 1, 5, multipv=1, judge=True)
    assert judge["score"] > play["score"] + 500


def test_fitted_values_follow_the_rules():
    assert ae.piece_value(Country.INDIA, PieceType.KNIGHT, judge=True) > ae.MATERIAL[PieceType.KNIGHT]
    assert ae.piece_value(Country.MEXICO, PieceType.PAWN, judge=True) < ae.MATERIAL[PieceType.PAWN]
    assert ae.piece_value(Country.INDIA, PieceType.KNIGHT) == ae.MATERIAL[PieceType.KNIGHT]


def test_judging_and_playing_use_separate_evaluations(monkeypatch):
    monkeypatch.setattr(ae, "JUDGE", ae.EvalProfile("judge", bonus={Country.UK: 500}))
    ae._CACHE.clear()
    engine = GameEngine(Country.UK, Country.NORMAL)
    play = ae.analyze_position(engine, 1, 5, multipv=1)
    judge = ae.analyze_position(engine, 1, 5, multipv=1, judge=True)
    assert judge["score"] - play["score"] == 500
    assert ae.JUDGE.tt is not ae.PLAY.tt
    ae._CACHE.clear()


def test_bots_search_with_the_play_profile(monkeypatch):
    from app.services import bot, opening_book
    monkeypatch.setattr(opening_book, "_book", lambda: {})   # search, not the book
    seen = []
    real = ae.analyze_position
    monkeypatch.setattr(ae, "analyze_position", lambda *a, **k: seen.append(k.get("judge", False)) or real(*a, **k))
    bot.choose_move(GameEngine(Country.NORMAL, Country.USA), Color.WHITE, "medium", random.Random(0))
    assert seen and not any(seen)


def test_review_judges(monkeypatch):
    from app.models.types import Move
    seen = []
    real = ae.analyze_position
    monkeypatch.setattr(ae, "analyze_position", lambda *a, **k: seen.append(k.get("judge", False)) or real(*a, **k))
    engine = GameEngine(Country.NORMAL, Country.USA)
    engine.make_move(Move(Position.from_notation("e2"), Position.from_notation("e4")))
    ae.review_game(engine)
    assert seen and all(seen)
