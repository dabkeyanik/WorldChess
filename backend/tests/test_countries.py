"""
Country rule tests — one test per special mechanic.
Run: cd backend && venv/Scripts/python -m pytest tests/ -v
"""

from app.models.types import Country, Color, Position, Move, PieceType, Piece
from app.models.engine import GameEngine


# ── helpers ──────────────────────────────────────────────────────────────────

def pos(notation):
    return Position.from_notation(notation)

def make(frm, to, **kwargs):
    return Move(pos(frm), pos(to), **kwargs)

def engine(white: Country, black: Country) -> GameEngine:
    return GameEngine(white, black)

def apply(eng, frm, to, **kwargs):
    """Make a move and assert it succeeds."""
    m = make(frm, to, **kwargs)
    ok = eng.make_move(m)
    assert ok, f"Move {frm}->{to} was rejected"
    return eng

def place(board, piece_type, color, notation):
    """Place a piece directly on the board (for test setup)."""
    p = Piece(piece_type, color, pos(notation))
    board.place_piece(p)
    return p

def clear(board, notation):
    board.board[pos(notation).rank][pos(notation).file] = None


# ── USA ──────────────────────────────────────────────────────────────────────

class TestUSA:
    def test_no_rooks_at_start(self):
        eng = engine(Country.USA, Country.UK)
        assert eng.board.get_piece(pos("a1")) is None
        assert eng.board.get_piece(pos("h1")) is None

    def test_tanks_replace_knights(self):
        """USA starts with tanks (rook-type) at b1 and g1 instead of knights."""
        eng = engine(Country.USA, Country.UK)
        b1 = eng.board.get_piece(pos("b1"))
        g1 = eng.board.get_piece(pos("g1"))
        assert b1 is not None and b1.type == PieceType.ROOK, "b1 should be a tank"
        assert g1 is not None and g1.type == PieceType.ROOK, "g1 should be a tank"

    def test_tank_moves_like_rook_up_to_5_squares(self):
        """Tank slides up to 5 squares but not 6."""
        eng = engine(Country.USA, Country.UK)
        clear(eng.board, "b2")  # clear pawn blocking b1 tank
        tank = eng.board.get_piece(pos("b1"))
        moves = eng.white_rules.get_legal_moves(tank, eng.board)
        dests = {m.to_pos.to_notation() for m in moves}
        assert "b5" in dests, "Tank should reach b5 (4 squares)"
        assert "b6" in dests, "Tank should reach b6 (5 squares)"
        assert "b7" not in dests, "Tank must not reach b7 (6 squares)"

    def test_tank_needs_two_attackers(self):
        """A single attacker cannot capture a USA tank."""
        eng = engine(Country.USA, Country.UK)
        clear(eng.board, "b2")
        apply(eng, "b1", "b4")   # move tank to b4
        apply(eng, "a7", "a6")   # black filler

        # Place a single black rook at b8 — one attacker, not enough
        clear(eng.board, "b8")
        place(eng.board, PieceType.ROOK, Color.BLACK, "b8")
        apply(eng, "a2", "a3")   # white filler so it's black's turn
        result = eng.make_move(make("b8", "b4"))
        assert not result, "Single attacker should not capture the tank"

    def test_pawn_attack_in_place(self):
        """USA pawn captures diagonally without moving."""
        eng = engine(Country.USA, Country.UK)
        # Place a black pawn at f3, diagonal-forward from white e2 pawn
        clear(eng.board, "f3")
        place(eng.board, PieceType.PAWN, Color.BLACK, "f3")

        apply(eng, "e2", "f3")   # USA pawn attacks f3 in place

        assert eng.board.get_piece(pos("f3")) is None, "Enemy pawn should be captured"
        assert eng.board.get_piece(pos("e2")) is not None, "USA pawn must stay in place"
        assert eng.board.get_piece(pos("e2")).color == Color.WHITE


# ── UK ───────────────────────────────────────────────────────────────────────

class TestUK:
    def test_no_queen_at_start(self):
        eng = engine(Country.UK, Country.USA)
        assert eng.board.get_piece(pos("d1")) is None

    def test_king_slides_like_queen(self):
        """UK king can slide multiple squares in a straight line."""
        eng = engine(Country.UK, Country.USA)
        # Clear e2/e3/e4 so the king can slide up the e-file
        clear(eng.board, "e2")
        clear(eng.board, "e3")
        clear(eng.board, "e4")

        apply(eng, "e1", "e4")   # 3-square slide — impossible for a normal king

        king = eng.board.get_piece(pos("e4"))
        assert king is not None and king.type == PieceType.KING

    def test_king_cannot_castle(self):
        """A two-square king move is only a slide: the rook stays on h1."""
        eng = engine(Country.UK, Country.NORMAL)
        for square in ("f1", "g1"):
            eng.board.remove_piece(pos(square))
        king = eng.board.get_piece(pos("e1"))
        moves = eng.get_effective_legal_moves(king)
        assert not any(m.is_castle for m in moves)
        assert eng.make_move(Move(pos("e1"), pos("g1")))
        assert eng.board.get_piece(pos("h1")).type == PieceType.ROOK

    def test_pawn_captures_forward(self):
        """UK pawn can capture a piece directly in front of it."""
        eng = engine(Country.UK, Country.USA)
        apply(eng, "e2", "e4")
        apply(eng, "e7", "e5")   # black pawn directly in front of white e4
        apply(eng, "e4", "e5")   # white UK pawn captures forward
        pawn = eng.board.get_piece(pos("e5"))
        assert pawn is not None and pawn.color == Color.WHITE


# ── FRANCE ───────────────────────────────────────────────────────────────────

class TestFrance:
    def test_black_queen_removed_on_frances_fifteenth_move(self):
        """The timed queen removal must use France's color, not assume White."""
        eng = engine(Country.UK, Country.FRANCE)
        eng.current_player = Color.BLACK
        eng.black_rules.move_count = 14
        apply(eng, "a7", "a6")
        assert eng.board.get_piece(pos("d8")) is None

    def test_en_passant_window_stays_open(self):
        """France can en passant turns after the double-pawn advance."""
        eng = engine(Country.FRANCE, Country.UK)
        apply(eng, "e2", "e4")
        apply(eng, "d7", "d5")   # black double-pawn — France records ep target d6
        apply(eng, "e4", "e5")   # white pawn forward; black d-pawn STAYS at d5
        apply(eng, "a7", "a6")   # black filler (pawn at d5 unmoved)
        apply(eng, "a2", "a3")   # white filler
        apply(eng, "a6", "a5")   # black filler

        # 2 turns later, France pawn at e5 should still be able to ep d5
        ep_pawn = eng.board.get_piece(pos("e5"))
        moves = eng.white_rules.get_legal_moves(ep_pawn, eng.board)
        ep_moves = [m for m in moves if m.is_en_passant]
        assert len(ep_moves) > 0, "France should retain the en passant option"

    def test_queen_removed_on_move_15(self):
        """France's queen vanishes exactly on France's 15th move."""
        eng = engine(Country.FRANCE, Country.UK)
        # White stays on ranks 3-4 (a-h files one/two steps), black stays on ranks 5-6
        # — no pawn paths overlap
        white_moves = [
            ("a2","a3"), ("b2","b3"), ("c2","c3"), ("d2","d3"),
            ("e2","e3"), ("f2","f3"), ("g2","g3"), ("h2","h3"),
            ("a3","a4"), ("b3","b4"), ("c3","c4"), ("d3","d4"),
            ("e3","e4"), ("f3","f4"),
        ]
        black_moves = [
            ("a7","a6"), ("b7","b6"), ("c7","c6"), ("d7","d6"),
            ("e7","e6"), ("f7","f6"), ("g7","g6"), ("h7","h6"),
            ("a6","a5"), ("b6","b5"), ("c6","c5"), ("d6","d5"),
            ("e6","e5"), ("f6","f5"),
        ]
        for wm, bm in zip(white_moves, black_moves):
            apply(eng, *wm)
            apply(eng, *bm)

        assert eng.board.get_piece(pos("d1")) is not None, "Queen should exist before move 15"
        apply(eng, "g3", "g4")   # France's 15th move
        assert eng.board.get_piece(pos("d1")) is None, "France queen must vanish on move 15"

    def test_promoted_queen_survives_after_move_15(self):
        """A pawn promoted to queen after move 15 must NOT be immediately removed."""
        eng = engine(Country.FRANCE, Country.UK)
        white_moves = [
            ("a2","a3"), ("b2","b3"), ("c2","c3"), ("d2","d3"),
            ("e2","e3"), ("f2","f3"), ("g2","g3"), ("h2","h3"),
            ("a3","a4"), ("b3","b4"), ("c3","c4"), ("d3","d4"),
            ("e3","e4"), ("f3","f4"),
        ]
        black_moves = [
            ("a7","a6"), ("b7","b6"), ("c7","c6"), ("d7","d6"),
            ("e7","e6"), ("f7","f6"), ("g7","g6"), ("h7","h6"),
            ("a6","a5"), ("b6","b5"), ("c6","c5"), ("d6","d5"),
            ("e6","e5"), ("f6","f5"),
        ]
        for wm, bm in zip(white_moves, black_moves):
            apply(eng, *wm)
            apply(eng, *bm)
        apply(eng, "g3", "g4")   # France's 15th move — queen removed

        # Place a France pawn one step from promotion and a clear path
        clear(eng.board, "a8")   # remove any black piece blocking a8
        place(eng.board, PieceType.PAWN, Color.WHITE, "a7")
        apply(eng, "h6", "h5")   # black filler

        # Promote the pawn — this is France's 16th move
        ok = eng.make_move(make("a7", "a8", promotion_to=PieceType.QUEEN))
        assert ok, "Promotion should be accepted"
        promoted = eng.board.get_piece(pos("a8"))
        assert promoted is not None, "Promoted queen must survive after move 15"
        assert promoted.type == PieceType.QUEEN

    def test_napoleon_king_has_knight_moves(self):
        """France's king (Napoléon) can move like a knight as well as a normal king."""
        eng = engine(Country.FRANCE, Country.UK)
        # Clear e2 so Napoleon can move forward, and expose knight-jump destinations
        clear(eng.board, "e2")
        clear(eng.board, "d2")
        king = eng.board.get_piece(pos("e1"))
        moves = eng.white_rules.get_legal_moves(king, eng.board)
        dests = {m.to_pos.to_notation() for m in moves}
        # Standard king moves
        assert "e2" in dests, "Napoleon should move forward like a normal king"
        # Knight jump from e1: (e=4,1=0) + (2,1) = (6,1) = g2, or (1,2) = f3
        assert "f3" in dests, "Napoleon should reach f3 via knight jump from e1"
        assert "d3" in dests, "Napoleon should reach d3 via knight jump from e1"

    def test_napoleon_king_can_capture_by_knight_jump(self):
        """Napoleon can capture a piece via a knight-jump move."""
        eng = engine(Country.FRANCE, Country.UK)
        clear(eng.board, "e2")
        # Place a black pawn at f3 (knight-jump destination from e1)
        place(eng.board, PieceType.PAWN, Color.BLACK, "f3")
        ok = eng.make_move(make("e1", "f3"))
        assert ok, "Napoleon should be able to capture f3 via knight jump"
        captured_sq = eng.board.get_piece(pos("f3"))
        assert captured_sq is not None and captured_sq.type == PieceType.KING


# ── GERMANY ──────────────────────────────────────────────────────────────────

class TestGermany:
    def test_missing_bishop_at_start(self):
        eng = engine(Country.GERMANY, Country.UK)
        assert eng.board.get_piece(pos("f1")) is None

    def test_knight_explodes_on_capture(self):
        """German knight sacrifices itself and blasts a 3×3 area."""
        eng = engine(Country.GERMANY, Country.UK)
        # Route b1 knight to d5 then capture the unmoved c7 pawn
        apply(eng, "b1", "c3")   # knight to c3
        apply(eng, "a7", "a6")   # black filler — c7 pawn stays put
        apply(eng, "c3", "d5")   # knight to d5
        apply(eng, "h7", "h6")   # black filler
        apply(eng, "d5", "c7")   # knight captures unmoved c7 pawn — EXPLOSION

        # Knight should be sacrificed
        at_c7 = eng.board.get_piece(pos("c7"))
        assert at_c7 is None or at_c7.color != Color.WHITE, "Knight should be sacrificed"
        # b8 and d8 are in the 3×3 blast radius of c7
        assert eng.board.get_piece(pos("b8")) is None, "b8 knight in blast radius"
        assert eng.board.get_piece(pos("d8")) is None, "d8 queen in blast radius"

    def test_history_records_the_blast(self):
        """The move's history entry names the blast so the board can animate it."""
        eng = engine(Country.GERMANY, Country.UK)
        for frm, to in (("b1", "c3"), ("a7", "a6"), ("c3", "d5"), ("h7", "h6"), ("d5", "c7")):
            apply(eng, frm, to)
        entry = eng.move_log[-1]
        assert entry["from"] == "d5" and entry["to"] == "c7"
        assert entry["blast"]["center"] == "c7" and entry["blast"]["radius"] == 1
        assert {"c7", "b8"} <= set(entry["blast"]["squares"])
        assert "blast" not in eng.move_log[0]
        assert eng.get_game_state()["move_history"][-1]["blast"]["center"] == "c7"


# ── RUSSIA ───────────────────────────────────────────────────────────────────

class TestRussia:
    def test_pawn_can_retreat(self):
        """Russian pawn can move backwards."""
        eng = engine(Country.RUSSIA, Country.UK)
        apply(eng, "e2", "e4")
        apply(eng, "d7", "d5")
        apply(eng, "e4", "e2")   # retreat back to start rank
        pawn = eng.board.get_piece(pos("e2"))
        assert pawn is not None and pawn.color == Color.WHITE and pawn.type == PieceType.PAWN

    def test_captured_queen_is_reborn_on_its_starting_square(self):
        """A captured queen comes back as a rook on d1 when d1 is empty."""
        eng = engine(Country.RUSSIA, Country.NORMAL)
        apply(eng, "e2", "e4")
        apply(eng, "e7", "e5")
        apply(eng, "d1", "h5")
        apply(eng, "g8", "f6")
        apply(eng, "a2", "a3")
        apply(eng, "f6", "h5")   # Black takes the queen
        reborn = eng.board.get_piece(pos("d1"))
        assert reborn is not None and reborn.type == PieceType.ROOK and reborn.color == Color.WHITE

    def test_rebirth_goes_to_the_nearest_empty_square_to_d1(self):
        eng = engine(Country.RUSSIA, Country.NORMAL)
        rules, board = eng.white_rules, eng.board
        board.place_piece(Piece(PieceType.BISHOP, Color.WHITE, pos("d1")))
        clear(board, "c1")
        rules._spawn_nesting_piece(board)            # d1 taken: c1 is one step away, on the back rank
        assert board.get_piece(pos("c1")).type == PieceType.ROOK
        clear(board, "d2")
        rules._spawn_nesting_piece(board)            # back rank full near d1: d2 is next
        assert board.get_piece(pos("d2")).type == PieceType.BISHOP

    def test_black_queen_is_reborn_near_d8(self):
        eng = engine(Country.NORMAL, Country.RUSSIA)
        rules, board = eng.black_rules, eng.board
        clear(board, "d8")
        rules._spawn_nesting_piece(board)
        assert board.get_piece(pos("d8")).type == PieceType.ROOK
        assert board.get_piece(pos("d8")).color == Color.BLACK


# ── INDIA ────────────────────────────────────────────────────────────────────

class TestIndia:
    def test_bishops_replaced_with_pawns(self):
        eng = engine(Country.INDIA, Country.UK)
        assert eng.board.get_piece(pos("c1")).type == PieceType.PAWN
        assert eng.board.get_piece(pos("f1")).type == PieceType.PAWN

    def test_knight_needs_two_attackers(self):
        """India knight cannot be captured by a single attacker."""
        eng = engine(Country.GERMANY, Country.INDIA)
        apply(eng, "d2", "d4")
        apply(eng, "g8", "f6")   # India black knight to f6
        apply(eng, "c2", "c4")
        apply(eng, "b8", "c6")   # India black knight to c6
        # Germany queen slides to a4, eyeing c6 diagonally (a4-c6 is not diagonal...
        # a4=file0,rank3; c6=file2,rank5; diff=(2,2) — yes, diagonal)
        apply(eng, "d1", "a4")
        apply(eng, "a7", "a6")
        # Single attacker (queen) tries to capture c6 knight — should be rejected
        result = eng.make_move(make("a4", "c6"))
        assert not result, "Single attacker cannot capture India's knight"

    def test_knight_can_move_twice_in_a_row(self):
        """India knights have no move restriction — same knight can move consecutively."""
        eng = engine(Country.INDIA, Country.UK)
        apply(eng, "b1", "c3")
        apply(eng, "e7", "e5")
        result = eng.make_move(make("c3", "d5"))
        assert result, "India knight should be free to move again immediately"


# ── VATICAN CITY ─────────────────────────────────────────────────────────────

class TestVatican:
    def test_knights_replaced_with_bishops(self):
        eng = engine(Country.VATICAN_CITY, Country.UK)
        assert eng.board.get_piece(pos("b1")).type == PieceType.BISHOP
        assert eng.board.get_piece(pos("g1")).type == PieceType.BISHOP

    def test_pawns_in_front_of_new_bishops_removed(self):
        eng = engine(Country.VATICAN_CITY, Country.UK)
        assert eng.board.get_piece(pos("b2")) is None
        assert eng.board.get_piece(pos("g2")) is None

    def test_pope_legal_moves_include_two_squares(self):
        """Pope at an open position has 2-square destinations in its legal moves."""
        eng = engine(Country.VATICAN_CITY, Country.UK)
        # Place pope in the open at e4
        clear(eng.board, "e4")
        pope = Piece(PieceType.KING, Color.WHITE, pos("e4"))
        pope.has_moved = True
        eng.board.place_piece(pope)
        # Remove the original king so there's only one
        clear(eng.board, "e1")

        moves = eng.white_rules.get_legal_moves(pope, eng.board)
        destinations = {m.to_pos.to_notation() for m in moves}

        assert "e6" in destinations, "Pope should reach e6 (2 squares north)"
        assert "g4" in destinations, "Pope should reach g4 (2 squares east)"
        assert "g6" in destinations, "Pope should reach g6 (2 squares NE diagonal)"

    def test_pope_two_square_move_applies(self):
        """Pope actually moves 2 squares on the board."""
        eng = engine(Country.VATICAN_CITY, Country.UK)
        clear(eng.board, "e4")
        pope = Piece(PieceType.KING, Color.WHITE, pos("e4"))
        pope.has_moved = True
        eng.board.place_piece(pope)
        clear(eng.board, "e1")   # remove original king

        ok = eng.make_move(make("e4", "e6"))
        assert ok, "Pope 2-square move should succeed"
        assert eng.board.get_piece(pos("e6")).type == PieceType.KING
        assert eng.board.get_piece(pos("e4")) is None


# ── SAUDI ARABIA ─────────────────────────────────────────────────────────────

class TestSaudiArabia:
    def test_rooks_replaced_with_knights(self):
        eng = engine(Country.SAUDI_ARABIA, Country.UK)
        assert eng.board.get_piece(pos("a1")).type == PieceType.KNIGHT
        assert eng.board.get_piece(pos("h1")).type == PieceType.KNIGHT

    def test_bishop_explodes_on_capture(self):
        """Saudi bishop sacrifices itself and destroys the 3×3 area around the target."""
        eng = engine(Country.SAUDI_ARABIA, Country.UK)
        apply(eng, "d2", "d4")
        apply(eng, "e7", "e5")
        apply(eng, "c1", "g5")   # bishop slides to g5
        apply(eng, "g8", "f6")   # black knight to f6
        apply(eng, "g5", "f6")   # Saudi bishop captures f6 — EXPLOSION

        # Bishop should be gone (sacrificed)
        at_f6 = eng.board.get_piece(pos("f6"))
        assert at_f6 is None or at_f6.color != Color.WHITE, "Bishop sacrificed"
        # e7 is in the 3×3 blast radius of f6 — must be destroyed
        assert eng.board.get_piece(pos("e7")) is None, "e7 in blast radius"
        assert eng.board.get_piece(pos("g7")) is None, "g7 in blast radius"


# ── JEFF ─────────────────────────────────────────────────────────────────────

class TestJeff:
    def test_keeps_standard_army(self):
        eng = engine(Country.JEFF, Country.UK)
        assert eng.board.get_piece(pos("a1")).type == PieceType.ROOK
        assert eng.board.get_piece(pos("h1")).type == PieceType.ROOK
        assert eng.board.get_piece(pos("c1")).type == PieceType.BISHOP

    def test_queen_cannot_move_diagonally(self):
        """Jeff queen cannot move diagonally."""
        eng = engine(Country.JEFF, Country.UK)
        apply(eng, "d2", "d4")
        apply(eng, "e7", "e5")
        result = eng.make_move(make("d1", "a4"))   # diagonal — illegal for Jeff queen
        assert not result, "Jeff queen must not move diagonally"

    def test_queen_moves_straight(self):
        """Jeff queen slides along straight lines."""
        eng = engine(Country.JEFF, Country.UK)
        apply(eng, "d2", "d4")
        apply(eng, "e7", "e5")
        apply(eng, "d1", "d3")   # straight up the d-file
        assert eng.board.get_piece(pos("d3")).type == PieceType.QUEEN

    def test_queen_explodes_on_capture(self):
        """Jeff queen explodes (5×5 radius) when it captures."""
        eng = engine(Country.JEFF, Country.UK)
        # Clear d-file: push white d-pawn out then queen slides to d-file
        apply(eng, "d2", "d4")
        apply(eng, "e7", "e5")
        apply(eng, "d4", "e5")   # white pawn captures e5 — d-file now clear below d5
        apply(eng, "d7", "d5")   # black pawn to d5
        apply(eng, "d1", "d5")   # Jeff queen captures d5 — EXPLOSION

        # Queen sacrificed
        at_d5 = eng.board.get_piece(pos("d5"))
        assert at_d5 is None or at_d5.color != Color.WHITE, "Jeff queen sacrificed"
        # c4 is within 2-tile radius of d5 — verify blast cleared a wide area
        # d5 blast covers c3–e7 area; e7 black pawn should be gone
        assert eng.board.get_piece(pos("e7")) is None, "e7 in Jeff blast radius"


# ── JAPAN ────────────────────────────────────────────────────────────────────

class TestJapan:
    def test_rooks_and_knights_replaced_with_bishops(self):
        eng = engine(Country.JAPAN, Country.UK)
        for sq in ("a1", "b1", "g1", "h1"):
            assert eng.board.get_piece(pos(sq)).type == PieceType.BISHOP, \
                f"{sq} should be a bishop for Japan"

    def test_bishop_explodes_on_capture(self):
        """Japan bishop sacrifices itself and blasts 3×3 on capture."""
        eng = engine(Country.JAPAN, Country.UK)
        apply(eng, "c2", "c4")
        apply(eng, "d7", "d5")
        apply(eng, "b1", "d3")   # Japan bishop b1→d3
        apply(eng, "d5", "d4")
        apply(eng, "d3", "e4")   # bishop to e4
        apply(eng, "c7", "c5")
        apply(eng, "a2", "a3")
        apply(eng, "f7", "f5")   # black pawn to f5 — diagonal from e4
        apply(eng, "e4", "f5")   # bishop captures f5 — EXPLOSION

        # Bishop at e4 sacrificed, f5 area blasted
        assert eng.board.get_piece(pos("e4")) is None, "Bishop position cleared"
        assert eng.board.get_piece(pos("f5")) is None, "Target square blasted"
        assert eng.board.get_piece(pos("g6")) is None, "g6 in blast radius"

    def test_pawn_promotes_early_to_bishop(self):
        """Japan pawn becomes a bishop at rank 7 (one rank early for white)."""
        eng = engine(Country.JAPAN, Country.UK)
        # Place a white pawn at e6, clear e7 for it to advance
        clear(eng.board, "e6")
        clear(eng.board, "e7")
        pawn = Piece(PieceType.PAWN, Color.WHITE, pos("e6"))
        pawn.has_moved = True
        eng.board.place_piece(pawn)
        clear(eng.board, "e1")   # remove original king to avoid confusion with current_player check

        # Also need the engine's current_player to be WHITE — it is by default
        ok = eng.make_move(make("e6", "e7"))
        assert ok
        promoted = eng.board.get_piece(pos("e7"))
        assert promoted is not None and promoted.type == PieceType.BISHOP, \
            "Japan pawn should auto-promote to bishop"


# ── NDONGO ───────────────────────────────────────────────────────────────────

class TestNdongo:
    def test_king_replaced_with_queen(self):
        eng = engine(Country.NDONGO, Country.UK)
        assert eng.board.get_piece(pos("e1")).type == PieceType.QUEEN

    def test_keeps_knights_and_pawns(self):
        eng = engine(Country.NDONGO, Country.UK)
        assert eng.board.get_piece(pos("b1")).type == PieceType.KNIGHT
        assert eng.board.get_piece(pos("g1")).type == PieceType.KNIGHT
        assert eng.board.get_piece(pos("b2")).type == PieceType.PAWN
        assert eng.board.get_piece(pos("g2")).type == PieceType.PAWN
        black = engine(Country.UK, Country.NDONGO)
        assert black.board.get_piece(pos("e8")).type == PieceType.QUEEN
        assert black.board.get_piece(pos("g8")).type == PieceType.KNIGHT

    def test_surviving_queen_becomes_king_after_first_captured(self):
        """When Ndongo's first queen is captured, the surviving one becomes a king."""
        eng = engine(Country.UK, Country.NDONGO)
        # UK (white) advances a pawn to promote and capture the Ndongo d8 queen
        apply(eng, "e2", "e4")
        apply(eng, "d7", "d5")
        apply(eng, "e4", "d5")   # capture black d5 pawn
        apply(eng, "e7", "e6")
        apply(eng, "d5", "d6")
        apply(eng, "e6", "e5")
        apply(eng, "d6", "d7")
        apply(eng, "a7", "a6")
        apply(eng, "d7", "d8")   # pawn promotes (default=queen), captures Ndongo d8 queen

        # Surviving Ndongo queen at e8 should now be a king
        e8 = eng.board.get_piece(pos("e8"))
        assert e8 is not None and e8.type == PieceType.KING, \
            "Surviving Ndongo queen must convert to king"


# ── AUSTRALIA ────────────────────────────────────────────────────────────────

class TestAustralia:
    def test_pawns_start_on_fifth_rank(self):
        """Australian pawns start on rank 5, not rank 2."""
        eng = engine(Country.AUSTRALIA, Country.UK)
        for file in range(8):
            assert eng.board.get_piece(pos(f"{chr(97+file)}5")) is not None, \
                f"White Australian pawn should be at {chr(97+file)}5"
            assert eng.board.get_piece(pos(f"{chr(97+file)}2")) is None, \
                "Rank 2 should be empty for Australia"

    def test_pawn_moves_backward(self):
        """Australian white pawn moves toward rank 1, not rank 8."""
        eng = engine(Country.AUSTRALIA, Country.UK)
        pawn = eng.board.get_piece(pos("e5"))
        moves = eng.white_rules.get_legal_moves(pawn, eng.board)
        dests = {m.to_pos.to_notation() for m in moves}

        assert "e4" in dests, "Pawn should move backward to e4"
        assert "e3" not in dests, "Pawn must not double-step (no double-step for Australia)"
        assert "e6" not in dests, "Pawn must not move forward"

    def test_pawn_promotes_at_home_rank(self):
        """Australian white pawn promotes when it reaches rank 1."""
        eng = engine(Country.AUSTRALIA, Country.UK)
        # Australia's setup removes rank-2 pawns, so h2 is already clear
        clear(eng.board, "h1")   # remove the rook so h1 is open
        pawn = Piece(PieceType.PAWN, Color.WHITE, pos("h2"))
        pawn.has_moved = True
        eng.board.place_piece(pawn)

        ok = eng.make_move(make("h2", "h1"))
        assert ok
        promoted = eng.board.get_piece(pos("h1"))
        assert promoted is not None and promoted.type == PieceType.QUEEN, \
            "Australian pawn should promote at rank 1"

    def test_bishop_capture_poisons_captor(self):
        """A piece that captures an Australian bishop gets poisoned."""
        eng = engine(Country.AUSTRALIA, Country.UK)
        # Place a black knight at b3 — can jump to c1 (df=1,dr=-2)
        clear(eng.board, "b3")
        place(eng.board, PieceType.KNIGHT, Color.BLACK, "b3")

        apply(eng, "a5", "a4")   # white filler
        apply(eng, "b3", "c1")   # black knight captures c1 bishop on first black move

        assert len(eng.white_rules.poisoned) == 1, "Capturing knight should be poisoned"

    def test_usa_in_place_pawn_capture_of_bishop_is_poisoned(self):
        """Australia poison follows a USA pawn that captures without moving."""
        eng = engine(Country.AUSTRALIA, Country.USA)
        # Isolate a black USA pawn on e7 and an Australian bishop on d6.
        pawn = eng.board.get_piece(pos("e7"))
        bishop = eng.board.get_piece(pos("c1"))
        eng.board.remove_piece(pawn.position)
        eng.board.remove_piece(bishop.position)
        pawn.position = pos("e7")
        bishop.position = pos("d6")
        eng.board.place_piece(pawn)
        eng.board.place_piece(bishop)
        eng.current_player = Color.BLACK

        apply(eng, "e7", "d6")

        assert eng.board.get_piece(pos("e7")) is pawn
        assert eng.white_rules.poisoned
        assert eng.white_rules.poisoned[0]["piece"] is pawn

    def test_poisoned_piece_dies_after_timeout(self):
        """A poisoned piece that never returns home is removed after 2 turns."""
        eng = engine(Country.AUSTRALIA, Country.UK)
        clear(eng.board, "b3")
        place(eng.board, PieceType.KNIGHT, Color.BLACK, "b3")

        apply(eng, "a5", "a4")   # white 1
        apply(eng, "b3", "c1")   # black 1 — captures bishop on first move, expiry = clock+4

        # Knight at c1 (rank 0) — cure_rank for black non-pawn is rank 7. Not cured.
        apply(eng, "c5", "c4")          # white 3
        apply(eng, "c1", "d3")          # black 3 — knight to d3 (rank 2, not rank 7)
        apply(eng, "d5", "d4")          # white 4
        apply(eng, "d3", "c5")          # black 4 — clock hits expiry, poison kills it

        assert eng.board.get_piece(pos("c5")) is None, \
            "Poisoned knight should be removed after timeout"

    def test_poison_short_timer_triggers_after_move_20(self):
        """After full move 20 (40 half-moves) the poison window drops to 1 full turn.

        Clock timeline:
          set clock=39 manually, then:
          white apply_move  → clock 39→40
          black on_opponent_move (capture) → clock 40→41, 41>40 → duration=2, expiry=43
          white apply_move  → clock 41→42  (< 43, survives)
          black on_opponent_move → clock 42→43  (>= 43, dies)
        """
        eng = engine(Country.AUSTRALIA, Country.UK)
        clear(eng.board, "b3")
        place(eng.board, PieceType.KNIGHT, Color.BLACK, "b3")

        # Artificially advance the clock to 39 so the next white move tips it to 40
        # and the subsequent black capture sees clock=41 > 40 → short timer.
        eng.white_rules.half_move_clock = 39

        apply(eng, "a5", "a4")   # white — clock: 39→40
        apply(eng, "b3", "c1")   # black captures bishop — clock: 40→41, duration=2, expiry=43

        apply(eng, "c5", "c4")   # white — clock: 41→42  (piece survives: 42 < 43)
        apply(eng, "c1", "d3")   # black — clock: 42→43 = expiry → piece dies

        assert eng.board.get_piece(pos("d3")) is None, \
            "Short-timer poison (after move 20) should kill the piece after only 1 full turn"


# ── COLOMBIA ─────────────────────────────────────────────────────────────────

class TestColombia:
    def test_black_target_survives_persistence_and_is_exposed_to_owner(self):
        eng = engine(Country.USA, Country.COLOMBIA)
        target = eng.black_rules.target_square.to_notation()
        restored = GameEngine.from_persistence_dict(eng.to_persistence_dict())
        assert restored.black_rules.target_square.to_notation() == target
        assert restored.get_game_state()["black_cartel_boss_target"] == target

    def test_target_square_assigned_on_start(self):
        """Colombia gets a random target square on the enemy's back rank at game start."""
        eng = engine(Country.COLOMBIA, Country.UK)
        target = eng.white_rules.target_square
        assert target is not None, "Target square must be assigned"
        assert target.rank == 7, "White Colombia's target must be on rank 7 (enemy back rank)"
        assert 0 <= target.file <= 7

    def test_any_non_royal_piece_can_be_boss(self):
        """Colombia can designate a knight, bishop, rook, or pawn as El Dorado."""
        eng = engine(Country.COLOMBIA, Country.UK)
        knight = eng.board.get_piece(pos("b1"))
        assert knight is not None and knight.type == PieceType.KNIGHT
        eng.white_rules.set_cartel_boss(knight)
        assert eng.white_rules.cartel_boss is knight
        assert eng.white_rules.cartel_boss_selected

    def test_boss_reaches_target_becomes_queen(self):
        """When El Dorado reaches the target square it converts to a queen."""
        eng = engine(Country.COLOMBIA, Country.UK)
        # Force a known target and use a rook as boss
        eng.white_rules.target_square = pos("d8")
        # Clear the path: remove d-file pieces
        clear(eng.board, "d1")   # remove queen
        clear(eng.board, "d2")   # remove pawn blocking rook
        rook = eng.board.get_piece(pos("a1"))
        eng.white_rules.set_cartel_boss(rook)

        # Move rook to d1 then d8 via several moves; simpler: teleport to d7
        clear(eng.board, "d7")
        clear(eng.board, "d8")
        rook.position = pos("d7")
        rook.has_moved = True
        eng.board.place_piece(rook)
        clear(eng.board, "a1")

        ok = eng.make_move(make("d7", "d8"))
        assert ok, "Boss move to target square should succeed"
        piece_at_target = eng.board.get_piece(pos("d8"))
        assert piece_at_target is not None, "A piece should be at the target"
        assert piece_at_target.type == PieceType.QUEEN, "Boss must become a queen on reaching target"

    def test_boss_lost_on_own_move_is_dead_at_once(self):
        """A boss lost on Colombia's own move (Australian poison runs out as Colombia
        moves) is marked dead straight away, and stays dead through a save and reload."""
        eng = engine(Country.AUSTRALIA, Country.COLOMBIA)
        boss = eng.board.get_piece(pos("b8"))
        eng.black_rules.set_cartel_boss(boss)
        aus = eng.white_rules
        aus.poisoned.append({"piece": boss, "expiry": aus.half_move_clock + 2,
                             "cure_rank": 0, "left_home": True})   # not cured where it stands
        apply(eng, "g1", "f3")
        assert eng.board.get_piece(pos("b8")) is boss
        apply(eng, "h7", "h6")                     # Colombia moves; the poison runs out
        assert eng.board.get_piece(pos("b8")) is None, "the poisoned boss should die"
        assert eng.black_rules.cartel_boss is None and eng.black_rules.cartel_boss_dead
        restored = GameEngine.from_persistence_dict(eng.to_persistence_dict())
        assert restored.black_rules.cartel_boss is None and restored.black_rules.cartel_boss_dead

    def test_old_save_with_lost_boss_never_adopts_an_enemy(self):
        """Saves from before this fix can name a square El Dorado has left; whatever
        stands there now (here an enemy) must not become El Dorado."""
        eng = engine(Country.COLOMBIA, Country.UK)
        data = eng.to_persistence_dict()
        rules = data["white_rules"]
        rules["cartel_boss"], rules["cartel_boss_selected"], rules["cartel_boss_dead"] = "e7", True, False
        restored = GameEngine.from_persistence_dict(data)
        assert restored.white_rules.cartel_boss is None and restored.white_rules.cartel_boss_dead

    def test_boss_captured_marks_dead(self):
        """When El Dorado is captured, cartel_boss_dead is set."""
        eng = engine(Country.COLOMBIA, Country.UK)
        boss = eng.board.get_piece(pos("e2"))
        eng.white_rules.set_cartel_boss(boss)

        apply(eng, "e2", "e4")
        apply(eng, "a7", "a6")
        apply(eng, "e4", "e5")
        clear(eng.board, "d7")
        place(eng.board, PieceType.KNIGHT, Color.BLACK, "d7")
        apply(eng, "d7", "e5")   # black knight captures El Dorado

        assert eng.white_rules.cartel_boss_dead, "Boss should be marked dead after capture"


# ── MEXICO ───────────────────────────────────────────────────────────────────

class TestMexico:
    def test_queen_slides_through_own_pawns(self):
        """Mexico queen can move past a friendly pawn on the same file."""
        eng = engine(Country.MEXICO, Country.UK)
        # d2 has a white pawn — standard queen would be blocked, Mexico queen is not
        queen = eng.board.get_piece(pos("d1"))
        moves = eng.white_rules.get_legal_moves(queen, eng.board)
        dests = {m.to_pos.to_notation() for m in moves}
        assert "d3" in dests, "Mexico queen should slide through d2 pawn to reach d3"

    def test_rook_slides_through_own_pawns(self):
        """Mexico rook can slide past a friendly pawn."""
        eng = engine(Country.MEXICO, Country.UK)
        # Clear b1 knight so the a1 rook can move, then check it can pass a2 pawn
        clear(eng.board, "b1")
        rook = eng.board.get_piece(pos("a1"))
        moves = eng.white_rules.get_legal_moves(rook, eng.board)
        dests = {m.to_pos.to_notation() for m in moves}
        assert "a3" in dests, "Mexico rook should slide through a2 pawn to reach a3"

    def test_pawns_can_reach_back_rank_but_not_promote(self):
        """Mexico pawn can move to the back rank but stays a pawn — no promotion."""
        eng = engine(Country.MEXICO, Country.UK)
        # Place white pawn at d7 (d8 is empty — UK has no queen)
        clear(eng.board, "d7")
        pawn = Piece(PieceType.PAWN, Color.WHITE, pos("d7"))
        pawn.has_moved = True
        eng.board.place_piece(pawn)

        result = eng.make_move(make("d7", "d8"))
        assert result, "Mexico pawn should be allowed to reach the back rank"
        at_d8 = eng.board.get_piece(pos("d8"))
        assert at_d8 is not None and at_d8.type == PieceType.PAWN, \
            "Mexico pawn must stay a pawn — no promotion"

    def test_fourth_rank_wall_blocks_crossing(self):
        """Enemy piece cannot move from one side of Mexico's rank-4 wall to the other."""
        eng = engine(Country.MEXICO, Country.UK)
        # White Mexico pawn advances to d4 (rank-3 index = chess rank 4 = wall position)
        apply(eng, "d2", "d4")
        apply(eng, "a7", "a6")   # black filler

        # Place a black knight at e5 (rank 4) — e5→d3 crosses rank 3 through file d/e
        clear(eng.board, "e5")
        place(eng.board, PieceType.KNIGHT, Color.BLACK, "e5")
        apply(eng, "a2", "a3")   # white filler so it's black's turn

        # e5 (rank 4) → d3 (rank 2): crosses wall at rank 3, d4 pawn guards file 3
        result = eng.make_move(make("e5", "d3"))
        assert not result, "Knight jump across Mexico's rank-3 wall should be vetoed"

    def test_wall_allows_move_that_does_not_cross(self):
        """A move that stays on the same side of the wall is not blocked."""
        eng = engine(Country.MEXICO, Country.UK)
        apply(eng, "d2", "d4")
        apply(eng, "a7", "a6")
        # Black knight at g8 can move to h6 or f6 — neither crosses the wall
        apply(eng, "a2", "a3")
        apply(eng, "g8", "f6")   # f6 is rank 5, from rank 7: min=5, max=7, wall=4 → 5<4<7 false
        knight = eng.board.get_piece(pos("f6"))
        assert knight is not None and knight.type == PieceType.KNIGHT


class TestOldSetups:
    """Games saved before a country's setup changed replay from their own start."""

    def _old_jeff_game(self):
        eng = engine(Country.JEFF, Country.UK)
        for sq in ("a1", "h1"):   # Jeff's old setup: bishops in the corners
            eng.board.remove_piece(pos(sq))
            eng.board.place_piece(Piece(PieceType.BISHOP, Color.WHITE, pos(sq)))
        eng._initial_snapshot = eng._get_pieces_snapshot()
        apply(eng, "b2", "b3")
        apply(eng, "e7", "e5")
        apply(eng, "a1", "b2")    # the corner bishop: illegal from today's setup
        return eng

    def test_replay_uses_the_stored_start(self):
        from app.services import analysis_engine, bot
        eng = self._old_jeff_game()
        for at_ply in (analysis_engine.position_at_ply, bot.position_at_ply):
            later = at_ply(eng, 3)
            assert later.board.get_piece(pos("b2")).type == PieceType.BISHOP
            assert later.board.get_piece(pos("a1")) is None

    def test_new_games_still_use_todays_setup(self):
        eng = engine(Country.JEFF, Country.UK)
        assert eng.fresh_replay().board.get_piece(pos("a1")).type == PieceType.ROOK
