"""Correctness and contract tests for the Studio-only reversible search."""

import pytest

from app.analysis_engine import SearchPosition, analyze_position
from app.models.engine import GameEngine
from app.models.types import Color, Country, PieceType, Position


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


# --- Evaluation and make/unmake checks --------------------------------------

import itertools
import random

from app.analysis_engine import _evaluate, _search_key
from app.models.types import PieceType


@pytest.mark.parametrize("white,black", list(itertools.permutations(Country, 2)))
def test_starting_positions_score_within_a_few_pawns(white, black):
    # A king-type piece used to count 200 pawns, so Ndongo (two queens, no
    # king) started at -197 and gained +180 when a captured queen turned the
    # other into a king. Starting armies differ (UK has no queen, Ndongo has
    # two), but by far less than that.
    assert abs(_evaluate(SearchPosition(GameEngine(white, black)))) < 2500


def test_ndongo_losing_a_queen_is_bad_for_ndongo():
    position = SearchPosition(GameEngine(Country.NDONGO, Country.NORMAL))
    before = _evaluate(position)
    board = position.engine.board
    queens = [p for p in board.get_all_pieces(Color.WHITE) if p.type == PieceType.QUEEN]
    board.remove_piece(queens[0].position)
    queens[1].type = PieceType.KING  # what the rules do when the first queen falls
    assert _evaluate(position) < before - 1500


@pytest.mark.parametrize("white,black", [
    (Country.AUSTRALIA, Country.COLOMBIA), (Country.FRANCE, Country.RUSSIA),
    (Country.NDONGO, Country.GERMANY), (Country.JEFF, Country.JAPAN),
    (Country.SAUDI_ARABIA, Country.AUSTRALIA), (Country.COLOMBIA, Country.MEXICO),
    (Country.USA, Country.INDIA), (Country.UK, Country.VATICAN_CITY),
])
def test_long_random_lines_unmake_exactly(white, black):
    rng = random.Random(f"{white.value}-{black.value}")
    source = GameEngine(white, black)
    for rules, color in ((source.white_rules, Color.WHITE), (source.black_rules, Color.BLACK)):
        if hasattr(rules, "set_cartel_boss"):
            rules.set_cartel_boss(next(p for p in source.board.get_all_pieces(color)
                                       if p.type not in (PieceType.KING, PieceType.QUEEN)))
    position = SearchPosition(source)
    snapshots = []
    for _ in range(60):
        moves = position.moves()
        if position.engine.game_over or not moves:
            break
        snapshots.append((position.engine.to_persistence_dict(), position.hash))
        position.make(rng.choice(moves))
        assert position.hash == _search_key(position.engine)
    while snapshots:
        position.unmake()
        state, key = snapshots.pop()
        assert position.engine.to_persistence_dict() == state
        assert position.hash == key == _search_key(position.engine)


# White's h-pawn marches to h7, one capture (the g8 knight) from promoting.
_PROMOTION_LINE = ["h2h4", "g7g5", "h4g5", "h7h6", "g5h6", "a7a6", "h6h7", "a6a5"]


def _played_promotion_game(promotion, square="g8"):
    from app.models.types import Move, PieceType, Position
    engine = GameEngine(Country.NORMAL, Country.UK)
    for uci in _PROMOTION_LINE:
        assert engine.make_move(Move(Position.from_notation(uci[:2]), Position.from_notation(uci[2:])))
    # The client sends the player's choice, as the promotion dialog does.
    assert engine.make_move(Move(Position.from_notation("h7"), Position.from_notation(square), promotion))
    return engine


@pytest.mark.parametrize("promotion,square", [
    ("queen", "g8"), ("knight", "g8"), ("rook", "g8"), (None, "g8"),
])
def test_games_with_a_promotion_replay_for_analysis(promotion, square):
    from app.models.types import PieceType, Position
    from app.services.analysis_engine import position_at_ply
    chosen = PieceType(promotion) if promotion else None
    engine = _played_promotion_game(chosen, square)

    replayed = position_at_ply(engine, len(engine.move_history))

    piece = replayed.board.get_piece(Position.from_notation(square))
    assert piece.color == Color.WHITE
    assert piece.type == (chosen or PieceType.QUEEN)
    layout = lambda e: sorted((p.position.to_notation(), p.type.value, p.color.value)
                              for c in Color for p in e.board.get_all_pieces(c))
    assert layout(replayed) == layout(engine)


def test_game_review_covers_moves_after_a_promotion():
    from app.models.types import PieceType
    from app.services.analysis_engine import review_game
    engine = _played_promotion_game(PieceType.QUEEN)

    review = review_game(engine)

    # One analysis for the start position plus one per move, promotion included.
    assert len(review["analyses"]) == len(engine.move_history) + 1



def _custom_position(pieces):
    from app.models.types import Piece
    engine = GameEngine(Country.NORMAL, Country.UK, initial_time_seconds=10**6)
    engine.board.board = [[None] * 8 for _ in range(8)]
    engine.board.en_passant_target = None
    for kind, color, square in pieces:
        engine.board.place_piece(Piece(kind, color, Position.from_notation(square), has_moved=True))
    engine.current_player = Color.WHITE
    return engine


# White to play Qg8+: Rxg8 is forced and Nf7 is a smothered mate.
_SMOTHERED = [(PieceType.KING, Color.WHITE, "g1"), (PieceType.PAWN, Color.WHITE, "f2"),
              (PieceType.PAWN, Color.WHITE, "g2"), (PieceType.PAWN, Color.WHITE, "h2"),
              (PieceType.QUEEN, Color.WHITE, "d5"), (PieceType.KNIGHT, Color.WHITE, "h6"),
              (PieceType.KING, Color.BLACK, "h8"), (PieceType.ROOK, Color.BLACK, "d8"),
              (PieceType.PAWN, Color.BLACK, "g7"), (PieceType.PAWN, Color.BLACK, "h7"),
              (PieceType.QUEEN, Color.BLACK, "a5"), (PieceType.ROOK, Color.BLACK, "a8"),
              (PieceType.PAWN, Color.BLACK, "a7"), (PieceType.PAWN, Color.BLACK, "b7")]


def _grade(pieces, frm, to):
    from app.services import analysis_engine
    engine = _custom_position(pieces)
    move = next(m for p in engine.board.get_all_pieces(Color.WHITE)
                for m in engine.get_effective_legal_moves(p)
                if m.from_pos.to_notation() == frm and m.to_pos.to_notation() == to)
    _, after = analysis_engine.grade_move(engine, move)
    return after["move_quality"]


def test_a_winning_queen_sacrifice_is_brilliant(monkeypatch):
    # Only the deeper second pass awards Brilliant (BRILLIANT_DEPTH); here the first pass's
    # deep check stands in for it, so the sacrifice logic is tested at Python's speed.
    # engine-rs/tools/known_grades.py checks the real settings in CI with the Rust core.
    from app.services import analysis_engine
    monkeypatch.setattr(analysis_engine, "BRILLIANT_DEPTH", analysis_engine.DEEP_DEPTH)
    quality = _grade(_SMOTHERED, "d5", "g8")
    assert quality["material_given_up"] >= 700
    assert quality["classification"] == "brilliant"


def test_the_first_pass_does_not_say_brilliant():
    # Its depth-6 check passed sacrifices a deeper search refutes: the move keeps its plain grade.
    quality = _grade(_SMOTHERED, "d5", "g8")
    assert quality["classification"] in ("best", "excellent")


def test_giving_the_queen_away_is_still_a_blunder():
    # Qxd8+ Rxd8 just loses the queen for a rook.
    quality = _grade(_SMOTHERED, "d5", "d8")
    assert quality["classification"] == "blunder"


def test_a_safe_move_gives_nothing_up():
    from app.services import analysis_engine
    # Nf7+ lands where no black piece can take it.
    engine = _custom_position(_SMOTHERED)
    move = next(m for p in engine.board.get_all_pieces(Color.WHITE)
                for m in engine.get_effective_legal_moves(p)
                if m.from_pos.to_notation() == "h6" and m.to_pos.to_notation() == "f7")
    assert analysis_engine.material_given_up(engine, move) == 0


def test_material_every_move_loses_is_no_sacrifice():
    """A trapped piece is lost whatever White plays, so no move sacrifices it (no Brilliant)."""
    from app.services.analysis_engine import least_given_up, material_given_up
    engine = _custom_position([(PieceType.KING, Color.WHITE, "a1"), (PieceType.BISHOP, Color.WHITE, "h1"),
                               (PieceType.PAWN, Color.WHITE, "g2"), (PieceType.KING, Color.BLACK, "e8"),
                               (PieceType.ROOK, Color.BLACK, "h8")])
    king_move = next(m for m in engine.get_effective_legal_moves(engine.board.get_piece(Position.from_notation("a1"))))
    lost_anyway = least_given_up(engine)
    assert lost_anyway >= 200
    assert material_given_up(engine, king_move) - lost_anyway == 0
    assert least_given_up(GameEngine(Country.NORMAL, Country.UK)) == 0
