"""
Country-specific chess variant rules and modifiers
"""

from typing import List, Dict, Optional, Tuple
from .types import Country, PieceType, Color, Move, Piece, Position
from .board import ChessBoard

class CountryRules:
    """Base class for country-specific rules"""

    def __init__(self, country: Country, color: Optional[Color] = None):
        self.country = country
        self.color = color

    def setup_pieces(self, board: ChessBoard) -> None:
        """Modify initial board setup based on country rules"""
        pass

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        """Get legal moves for a piece, modified by country rules"""
        return board.get_legal_moves(piece)

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        """Apply move to board, returns dict with effects (captures, explosions, etc)"""
        result = {"captures": []}

        piece = board.remove_piece(move.from_pos)
        if not piece:
            return result

        # En passant: the captured pawn is not at to_pos but one rank back
        if move.is_en_passant:
            captured = board.remove_piece(Position(move.to_pos.file, move.from_pos.rank))
        else:
            captured = board.remove_piece(move.to_pos)

        if captured:
            result["captures"].append(captured)

        piece.position = move.to_pos
        piece.has_moved = True

        # Pawn promotion
        promotion_rank = 7 if piece.color == Color.WHITE else 0
        if piece.type == PieceType.PAWN and piece.position.rank == promotion_rank:
            piece.type = move.promotion_to if move.promotion_to else PieceType.QUEEN

        board.place_piece(piece)

        # Castling: also slide the rook to its new square
        if move.is_castle:
            rank = move.from_pos.rank
            if move.to_pos.file > move.from_pos.file:  # King-side
                rook_from, rook_to = Position(7, rank), Position(5, rank)
            else:                                        # Queen-side
                rook_from, rook_to = Position(0, rank), Position(3, rank)
            rook = board.remove_piece(rook_from)
            if rook:
                rook.position = rook_to
                rook.has_moved = True
                board.place_piece(rook)

        return result

    def on_opponent_move(self, move: Move, board: ChessBoard) -> None:
        """Called after the opponent makes a move. Override to track game state."""
        pass

    def allows_capture_at(self, target_pos: Position, board: ChessBoard) -> bool:
        """Return False to veto the opponent capturing one of your pieces at target_pos.
        Override to impose special capture requirements (e.g. India's 2-attacker rule)."""
        return True

    def find_royal_piece(self, board: ChessBoard) -> Optional[Piece]:
        """Return the piece whose capture ends the game for this country.
        Override for countries that start without a standard king (e.g. Ndongo)."""
        return board.find_king(self.color)


class USARules(CountryRules):
    """USA: No Rooks, Pawns can attack without moving"""

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            board.remove_piece(Position(0, 0))
            board.remove_piece(Position(7, 0))
        elif self.color == Color.BLACK:
            board.remove_piece(Position(0, 7))
            board.remove_piece(Position(7, 7))

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        moves = board.get_legal_moves(piece)

        if piece.type == PieceType.PAWN:
            # Replace standard diagonal captures with attack-in-place moves.
            # The pawn stays put; only the enemy piece is removed.
            moves = [m for m in moves if not m.is_capture]
            direction = -1 if piece.color == Color.BLACK else 1
            for file_offset in [-1, 1]:
                attack_pos = Position(piece.position.file + file_offset, piece.position.rank + direction)
                if board.is_valid_position(attack_pos):
                    target = board.get_piece(attack_pos)
                    if target and target.color != piece.color:
                        moves.append(Move(piece.position, attack_pos, is_capture=True))

        return moves

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        piece = board.get_piece(move.from_pos)

        if piece and piece.type == PieceType.PAWN and move.is_capture:
            # Attack-in-place: remove the enemy piece, pawn does not move.
            result = {"captures": []}
            captured = board.remove_piece(move.to_pos)
            if captured:
                result["captures"].append(captured)
            return result

        return super().apply_move(move, board)


class UKRules(CountryRules):
    """UK: No Queen, Pawns can attack directly in front of them"""
    
    def setup_pieces(self, board: ChessBoard) -> None:
        """Remove queen for this country only"""
        if self.color == Color.WHITE:
            board.remove_piece(Position(3, 0))  # White queen
        elif self.color == Color.BLACK:
            board.remove_piece(Position(3, 7))  # Black queen
    
    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        if piece.type == PieceType.KING:
            # UK king moves like a queen (compensation for no queen)
            return board._get_straight_moves(piece) + board._get_diagonal_moves(piece)

        moves = board.get_legal_moves(piece)

        if piece.type == PieceType.PAWN:
            direction = -1 if piece.color == Color.BLACK else 1
            front_pos = Position(piece.position.file, piece.position.rank + direction)
            if board.is_valid_position(front_pos):
                target = board.get_piece(front_pos)
                if target and target.color != piece.color:
                    moves.append(Move(piece.position, front_pos, is_capture=True))

        return moves


class FranceRules(CountryRules):
    """FRANCE: Pawns can always perform en passant (even on later turns), Queen dies on move 15"""

    def __init__(self, country: Country, color: Optional[Color] = None):
        super().__init__(country, color)
        self.move_count = 0
        self.queen_killed_at_move = 15
        # Maps (ep_file, ep_rank) -> (pawn_file, pawn_rank) for every enemy double-pawn move ever made.
        self.en_passant_targets: Dict[Tuple[int, int], Tuple[int, int]] = {}

    def on_opponent_move(self, move: Move, board: ChessBoard) -> None:
        """Track any enemy pawn that makes a double-move so France can always en passant it."""
        piece = board.get_piece(move.to_pos)
        if (piece and piece.type == PieceType.PAWN and
                move.to_pos.file == move.from_pos.file and
                abs(move.to_pos.rank - move.from_pos.rank) == 2):
            ep_rank = (move.from_pos.rank + move.to_pos.rank) // 2
            ep_key = (move.to_pos.file, ep_rank)
            self.en_passant_targets[ep_key] = (move.to_pos.file, move.to_pos.rank)

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        moves = board.get_legal_moves(piece)

        if piece.type == PieceType.QUEEN and self.move_count >= self.queen_killed_at_move:
            return []

        if piece.type == PieceType.PAWN:
            for (ep_file, ep_rank), (pawn_file, pawn_rank) in self.en_passant_targets.items():
                # France pawn must be on the same rank as the enemy pawn, one file away.
                if piece.position.rank == pawn_rank and abs(piece.position.file - pawn_file) == 1:
                    enemy_pawn = board.get_piece(Position(pawn_file, pawn_rank))
                    if enemy_pawn and enemy_pawn.type == PieceType.PAWN and enemy_pawn.color != piece.color:
                        moves.append(Move(piece.position, Position(ep_file, ep_rank),
                                          is_capture=True, is_en_passant=True))

        return moves

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        # Base class handles en passant, promotion, and castling.
        result = super().apply_move(move, board)

        self.move_count += 1

        if self.move_count == self.queen_killed_at_move:
            for p in board.get_all_pieces(self.color):
                if p.type == PieceType.QUEEN:
                    board.remove_piece(p.position)
                    result["captures"].append(p)

        return result


class GermanyRules(CountryRules):
    """GERMANY: Sacrifice opposite-color bishop at start; knights explode on capture"""

    def setup_pieces(self, board: ChessBoard) -> None:
        # White king sits on a dark square (e1). Remove its light-squared bishop (f1).
        # Black king sits on a light square (e8). Remove its dark-squared bishop (f8).
        if self.color == Color.WHITE:
            board.remove_piece(Position(5, 0))   # f1
        elif self.color == Color.BLACK:
            board.remove_piece(Position(5, 7))   # f8

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        piece = board.get_piece(move.from_pos)

        if piece and piece.type == PieceType.KNIGHT and move.is_capture:
            result: Dict = {"captures": [], "explosions": []}

            # Sacrifice the knight (remove it before the blast so it can't "survive" its own radius)
            board.remove_piece(move.from_pos)

            # Explode: remove every piece in the 3×3 area centred on the target square
            for df in [-1, 0, 1]:
                for dr in [-1, 0, 1]:
                    blast_pos = Position(move.to_pos.file + df, move.to_pos.rank + dr)
                    if board.is_valid_position(blast_pos):
                        victim = board.remove_piece(blast_pos)
                        if victim:
                            result["captures"].append(victim)
                            result["explosions"].append(victim.position.to_notation())

            return result

        return super().apply_move(move, board)


class VaticanCityRules(CountryRules):
    """VATICAN CITY: Knights replaced by bishops; king is a pope (moves 1–2 squares any direction);
    pawns in front of the new bishops are removed."""

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            for file in (1, 6):                          # b1, g1
                board.remove_piece(Position(file, 0))    # remove knight
                board.place_piece(Piece(PieceType.BISHOP, Color.WHITE, Position(file, 0)))
                board.remove_piece(Position(file, 1))    # remove pawn in front
        elif self.color == Color.BLACK:
            for file in (1, 6):                          # b8, g8
                board.remove_piece(Position(file, 7))
                board.place_piece(Piece(PieceType.BISHOP, Color.BLACK, Position(file, 7)))
                board.remove_piece(Position(file, 6))    # remove pawn in front

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        if piece.type == PieceType.KING:
            return self._get_pope_moves(piece, board)
        return board.get_legal_moves(piece)

    def _get_pope_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        """Pope moves 1 or 2 squares in any of the 8 directions; cannot jump over pieces."""
        moves = []
        for df in [-1, 0, 1]:
            for dr in [-1, 0, 1]:
                if df == 0 and dr == 0:
                    continue
                # First square
                pos1 = Position(piece.position.file + df, piece.position.rank + dr)
                if not board.is_valid_position(pos1):
                    continue
                target1 = board.get_piece(pos1)
                if target1:
                    if target1.color != piece.color:
                        moves.append(Move(piece.position, pos1, is_capture=True))
                    # Blocked — cannot reach the second square
                else:
                    moves.append(Move(piece.position, pos1))
                    # Second square (only reachable if first is empty)
                    pos2 = Position(piece.position.file + 2 * df, piece.position.rank + 2 * dr)
                    if board.is_valid_position(pos2):
                        target2 = board.get_piece(pos2)
                        if not target2 or target2.color != piece.color:
                            moves.append(Move(piece.position, pos2, is_capture=target2 is not None))
        return moves


class SaudiArabiaRules(CountryRules):
    """SAUDI ARABIA: Rooks replaced by knights; bishops explode on capture (same as Germany's knights)."""

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            for file in (0, 7):                          # a1, h1
                board.remove_piece(Position(file, 0))
                board.place_piece(Piece(PieceType.KNIGHT, Color.WHITE, Position(file, 0)))
        elif self.color == Color.BLACK:
            for file in (0, 7):                          # a8, h8
                board.remove_piece(Position(file, 7))
                board.place_piece(Piece(PieceType.KNIGHT, Color.BLACK, Position(file, 7)))

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        piece = board.get_piece(move.from_pos)

        if piece and piece.type == PieceType.BISHOP and move.is_capture:
            result: Dict = {"captures": [], "explosions": []}

            board.remove_piece(move.from_pos)   # bishop is sacrificed

            for df in [-1, 0, 1]:
                for dr in [-1, 0, 1]:
                    blast_pos = Position(move.to_pos.file + df, move.to_pos.rank + dr)
                    if board.is_valid_position(blast_pos):
                        victim = board.remove_piece(blast_pos)
                        if victim:
                            result["captures"].append(victim)
                            result["explosions"].append(victim.position.to_notation())

            return result

        return super().apply_move(move, board)


class IndiaRules(CountryRules):
    """INDIA: Bishops → pawns; same knight can't move two turns in a row;
    knights require 2 attackers to be captured."""

    def __init__(self, country: Country, color: Optional[Color] = None):
        super().__init__(country, color)
        # Python object id of the knight that moved on India's last turn; None if it was a non-knight.
        self._last_moved_knight_id: Optional[int] = None

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            for file in (2, 5):                          # c1, f1
                board.remove_piece(Position(file, 0))
                board.place_piece(Piece(PieceType.PAWN, Color.WHITE, Position(file, 0)))
        elif self.color == Color.BLACK:
            for file in (2, 5):                          # c8, f8
                board.remove_piece(Position(file, 7))
                board.place_piece(Piece(PieceType.PAWN, Color.BLACK, Position(file, 7)))

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        if piece.type == PieceType.KNIGHT and id(piece) == self._last_moved_knight_id:
            return []   # this knight just moved — it must sit out one turn
        return board.get_legal_moves(piece)

    def allows_capture_at(self, target_pos: Position, board: ChessBoard) -> bool:
        target = board.get_piece(target_pos)
        if target and target.type == PieceType.KNIGHT and target.color == self.color:
            opponent_color = Color.BLACK if self.color == Color.WHITE else Color.WHITE
            attacker_count = sum(
                1 for p in board.get_all_pieces(opponent_color)
                if board._can_attack(p, target_pos)
            )
            return attacker_count >= 2
        return True

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        piece = board.get_piece(move.from_pos)
        result = super().apply_move(move, board)
        # Track which knight (if any) just moved so it's locked next turn
        if piece and piece.type == PieceType.KNIGHT:
            self._last_moved_knight_id = id(piece)
        else:
            self._last_moved_knight_id = None
        return result


class JeffRules(CountryRules):
    """JEFF: Rooks → bishops; queen moves like a rook; queen explodes (2-tile radius) on capture."""

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            for file in (0, 7):                          # a1, h1
                board.remove_piece(Position(file, 0))
                board.place_piece(Piece(PieceType.BISHOP, Color.WHITE, Position(file, 0)))
        elif self.color == Color.BLACK:
            for file in (0, 7):                          # a8, h8
                board.remove_piece(Position(file, 7))
                board.place_piece(Piece(PieceType.BISHOP, Color.BLACK, Position(file, 7)))

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        if piece.type == PieceType.QUEEN:
            # Queen slides along straight lines only (rook movement)
            return board._get_straight_moves(piece)
        return board.get_legal_moves(piece)

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        piece = board.get_piece(move.from_pos)

        if piece and piece.type == PieceType.QUEEN and move.is_capture:
            result: Dict = {"captures": [], "explosions": []}

            board.remove_piece(move.from_pos)   # queen is sacrificed

            # 2-tile radius = 5×5 area centred on the capture square
            for df in range(-2, 3):
                for dr in range(-2, 3):
                    blast_pos = Position(move.to_pos.file + df, move.to_pos.rank + dr)
                    if board.is_valid_position(blast_pos):
                        victim = board.remove_piece(blast_pos)
                        if victim:
                            result["captures"].append(victim)
                            result["explosions"].append(victim.position.to_notation())

            return result

        return super().apply_move(move, board)


class JapanRules(CountryRules):
    """JAPAN: Rooks and knights → bishops; all bishops explode on capture;
    pawns promote 1 rank early (rank 6/1) to bishops only."""

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            for file in (0, 1, 6, 7):   # a1, b1, g1, h1  (rooks + knights)
                board.remove_piece(Position(file, 0))
                board.place_piece(Piece(PieceType.BISHOP, Color.WHITE, Position(file, 0)))
        elif self.color == Color.BLACK:
            for file in (0, 1, 6, 7):   # a8, b8, g8, h8
                board.remove_piece(Position(file, 7))
                board.place_piece(Piece(PieceType.BISHOP, Color.BLACK, Position(file, 7)))

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        piece = board.get_piece(move.from_pos)
        was_pawn = piece is not None and piece.type == PieceType.PAWN

        # Bishop capture → explosion (bishop sacrificed, 3×3 blast)
        if piece and piece.type == PieceType.BISHOP and move.is_capture:
            result: Dict = {"captures": [], "explosions": []}
            board.remove_piece(move.from_pos)
            for df in [-1, 0, 1]:
                for dr in [-1, 0, 1]:
                    blast_pos = Position(move.to_pos.file + df, move.to_pos.rank + dr)
                    if board.is_valid_position(blast_pos):
                        victim = board.remove_piece(blast_pos)
                        if victim:
                            result["captures"].append(victim)
                            result["explosions"].append(victim.position.to_notation())
            return result

        result = super().apply_move(move, board)

        # Early promotion: pawns become bishops at rank 6 (white) / rank 1 (black)
        if was_pawn:
            dest = board.get_piece(move.to_pos)
            if dest:
                early_promo = (
                    (piece.color == Color.WHITE and dest.position.rank >= 6) or
                    (piece.color == Color.BLACK and dest.position.rank <= 1)
                )
                if early_promo:
                    dest.type = PieceType.BISHOP

        return result


class NdongoRules(CountryRules):
    """NDONGO: King → second queen; knights → pawns.
    When one queen dies the other becomes a king."""

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            board.remove_piece(Position(4, 0))   # e1: replace king with queen
            board.place_piece(Piece(PieceType.QUEEN, Color.WHITE, Position(4, 0)))
            for file in (1, 6):                  # b1, g1: knights → pawns
                board.remove_piece(Position(file, 0))
                board.place_piece(Piece(PieceType.PAWN, Color.WHITE, Position(file, 0)))
        elif self.color == Color.BLACK:
            board.remove_piece(Position(4, 7))   # e8
            board.place_piece(Piece(PieceType.QUEEN, Color.BLACK, Position(4, 7)))
            for file in (1, 6):
                board.remove_piece(Position(file, 7))
                board.place_piece(Piece(PieceType.PAWN, Color.BLACK, Position(file, 7)))

    def find_royal_piece(self, board: ChessBoard) -> Optional[Piece]:
        # After conversion the surviving queen becomes a king piece; fall back to any queen.
        king = board.find_king(self.color)
        if king:
            return king
        queens = [p for p in board.get_all_pieces(self.color) if p.type == PieceType.QUEEN]
        return queens[0] if queens else None

    def on_opponent_move(self, move: Move, board: ChessBoard) -> None:
        # When the opponent captures one of our queens and we have no king yet,
        # convert the surviving queen to a king (changes its movement to king-range).
        if not board.find_king(self.color):
            our_queens = [p for p in board.get_all_pieces(self.color)
                          if p.type == PieceType.QUEEN]
            if len(our_queens) == 1:
                our_queens[0].type = PieceType.KING


class RussiaRules(CountryRules):
    """RUSSIA: Pawns can retreat any number of squares; one piece sits in the gulag (frozen);
    capturing an opponent's piece whose type matches the gulag piece releases it to its original square."""

    def __init__(self, country: Country, color: Optional[Color] = None):
        super().__init__(country, color)
        self.gulag_piece: Optional[Piece] = None
        # Position recorded at the moment the piece was sent to the gulag
        self.gulag_original_pos: Optional[Position] = None

    def set_gulag(self, piece: Optional[Piece]) -> None:
        """Designate a piece as the gulag prisoner (or clear with None)."""
        self.gulag_piece = piece
        if piece:
            self.gulag_original_pos = Position(piece.position.file, piece.position.rank)
        else:
            self.gulag_original_pos = None

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        # The gulag piece is completely frozen
        if self.gulag_piece and id(piece) == id(self.gulag_piece):
            return []

        moves = board.get_legal_moves(piece)

        if piece.type == PieceType.PAWN:
            # Retreat: slide backward along the same file, any distance, no captures
            backward = -1 if piece.color == Color.WHITE else 1
            for dist in range(1, 8):
                retreat_pos = Position(piece.position.file,
                                       piece.position.rank + backward * dist)
                if not board.is_valid_position(retreat_pos):
                    break
                if board.get_piece(retreat_pos):
                    break   # blocked — cannot jump or capture backwards
                moves.append(Move(piece.position, retreat_pos))

        return moves

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        result = super().apply_move(move, board)

        # Release gulag piece if Russia captured an opponent piece of the same type
        if self.gulag_piece and result.get("captures"):
            for captured in result["captures"]:
                if (captured.color != self.color and
                        captured.type == self.gulag_piece.type):
                    # Teleport the gulag piece back, displacing whatever is there
                    displaced = board.remove_piece(self.gulag_original_pos)
                    if displaced:
                        result["captures"].append(displaced)
                    self.gulag_piece.position = Position(self.gulag_original_pos.file,
                                                         self.gulag_original_pos.rank)
                    self.gulag_piece.has_moved = True
                    board.place_piece(self.gulag_piece)
                    result["released_from_gulag"] = self.gulag_original_pos.to_notation()
                    self.gulag_piece = None
                    self.gulag_original_pos = None
                    break

        return result

    def on_opponent_move(self, move: Move, board: ChessBoard) -> None:
        # Clear gulag reference if the gulag piece was captured by the opponent
        if self.gulag_piece:
            at_pos = board.get_piece(self.gulag_piece.position)
            if at_pos is not self.gulag_piece:
                self.gulag_piece = None
                self.gulag_original_pos = None


# Country rules registry
COUNTRY_RULES: Dict[Country, type] = {
    Country.USA: USARules,
    Country.UK: UKRules,
    Country.FRANCE: FranceRules,
    Country.GERMANY: GermanyRules,
    Country.VATICAN_CITY: VaticanCityRules,
    Country.SAUDI_ARABIA: SaudiArabiaRules,
    Country.JEFF: JeffRules,
    Country.INDIA: IndiaRules,
    Country.JAPAN: JapanRules,
    Country.NDONGO: NdongoRules,
    Country.RUSSIA: RussiaRules,
}

def get_country_rules(country: Country, color: Optional[Color] = None) -> CountryRules:
    """Factory function to get country rules instance"""
    rules_class = COUNTRY_RULES.get(country, CountryRules)
    return rules_class(country, color)
