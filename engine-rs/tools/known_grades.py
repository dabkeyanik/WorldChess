"""Game Review's grades on hand-built positions whose right answer is known.

  python3 tools/known_grades.py          exits 1 if any grade is wrong

Graded as the browser's deeper second pass grades them (the only pass that awards
Brilliant), with the Rust core doing the searches; and one checked at the first pass's
settings, which must not say Brilliant. Each position tests one rule:
a real sacrifice is Brilliant, the same sacrifice that fails is a Blunder or Mistake,
a piece left to be taken is too, and pieces that country rules protect (a USA tank,
an Indian knight: two attackers needed) are not counted as hanging.
"""
import os, sys, types as _t
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "..", "backend")
os.environ.setdefault("ENGINE_CORE", "all")
os.environ.setdefault("ENGINE_CORE_BIN", os.path.join(HERE, "..", "target", "release", "worldchess-core"))
sys.path.insert(0, BACKEND)
pkg = _t.ModuleType("app"); pkg.__path__ = [BACKEND + "/app"]; sys.modules["app"] = pkg   # skip the web app
stub = _t.ModuleType("app.state"); stub.session_manager = stub.user_db = stub.coordination = None
sys.modules["app.state"] = stub
import logging; logging.disable(logging.CRITICAL)
from app.models.engine import GameEngine
from app.models.types import Color, Country, Piece, PieceType as T, Position
from app.services import analysis_engine as ae

SETTINGS = ("REVIEW_DEPTH", "REVIEW_NODES", "AFTER_DEPTH", "AFTER_NODES", "DEEP_DEPTH", "DEEP_NODES", "SACRIFICE_MIN")
FIRST_PASS = tuple(getattr(ae, name) for name in SETTINGS)


def use(settings):
    for name, value in zip(SETTINGS, settings):
        setattr(ae, name, value)
W, B, P = Color.WHITE, Color.BLACK, T.PAWN


def position(white, black, pieces):
    e = GameEngine(white, black, initial_time_seconds=10**6)
    e.untimed = True
    e.board.board = [[None] * 8 for _ in range(8)]
    e.board.en_passant_target = None
    for kind, color, square in pieces:
        e.board.place_piece(Piece(kind, color, Position.from_notation(square), has_moved=True))
    e.current_player = W
    return e


def grade(e, frm, to):
    move = next(m for p in e.board.get_all_pieces(e.current_player) for m in e.get_effective_legal_moves(p)
                if m.from_pos.to_notation() == frm and m.to_pos.to_notation() == to)
    return ae.grade_move(e, move)[1]["move_quality"]["classification"]


BACK_RANK = [(T.KING, W, "g1"), (P, W, "f2"), (P, W, "g2"), (P, W, "h2"), (T.QUEEN, W, "d4"), (T.ROOK, W, "d1"),
             (T.KING, B, "g8"), (P, B, "f7"), (P, B, "g7"), (T.ROOK, B, "c8"), (T.QUEEN, B, "a2"), (P, B, "a7")]
SMOTHER = [(T.KING, W, "g1"), (P, W, "f2"), (P, W, "g2"), (P, W, "h2"), (T.QUEEN, W, "d5"), (T.KNIGHT, W, "h6"),
           (T.KING, B, "h8"), (T.ROOK, B, "d8"), (P, B, "g7"), (P, B, "h7"), (T.QUEEN, B, "a5"), (T.ROOK, B, "a8"),
           (P, B, "a7"), (P, B, "b7")]
BAD = {"blunder", "mistake"}
SOUND = {"best", "excellent", "good"}
CASES = [
    # (what it shows, grades allowed, White, Black, pieces, White's move)
    ("Smothered mate: Qg8+ gives up the queen to mate", {"brilliant"}, Country.NORMAL, Country.GERMANY, SMOTHER, ("d5", "g8")),
    ("Same position: Qxd8+ just loses the queen", BAD, Country.NORMAL, Country.GERMANY, SMOTHER, ("d5", "d8")),
    ("Back rank: Qd8+ Rxd8 Rxd8# gives up the queen", {"brilliant"}, Country.NORMAL, Country.GERMANY,
     BACK_RANK + [(P, B, "h7")], ("d4", "d8")),
    ("Back rank with an escape square (h6): the same Qd8+ fails", BAD, Country.NORMAL, Country.GERMANY,
     BACK_RANK + [(P, B, "h6")], ("d4", "d8")),
    ("Queen walks into a pawn: Qd6, c7 takes", BAD, Country.NORMAL, Country.GERMANY,
     [(T.KING, W, "g1"), (P, W, "g2"), (P, W, "h2"), (T.QUEEN, W, "d4"), (T.ROOK, W, "a1"), (T.KING, B, "g8"),
      (P, B, "g7"), (P, B, "h7"), (P, B, "c7"), (T.ROOK, B, "a8")], ("d4", "d6")),
    ("Rook left to a bishop: Ra7", BAD, Country.NORMAL, Country.GERMANY,
     [(T.KING, W, "g1"), (P, W, "g2"), (P, W, "h2"), (T.ROOK, W, "a1"), (T.KING, B, "g8"), (P, B, "g7"),
      (P, B, "h7"), (T.BISHOP, B, "b8")], ("a1", "a7")),
    ("USA tank beside one attacker is not hanging (two are needed)", SOUND, Country.USA, Country.GERMANY,
     [(T.KING, W, "g1"), (P, W, "g2"), (P, W, "h2"), (T.ROOK, W, "a1"), (T.KING, B, "g8"), (P, B, "g7"),
      (P, B, "h7"), (T.BISHOP, B, "c8")], ("a1", "a6")),
    ("German knight takes and explodes, taking queen and rook", SOUND | {"brilliant"}, Country.GERMANY, Country.NORMAL,
     [(T.KING, W, "a1"), (P, W, "a2"), (P, W, "b2"), (T.KNIGHT, W, "c3"), (T.KING, B, "h8"), (P, B, "g7"),
      (P, B, "h7"), (P, B, "d5"), (T.QUEEN, B, "e6"), (T.ROOK, B, "c6")], ("c3", "d5")),
    ("Indian knight beside one attacker is not hanging (two are needed)", SOUND, Country.INDIA, Country.NORMAL,
     [(T.KING, W, "a1"), (P, W, "a2"), (P, W, "b2"), (T.KNIGHT, W, "c3"), (T.KING, B, "h8"), (P, B, "g7"),
      (P, B, "h7"), (T.BISHOP, B, "f8")], ("c3", "b5")),
]


def main():
    use(ae.REFINED_REVIEW)
    wrong = 0
    for name, allowed, white, black, pieces, (frm, to) in CASES:
        got = grade(position(white, black, pieces), frm, to)
        ok = got in allowed
        wrong += not ok
        print(f"{'ok   ' if ok else 'WRONG'} {name}: {got} (expected {' or '.join(sorted(allowed))})")
    # The quick first pass never says Brilliant: it keeps the plain grade until the deeper
    # pass has confirmed the sacrifice.
    use(FIRST_PASS)
    got = grade(position(Country.NORMAL, Country.GERMANY, SMOTHER), "d5", "g8")
    ok = got in {"best", "excellent"}
    wrong += not ok
    print(f"{'ok   ' if ok else 'WRONG'} First pass, smothered mate: {got} (expected best or excellent)")
    print(f"{len(CASES) + 1 - wrong}/{len(CASES) + 1} graded as expected")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
