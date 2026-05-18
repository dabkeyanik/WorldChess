"""
Country-specific chess variant rules and modifiers
"""

from typing import List, Dict, Optional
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

    def on_opponent_move(self, move: Move, board: ChessBoard, result: Optional[Dict] = None) -> None:
        """Called after the opponent makes a move. Override to track game state."""
        pass

    def allows_capture_at(self, target_pos: Position, board: ChessBoard) -> bool:
        """Return False to veto the opponent capturing one of your pieces at target_pos.
        Override to impose special capture requirements (e.g. India's 2-attacker rule)."""
        return True

    def veto_opponent_move(self, move: Move, piece: Piece, board: ChessBoard) -> bool:
        """Return True to block any opponent move (not just captures).
        Override for zone/wall restrictions (e.g. Mexico's 4th-rank wall)."""
        return False

    def find_royal_piece(self, board: ChessBoard) -> Optional[Piece]:
        """Return the piece whose capture ends the game for this country.
        Override for countries that start without a standard king (e.g. Ndongo)."""
        return board.find_king(self.color)


class USARules(CountryRules):
    """USA: No rooks; knights replaced by Tanks (rook-type, 5-square range, needs 2 attackers to capture);
    pawns attack in place."""

    _TANK_DIRS = [(0, 1), (0, -1), (1, 0), (-1, 0)]

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            board.remove_piece(Position(0, 0))   # a1 rook
            board.remove_piece(Position(7, 0))   # h1 rook
            for file in (1, 6):                  # b1, g1: knights → tanks
                board.remove_piece(Position(file, 0))
                board.place_piece(Piece(PieceType.ROOK, Color.WHITE, Position(file, 0)))
        elif self.color == Color.BLACK:
            board.remove_piece(Position(0, 7))   # a8 rook
            board.remove_piece(Position(7, 7))   # h8 rook
            for file in (1, 6):                  # b8, g8: knights → tanks
                board.remove_piece(Position(file, 7))
                board.place_piece(Piece(PieceType.ROOK, Color.BLACK, Position(file, 7)))

    def _get_tank_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        """Rook movement capped at 5 squares per direction."""
        moves = []
        for df, dr in self._TANK_DIRS:
            for dist in range(1, 6):
                target_pos = Position(piece.position.file + df * dist,
                                      piece.position.rank + dr * dist)
                if not board.is_valid_position(target_pos):
                    break
                target = board.get_piece(target_pos)
                if target is None:
                    moves.append(Move(piece.position, target_pos))
                elif target.color != piece.color:
                    moves.append(Move(piece.position, target_pos, is_capture=True))
                    break
                else:
                    break
        return moves

    def allows_capture_at(self, target_pos: Position, board: ChessBoard) -> bool:
        target = board.get_piece(target_pos)
        if target and target.type == PieceType.ROOK and target.color == self.color:
            opp = Color.BLACK if self.color == Color.WHITE else Color.WHITE
            attackers = sum(1 for p in board.get_all_pieces(opp)
                            if board._can_attack(p, target_pos))
            return attackers >= 2
        return True

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        if piece.type == PieceType.ROOK:
            return self._get_tank_moves(piece, board)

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
            # UK king slides like a queen in all 8 directions; also retains castling rights
            sliding = board._get_straight_moves(piece) + board._get_diagonal_moves(piece)
            castling = [m for m in board._get_king_moves(piece) if m.is_castle]
            return sliding + castling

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
    """FRANCE: King is Napoleon — moves like a king AND a knight.
    Pawns can always perform en passant. Queen is removed on France's 15th move."""

    def __init__(self, country: Country, color: Optional[Color] = None):
        super().__init__(country, color)
        self.move_count = 0
        self.queen_killed_at_move = 15

    _KNIGHT_OFFSETS = [(1,2),(1,-2),(-1,2),(-1,-2),(2,1),(2,-1),(-2,1),(-2,-1)]

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        # Napoleon: king moves like a normal king AND like a knight
        if piece.type == PieceType.KING:
            moves = board.get_legal_moves(piece)   # standard king moves + castling
            for df, dr in self._KNIGHT_OFFSETS:
                target_pos = Position(piece.position.file + df, piece.position.rank + dr)
                if not board.is_valid_position(target_pos):
                    continue
                target = board.get_piece(target_pos)
                if target is None:
                    moves.append(Move(piece.position, target_pos))
                elif target.color != piece.color:
                    moves.append(Move(piece.position, target_pos, is_capture=True))
            return moves

        moves = board.get_legal_moves(piece)

        if piece.type == PieceType.QUEEN and self.move_count >= self.queen_killed_at_move:
            return []

        if piece.type == PieceType.PAWN:
            direction = -1 if piece.color == Color.BLACK else 1
            for file_offset in [-1, 1]:
                adj_pos = Position(piece.position.file + file_offset, piece.position.rank)
                if not board.is_valid_position(adj_pos):
                    continue
                enemy = board.get_piece(adj_pos)
                if enemy and enemy.type == PieceType.PAWN and enemy.color != piece.color:
                    ep_target = Position(piece.position.file + file_offset,
                                         piece.position.rank + direction)
                    if board.is_valid_position(ep_target) and not board.get_piece(ep_target):
                        if not any(m.to_pos.file == ep_target.file and
                                   m.to_pos.rank == ep_target.rank and
                                   m.is_en_passant for m in moves):
                            moves.append(Move(piece.position, ep_target,
                                              is_capture=True, is_en_passant=True))

        return moves

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        result = super().apply_move(move, board)

        self.move_count += 1

        if self.move_count >= self.queen_killed_at_move:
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

            # Explode: remove only opponent pieces in the 3×3 area centred on the target square
            for df in [-1, 0, 1]:
                for dr in [-1, 0, 1]:
                    blast_pos = Position(move.to_pos.file + df, move.to_pos.rank + dr)
                    if board.is_valid_position(blast_pos):
                        victim = board.get_piece(blast_pos)
                        if victim and victim.color != self.color:
                            board.remove_piece(blast_pos)
                            result["captures"].append(victim)
                            result["explosions"].append(blast_pos.to_notation())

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

            # Explode: remove only opponent pieces in the 3×3 area
            for df in [-1, 0, 1]:
                for dr in [-1, 0, 1]:
                    blast_pos = Position(move.to_pos.file + df, move.to_pos.rank + dr)
                    if board.is_valid_position(blast_pos):
                        victim = board.get_piece(blast_pos)
                        if victim and victim.color != self.color:
                            board.remove_piece(blast_pos)
                            result["captures"].append(victim)
                            result["explosions"].append(blast_pos.to_notation())

            return result

        return super().apply_move(move, board)


class IndiaRules(CountryRules):
    """INDIA: Bishops → pawns; same knight can't move two turns in a row;
    knights require 2 attackers to be captured."""

    def __init__(self, country: Country, color: Optional[Color] = None):
        super().__init__(country, color)
        # (file, rank) of the knight that moved last turn; None if last move was not a knight.
        # Stored as a coordinate tuple so it survives deepcopy (id() does not).
        self._last_moved_knight_pos: Optional[tuple] = None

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
        if (piece.type == PieceType.KNIGHT
                and self._last_moved_knight_pos is not None
                and (piece.position.file, piece.position.rank) == self._last_moved_knight_pos):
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
        # Track where the moving knight landed so it's locked next turn
        if piece and piece.type == PieceType.KNIGHT:
            self._last_moved_knight_pos = (move.to_pos.file, move.to_pos.rank)
        else:
            self._last_moved_knight_pos = None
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

        # Bishop capture → explosion (bishop sacrificed, 3×3 blast, opponent pieces only)
        if piece and piece.type == PieceType.BISHOP and move.is_capture:
            result: Dict = {"captures": [], "explosions": []}
            board.remove_piece(move.from_pos)
            for df in [-1, 0, 1]:
                for dr in [-1, 0, 1]:
                    blast_pos = Position(move.to_pos.file + df, move.to_pos.rank + dr)
                    if board.is_valid_position(blast_pos):
                        victim = board.get_piece(blast_pos)
                        if victim and victim.color != self.color:
                            board.remove_piece(blast_pos)
                            result["captures"].append(victim)
                            result["explosions"].append(blast_pos.to_notation())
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
                board.remove_piece(Position(file, 1))  # clear b2/g2 so pawn can move
        elif self.color == Color.BLACK:
            board.remove_piece(Position(4, 7))   # e8
            board.place_piece(Piece(PieceType.QUEEN, Color.BLACK, Position(4, 7)))
            for file in (1, 6):
                board.remove_piece(Position(file, 7))
                board.place_piece(Piece(PieceType.PAWN, Color.BLACK, Position(file, 7)))
                board.remove_piece(Position(file, 6))  # clear b7/g7 so pawn can move

    def find_royal_piece(self, board: ChessBoard) -> Optional[Piece]:
        # After conversion the surviving queen becomes a king piece; fall back to any queen.
        king = board.find_king(self.color)
        if king:
            return king
        queens = [p for p in board.get_all_pieces(self.color) if p.type == PieceType.QUEEN]
        return queens[0] if queens else None

    def on_opponent_move(self, move: Move, board: ChessBoard, result: Optional[Dict] = None) -> None:
        # When the opponent captures one of our queens and we have no king yet,
        # convert the surviving queen to a king (changes its movement to king-range).
        if not board.find_king(self.color):
            our_queens = [p for p in board.get_all_pieces(self.color)
                          if p.type == PieceType.QUEEN]
            if len(our_queens) == 1:
                our_queens[0].type = PieceType.KING


class RussiaRules(CountryRules):
    """RUSSIA: King is a Tsar — slides like a queen in all 8 directions (castling retained).
    Pawns can retreat any number of squares.
    The most recently captured Russian piece sits in the gulag (off-board);
    capturing an opponent piece whose type matches the gulag piece revives it at its capture square."""

    def __init__(self, country: Country, color: Optional[Color] = None):
        super().__init__(country, color)
        self.gulag_piece: Optional[Piece] = None
        self.gulag_original_pos: Optional[Position] = None

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        # Tsar slides like a queen; castling rights retained
        if piece.type == PieceType.KING:
            sliding = board._get_straight_moves(piece) + board._get_diagonal_moves(piece)
            castling = [m for m in board._get_king_moves(piece) if m.is_castle]
            return sliding + castling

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

    def on_opponent_move(self, move: Move, board: ChessBoard, result: Optional[Dict] = None) -> None:
        # The most recently captured Russian piece becomes the new gulag piece.
        # Kings cannot be sent to the gulag (their capture ends the game).
        if result:
            for captured in result.get("captures", []):
                if captured.color == self.color and captured.type != PieceType.KING:
                    self.gulag_piece = captured
                    self.gulag_original_pos = Position(captured.position.file,
                                                        captured.position.rank)


class AustraliaRules(CountryRules):
    """AUSTRALIA: Pawns start on 5th rank and move backwards.
    Any piece that captures an Australian bishop is poisoned and dies unless it returns home."""

    def __init__(self, country: Country, color: Optional[Color] = None):
        super().__init__(country, color)
        self.poisoned: List[Dict] = []   # {"piece", "expiry", "cure_rank"}
        self._bishop_count: int = 2      # standard 2 bishops; set before first opponent move
        self.half_move_clock: int = 0

    def setup_pieces(self, board: ChessBoard) -> None:
        if self.color == Color.WHITE:
            for file in range(8):
                board.remove_piece(Position(file, 1))  # clear rank 2 pawns
                board.place_piece(Piece(PieceType.PAWN, Color.WHITE, Position(file, 4)))
        elif self.color == Color.BLACK:
            for file in range(8):
                board.remove_piece(Position(file, 6))  # clear rank 7 pawns
                board.place_piece(Piece(PieceType.PAWN, Color.BLACK, Position(file, 3)))

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        if piece.type != PieceType.PAWN:
            return board.get_legal_moves(piece)
        return self._backward_pawn_moves(piece, board)

    def _backward_pawn_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        moves = []
        direction = -1 if piece.color == Color.WHITE else 1
        start_rank = 4 if piece.color == Color.WHITE else 3

        # Single step backward only (no double-step)
        fwd = Position(piece.position.file, piece.position.rank + direction)
        if board.is_valid_position(fwd) and not board.get_piece(fwd):
            moves.append(Move(piece.position, fwd))

        # Diagonal captures (backward)
        for df in [-1, 1]:
            cap = Position(piece.position.file + df, piece.position.rank + direction)
            if board.is_valid_position(cap):
                target = board.get_piece(cap)
                if target and target.color != piece.color:
                    moves.append(Move(piece.position, cap, is_capture=True))

        return moves

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        result: Dict = {"captures": []}
        piece = board.remove_piece(move.from_pos)
        if not piece:
            return result

        if move.is_en_passant:
            captured = board.remove_piece(Position(move.to_pos.file, move.from_pos.rank))
        else:
            captured = board.remove_piece(move.to_pos)

        if captured:
            result["captures"].append(captured)

        piece.position = move.to_pos
        piece.has_moved = True

        # Australian pawns promote at their OWN back rank (reversed from standard)
        promo_rank = 0 if piece.color == Color.WHITE else 7
        if piece.type == PieceType.PAWN and piece.position.rank == promo_rank:
            piece.type = move.promotion_to if move.promotion_to else PieceType.QUEEN

        board.place_piece(piece)

        if move.is_castle:
            rank = move.from_pos.rank
            if move.to_pos.file > move.from_pos.file:
                rook_from, rook_to = Position(7, rank), Position(5, rank)
            else:
                rook_from, rook_to = Position(0, rank), Position(3, rank)
            rook = board.remove_piece(rook_from)
            if rook:
                rook.position = rook_to
                rook.has_moved = True
                board.place_piece(rook)

        self.half_move_clock += 1
        self._process_poison(board)
        return result

    def on_opponent_move(self, move: Move, board: ChessBoard, result: Optional[Dict] = None) -> None:
        self.half_move_clock += 1
        current_count = self._count_my_bishops(board)

        if current_count < self._bishop_count:
            # An Australian bishop was just captured — poison the captor
            captor = board.get_piece(move.to_pos)
            if captor and captor.color != self.color:
                cure_rank = (1 if captor.color == Color.WHITE else 6) if captor.type == PieceType.PAWN \
                            else (0 if captor.color == Color.WHITE else 7)
                # 2 turns (4 half-moves) early game; 1 turn (2 half-moves) after full move 20 (40 half-moves)
                duration = 2 if self.half_move_clock > 40 else 4
                self.poisoned.append({
                    "piece": captor,
                    "expiry": self.half_move_clock + duration,
                    "cure_rank": cure_rank,
                })

        self._bishop_count = current_count
        self._process_poison(board)

    def _count_my_bishops(self, board: ChessBoard) -> int:
        return sum(
            1 for row in board.board for p in row
            if p and p.color == self.color and p.type == PieceType.BISHOP
        )

    def _process_poison(self, board: ChessBoard) -> None:
        survivors = []
        for entry in self.poisoned:
            piece, expiry, cure_rank = entry["piece"], entry["expiry"], entry["cure_rank"]

            if board.get_piece(piece.position) is not piece:
                continue  # already removed by other means

            if piece.position.rank == cure_rank:
                continue  # cured — remove from list but keep piece alive

            if self.half_move_clock >= expiry:
                board.remove_piece(piece.position)  # poison kills it
                continue

            survivors.append(entry)

        self.poisoned = survivors


class MexicoRules(CountryRules):
    """MEXICO: Pieces behind own pawns can slide through them; pawns can't promote;
    Mexican pawns on the 4th rank wall block enemy pieces from jumping over."""

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        if piece.type == PieceType.PAWN:
            return board.get_legal_moves(piece)  # back-rank move allowed; promotion blocked in apply_move

        if piece.type in (PieceType.ROOK, PieceType.BISHOP, PieceType.QUEEN):
            return self._slide_through_own_pawns(piece, board)

        return board.get_legal_moves(piece)

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        piece = board.get_piece(move.from_pos)
        promo_rank = 7 if self.color == Color.WHITE else 0
        if piece and piece.type == PieceType.PAWN and move.to_pos.rank == promo_rank:
            # Reach the back rank but stay a pawn — no promotion
            result: Dict = {"captures": []}
            p = board.remove_piece(move.from_pos)
            if not p:
                return result
            captured = board.remove_piece(move.to_pos)
            if captured:
                result["captures"].append(captured)
            p.position = move.to_pos
            p.has_moved = True
            board.place_piece(p)
            return result
        return super().apply_move(move, board)

    def _slide_through_own_pawns(self, piece: Piece, board: ChessBoard) -> List[Move]:
        if piece.type == PieceType.BISHOP:
            directions = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
        elif piece.type == PieceType.ROOK:
            directions = [(0, 1), (0, -1), (1, 0), (-1, 0)]
        else:  # QUEEN
            directions = [(1, 1), (1, -1), (-1, 1), (-1, -1),
                          (0, 1), (0, -1), (1, 0), (-1, 0)]

        moves = []
        for df, dr in directions:
            for i in range(1, 8):
                new_pos = Position(piece.position.file + df * i, piece.position.rank + dr * i)
                if not board.is_valid_position(new_pos):
                    break
                target = board.get_piece(new_pos)
                if target:
                    if target.color == piece.color and target.type == PieceType.PAWN:
                        continue  # transparent — keep sliding past own pawn
                    elif target.color != piece.color:
                        moves.append(Move(piece.position, new_pos, is_capture=True))
                        break
                    else:
                        break  # blocked by own non-pawn piece
                moves.append(Move(piece.position, new_pos))

        return moves

    def veto_opponent_move(self, move: Move, piece: Piece, board: ChessBoard) -> bool:
        # Wall at Mexico's 4th rank: white=rank index 3, black=rank index 4
        wall_rank = 3 if self.color == Color.WHITE else 4
        from_r, to_r = move.from_pos.rank, move.to_pos.rank

        # Only care about moves that actually cross the wall (not land on it)
        if not (min(from_r, to_r) < wall_rank < max(from_r, to_r)):
            return False

        # Block if a Mexican pawn sits on the wall rank in the traversed file range
        file_min = min(move.from_pos.file, move.to_pos.file)
        file_max = max(move.from_pos.file, move.to_pos.file)
        for f in range(file_min, file_max + 1):
            p = board.get_piece(Position(f, wall_rank))
            if p and p.type == PieceType.PAWN and p.color == self.color:
                return True

        return False


class ColombiaRules(CountryRules):
    """COLOMBIA: One pawn is the secret Cartel Boss.
    Boss may move sideways 1 square once per game.
    Boss promotion gives a queen + revives one captured pawn.
    If boss is captured before promoting, all pawn promotion is disabled."""

    def __init__(self, country: Country, color: Optional[Color] = None):
        super().__init__(country, color)
        self.cartel_boss: Optional[Piece] = None
        self.sideways_used: bool = False
        self.cartel_boss_dead: bool = False
        self.cartel_boss_selected: bool = False  # True once the player has designated a boss

    def set_cartel_boss(self, piece: Optional[Piece]) -> None:
        self.cartel_boss = piece
        if piece is not None:
            self.cartel_boss_selected = True

    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        moves = board.get_legal_moves(piece)

        if piece.type != PieceType.PAWN:
            return moves

        # Cartel boss sideways move (once per game)
        if self.cartel_boss is not None and piece is self.cartel_boss and not self.sideways_used:
            for df in [-1, 1]:
                side_pos = Position(piece.position.file + df, piece.position.rank)
                if board.is_valid_position(side_pos):
                    target = board.get_piece(side_pos)
                    if not target:
                        moves.append(Move(piece.position, side_pos))
                    elif target.color != piece.color:
                        moves.append(Move(piece.position, side_pos, is_capture=True))

        return moves

    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        piece = board.get_piece(move.from_pos)
        is_boss = self.cartel_boss is not None and piece is self.cartel_boss
        promo_rank = 7 if self.color == Color.WHITE else 0
        is_sideways = (piece is not None and piece.type == PieceType.PAWN
                       and move.from_pos.rank == move.to_pos.rank)
        is_boss_promoting = is_boss and move.to_pos.rank == promo_rank

        if is_boss and is_sideways:
            self.sideways_used = True

        # Force queen for the boss's promotion (rule mandates it)
        if is_boss_promoting:
            move = Move(move.from_pos, move.to_pos, PieceType.QUEEN,
                        move.is_capture, move.is_en_passant, move.is_castle)

        if self.cartel_boss_dead:
            # Pawns can reach the back rank but stay as pawns — skip base promotion logic
            result: Dict = {"captures": []}
            p = board.remove_piece(move.from_pos)
            if not p:
                return result
            if move.is_en_passant:
                captured = board.remove_piece(Position(move.to_pos.file, move.from_pos.rank))
            else:
                captured = board.remove_piece(move.to_pos)
            if captured:
                result["captures"].append(captured)
            p.position = move.to_pos
            p.has_moved = True
            board.place_piece(p)
            return result

        result = super().apply_move(move, board)

        if is_boss_promoting:
            # Revive one captured pawn: search from starting rank outward toward the centre
            ranks = range(1, 5) if self.color == Color.WHITE else range(6, 2, -1)
            revived = False
            for r in ranks:
                for f in range(8):
                    revive_pos = Position(f, r)
                    if not board.get_piece(revive_pos):
                        new_pawn = Piece(PieceType.PAWN, self.color, revive_pos)
                        board.place_piece(new_pawn)
                        result["revived_pawn"] = revive_pos.to_notation()
                        revived = True
                        break
                if revived:
                    break
            self.cartel_boss = None  # promoted — boss role ends

        return result

    def on_opponent_move(self, move: Move, board: ChessBoard, result: Optional[Dict] = None) -> None:
        if self.cartel_boss is not None:
            at_pos = board.get_piece(self.cartel_boss.position)
            if at_pos is not self.cartel_boss:
                self.cartel_boss_dead = True
                self.cartel_boss = None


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
    Country.AUSTRALIA: AustraliaRules,
    Country.MEXICO: MexicoRules,
    Country.COLOMBIA: ColombiaRules,
}

def get_country_rules(country: Country, color: Optional[Color] = None) -> CountryRules:
    """Factory function to get country rules instance"""
    rules_class = COUNTRY_RULES.get(country, CountryRules)
    return rules_class(country, color)
