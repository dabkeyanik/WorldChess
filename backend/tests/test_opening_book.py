"""Opening book: lookup by moves played, bots playing from it, Review's Book label."""
import random

from app.models.engine import GameEngine
from app.models.types import Color, Country, Move, Position
from app.services import analysis_engine as ae
from app.services import bot, opening_book

FAKE = {"NORMAL|USA": {"": [["e2e4", 0.1], ["d2d4", 0.05]], "e2e4": [["e7e5", 0.0]]}}


def _move(uci):
    return Move(Position.from_notation(uci[:2]), Position.from_notation(uci[2:4]))


def _use_fake(monkeypatch):
    monkeypatch.setattr(opening_book, "_book", lambda: FAKE)


def test_lookup_follows_the_moves_played(monkeypatch):
    _use_fake(monkeypatch)
    engine = GameEngine(Country.NORMAL, Country.USA)
    assert [e["move"] for e in opening_book.book_moves(engine)] == ["e2e4", "d2d4"]
    engine.make_move(_move("e2e4"))
    assert opening_book.is_book_move(engine, _move("e7e5"))
    assert not opening_book.is_book_move(engine, _move("d7d5"))
    assert opening_book.book_moves(GameEngine(Country.USA, Country.NORMAL)) == []


def test_stronger_bots_play_book_moves_and_weaker_ones_do_not(monkeypatch):
    _use_fake(monkeypatch)
    engine = GameEngine(Country.NORMAL, Country.USA)
    seen = {bot.choose_move(engine, Color.WHITE, "medium", random.Random(seed))[:2] for seed in range(12)}
    assert seen == {("e2", "e4"), ("d2", "d4")}
    searched = []
    monkeypatch.setattr(bot, "_run_search", lambda *a, **k: searched.append(k.get("level")) or None)
    bot.choose_move(engine, Color.WHITE, "beginner", random.Random(1))
    assert searched == ["beginner"]


def test_an_illegal_book_entry_is_ignored(monkeypatch):
    monkeypatch.setattr(opening_book, "_book", lambda: {"NORMAL|USA": {"": [["e2e5", 0.1]]}})
    assert opening_book.choose_book_move(GameEngine(Country.NORMAL, Country.USA)) is None


def test_review_labels_book_moves(monkeypatch):
    _use_fake(monkeypatch)
    ae._CACHE.clear()
    engine = GameEngine(Country.NORMAL, Country.USA)
    engine.make_move(_move("e2e4"))
    engine.make_move(_move("d7d5"))
    labels = [a["move_quality"]["classification"] for a in ae.review_game(engine)["analyses"][1:]]
    assert labels[0] == "book"
    assert labels[1] != "book"


def test_the_shipped_book_covers_every_pairing_with_legal_moves():
    opening_book._book.cache_clear()
    book = opening_book._book()
    countries = [c.value for c in Country]
    assert len(book) == len(countries) * (len(countries) - 1)
    rng = random.Random(3)
    for pairing, positions in book.items():
        white, black = pairing.split("|")
        keys = [""] + rng.sample(sorted(positions), min(3, len(positions)))
        for key in keys:
            engine = GameEngine(Country(white), Country(black))
            for uci in key.split():
                assert engine.make_move(_move(uci)), (pairing, key)
            assert opening_book.choose_book_move(engine, rng) is not None, (pairing, key)


def test_a_game_from_an_older_setup_is_not_in_book(monkeypatch):
    monkeypatch.setattr(opening_book, "_book", lambda: {"JEFF|USA": {"": [["e2e4", 0.1]]}})
    engine = GameEngine(Country.JEFF, Country.USA)
    assert opening_book.book_moves(engine)
    engine._initial_snapshot = [p for p in engine._initial_snapshot if p["position"] != "a1"]
    assert opening_book.book_moves(engine) == []
