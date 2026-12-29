"""
Base chess board and piece logic
"""

from typing import Dict, List, Optional, Tuple, Set
from .types import Piece, Position, PieceType, Color, Move, Country

class ChessBoard:
    """Represents a standard chess board with pieces"""

    def __init__(self):
        self.board: List[List[Optional[Piece]]] = [[None for _ in range(8)] for _ in range(8)]
        # Square a pawn passed through on a double-move (standard en passant target).
        # Reset to None after every move by the engine.
        self.en_passant_target: Optional[Position] = None
        # Each colour's country rules, set by the game engine, so attacks are
        # counted with the countries' real moves (attackers). None: standard moves.
        self.attack_rules: Optional[Dict] = None
        self._probing = 0
        self.setup_standard_board()
        
    def setup_standard_board(self):
        """Set up the standard chess starting position"""
        # Black pieces
        self.place_piece(Piece(PieceType.ROOK, Color.BLACK, Position(0, 7)))
        self.place_piece(Piece(PieceType.KNIGHT, Color.BLACK, Position(1, 7)))
        self.place_piece(Piece(PieceType.BISHOP, Color.BLACK, Position(2, 7)))
        self.place_piece(Piece(PieceType.QUEEN, Color.BLACK, Position(3, 7)))
        self.place_piece(Piece(PieceType.KING, Color.BLACK, Position(4, 7)))
        self.place_piece(Piece(PieceType.BISHOP, Color.BLACK, Position(5, 7)))
        self.place_piece(Piece(PieceType.KNIGHT, Color.BLACK, Position(6, 7)))
        self.place_piece(Piece(PieceType.ROOK, Color.BLACK, Position(7, 7)))
        
        for file in range(8):
            self.place_piece(Piece(PieceType.PAWN, Color.BLACK, Position(file, 6)))
        
        # White pieces
        for file in range(8):
            self.place_piece(Piece(PieceType.PAWN, Color.WHITE, Position(file, 1)))
        
        self.place_piece(Piece(PieceType.ROOK, Color.WHITE, Position(0, 0)))
        self.place_piece(Piece(PieceType.KNIGHT, Color.WHITE, Position(1, 0)))
        self.place_piece(Piece(PieceType.BISHOP, Color.WHITE, Position(2, 0)))
        self.place_piece(Piece(PieceType.QUEEN, Color.WHITE, Position(3, 0)))
        self.place_piece(Piece(PieceType.KING, Color.WHITE, Position(4, 0)))
        self.place_piece(Piece(PieceType.BISHOP, Color.WHITE, Position(5, 0)))
        self.place_piece(Piece(PieceType.KNIGHT, Color.WHITE, Position(6, 0)))
        self.place_piece(Piece(PieceType.ROOK, Color.WHITE, Position(7, 0)))
    
    def place_piece(self, piece: Piece) -> None:
        """Place a piece on the board"""
        self.board[piece.position.rank][piece.position.file] = piece
    
    def get_piece(self, pos: Position) -> Optional[Piece]:
        """Get piece at position"""
        file, rank = pos.file, pos.rank
        if 0 <= file < 8 and 0 <= rank < 8:
            return self.board[rank][file]
        return None
    
    def remove_piece(self, pos: Position) -> Optional[Piece]:
        """Remove and return piece at position"""
        piece = self.get_piece(pos)
        if piece:
            self.board[pos.rank][pos.file] = None
        return piece
    
    def move_piece(self, from_pos: Position, to_pos: Position) -> None:
        """Move piece from one position to another"""
        piece = self.remove_piece(from_pos)
        if piece:
            piece.position = to_pos
            piece.has_moved = True
            self.place_piece(piece)
    
    @staticmethod
    def is_valid_position(pos: Position) -> bool:
        """Check if position is on the board"""
        return 0 <= pos.file < 8 and 0 <= pos.rank < 8
    
    def find_king(self, color: Color) -> Optional[Piece]:
        """Find the king of given color"""
        king = PieceType.KING
        for rank in self.board:
            for piece in rank:
                if piece is not None and piece.type is king and piece.color is color:
                    return piece
        return None
    
    def get_all_pieces(self, color: Color) -> List[Piece]:
        """Get all pieces of a given color"""
        return [piece for rank in self.board for piece in rank
                if piece is not None and piece.color is color]
    
    def is_attacked(self, pos: Position, by_color: Color) -> bool:
        """Whether ``by_color`` has a piece that could capture on ``pos``."""
        return self.attackers(pos, by_color, 1) > 0

    def attackers(self, pos: Position, by_color: Color, limit: int = 16) -> int:
        """How many of ``by_color``'s pieces could capture on ``pos`` (counting stops at ``limit``).

        With the game's countries known (``attack_rules``), each piece moves as its
        country moves it: a UK king slides, an Australian pawn captures backwards, a
        Mexican rook passes its own pawns, Mexico's wall stops pieces crossing it, and
        so on. An empty square gets a stand-in piece of the other colour so captures
        onto it are generated. Pawn pushes never count; castling is left out while
        counting (it does not capture, and asks this in turn). The defender's capture
        restrictions (two attackers for a USA tank) are not applied: a piece that
        cannot take alone still counts as an attacker.
        """
        rules = getattr(self, "attack_rules", None)
        if not rules:
            count = 0
            for piece in self.get_all_pieces(by_color):
                if self._can_attack(piece, pos) and not (piece.type is PieceType.PAWN and piece.position.file == pos.file):
                    count += 1
                    if count >= limit:
                        break
            return count
        defender_color = Color.BLACK if by_color == Color.WHITE else Color.WHITE
        attacker, defender = rules[by_color], rules[defender_color]
        stand_in = None
        if self.get_piece(pos) is None:
            stand_in = Piece(PieceType.PAWN, defender_color, pos)
            self.place_piece(stand_in)
        self._probing = getattr(self, "_probing", 0) + 1
        try:
            count = 0
            for piece in self.get_all_pieces(by_color):
                if any(m.to_pos == pos and not m.is_en_passant and not defender.veto_opponent_move(m, piece, self)
                       for m in attacker.get_legal_moves(piece, self)):
                    count += 1
                    if count >= limit:
                        break
            return count
        finally:
            self._probing -= 1
            if stand_in is not None:
                self.remove_piece(pos)
    
    def _can_attack(self, piece: Piece, target_pos: Position) -> bool:
        """True when ``piece``'s standard moves include ``target_pos``.

        Answers geometrically instead of generating the piece's move list; it
        must agree exactly with ``get_legal_moves`` (kings without castling,
        to avoid the castling check → is_attacked → castling recursion),
        including that a pawn's forward pushes count.
        """
        tf, tr = target_pos.file, target_pos.rank
        if not (0 <= tf < 8 and 0 <= tr < 8):
            return False
        pf, pr = piece.position.file, piece.position.rank
        df, dr = tf - pf, tr - pr
        if df == 0 and dr == 0:
            return False
        grid = self.board
        target = grid[tr][tf]
        enemy_or_empty = target is None or target.color != piece.color
        kind = piece.type
        if kind is PieceType.PAWN:
            direction = -1 if piece.color == Color.BLACK else 1
            if df == 0:
                if target is not None:
                    return False
                if dr == direction:
                    return True
                start_rank = 6 if piece.color == Color.BLACK else 1
                return (dr == 2 * direction and pr == start_rank
                        and grid[pr + direction][pf] is None)
            if abs(df) == 1 and dr == direction:
                if target is not None and target.color != piece.color:
                    return True
                ep = self.en_passant_target
                return ep is not None and ep.file == tf and ep.rank == tr
            return False
        if kind is PieceType.KNIGHT:
            return enemy_or_empty and {abs(df), abs(dr)} == {1, 2}
        if kind is PieceType.KING:
            return enemy_or_empty and abs(df) <= 1 and abs(dr) <= 1
        straight = df == 0 or dr == 0
        diagonal = abs(df) == abs(dr)
        if kind is PieceType.ROOK:
            if not straight:
                return False
        elif kind is PieceType.BISHOP:
            if not diagonal:
                return False
        elif kind is PieceType.QUEEN:
            if not (straight or diagonal):
                return False
        else:
            return False
        if not enemy_or_empty:
            return False
        step_f = (df > 0) - (df < 0)
        step_r = (dr > 0) - (dr < 0)
        f, r = pf + step_f, pr + step_r
        while f != tf or r != tr:
            if grid[r][f] is not None:
                return False
            f += step_f
            r += step_r
        return True
    
    def get_legal_moves(self, piece: Piece) -> List[Move]:
        """Get all legal moves for a piece"""
        if piece.type == PieceType.PAWN:
            return self._get_pawn_moves(piece)
        elif piece.type == PieceType.KNIGHT:
            return self._get_knight_moves(piece)
        elif piece.type == PieceType.BISHOP:
            return self._get_bishop_moves(piece)
        elif piece.type == PieceType.ROOK:
            return self._get_rook_moves(piece)
        elif piece.type == PieceType.QUEEN:
            return self._get_queen_moves(piece)
        elif piece.type == PieceType.KING:
            return self._get_king_moves(piece)
        return []
    
    def _get_pawn_moves(self, piece: Piece) -> List[Move]:
        """Get legal pawn moves"""
        moves = []
        grid = self.board
        color = piece.color
        origin = piece.position
        pf, pr = origin.file, origin.rank
        direction = -1 if color == Color.BLACK else 1
        start_rank = 6 if color == Color.BLACK else 1
        ahead = pr + direction

        # Forward move
        if 0 <= ahead < 8 and 0 <= pf < 8 and grid[ahead][pf] is None:
            moves.append(Move(origin, Position(pf, ahead)))

            # Double move from start
            if pr == start_rank:
                double = pr + 2 * direction
                if not 0 <= double < 8 or grid[double][pf] is None:
                    moves.append(Move(origin, Position(pf, double)))

        # Diagonal captures
        if 0 <= ahead < 8:
            for file in (pf - 1, pf + 1):
                if 0 <= file < 8:
                    target = grid[ahead][file]
                    if target is not None and target.color != color:
                        moves.append(Move(origin, Position(file, ahead), is_capture=True))

        # Standard en passant (opponent pawn made a double-move last turn)
        ep = self.en_passant_target
        if ep is not None and ep.rank == ahead and abs(ep.file - pf) == 1:
            moves.append(Move(origin, ep, is_capture=True, is_en_passant=True))

        return moves
    
    _KNIGHT_OFFSETS = ((-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1))
    _KING_OFFSETS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
    _STRAIGHT = ((0, 1), (0, -1), (1, 0), (-1, 0))
    _DIAGONAL = ((1, 1), (1, -1), (-1, 1), (-1, -1))

    def _step_moves(self, piece: Piece, offsets) -> List[Move]:
        """One-step moves to empty or enemy squares, in ``offsets`` order."""
        moves = []
        grid = self.board
        color = piece.color
        origin = piece.position
        pf, pr = origin.file, origin.rank
        for df, dr in offsets:
            f, r = pf + df, pr + dr
            if 0 <= f < 8 and 0 <= r < 8:
                target = grid[r][f]
                if target is None:
                    moves.append(Move(origin, Position(f, r), is_capture=False))
                elif target.color != color:
                    moves.append(Move(origin, Position(f, r), is_capture=True))
        return moves

    def _slide_moves(self, piece: Piece, directions) -> List[Move]:
        """Sliding moves until blocked, capturing an enemy blocker."""
        moves = []
        grid = self.board
        color = piece.color
        origin = piece.position
        pf, pr = origin.file, origin.rank
        for df, dr in directions:
            f, r = pf + df, pr + dr
            while 0 <= f < 8 and 0 <= r < 8:
                target = grid[r][f]
                if target is not None:
                    if target.color != color:
                        moves.append(Move(origin, Position(f, r), is_capture=True))
                    break
                moves.append(Move(origin, Position(f, r)))
                f += df
                r += dr
        return moves

    def _get_knight_moves(self, piece: Piece) -> List[Move]:
        """Get legal knight moves"""
        return self._step_moves(piece, self._KNIGHT_OFFSETS)
    
    def _get_bishop_moves(self, piece: Piece) -> List[Move]:
        """Get legal bishop moves"""
        return self._get_diagonal_moves(piece)
    
    def _get_rook_moves(self, piece: Piece) -> List[Move]:
        """Get legal rook moves"""
        return self._get_straight_moves(piece)
    
    def _get_queen_moves(self, piece: Piece) -> List[Move]:
        """Get legal queen moves (rook + bishop)"""
        moves = self._get_straight_moves(piece) + self._get_diagonal_moves(piece)
        return moves
    
    def _get_king_moves(self, piece: Piece, check_castling: bool = True) -> List[Move]:
        """Get legal king moves, optionally including castling."""
        moves = self._step_moves(piece, self._KING_OFFSETS)

        if not check_castling or piece.has_moved or getattr(self, "_probing", 0):
            return moves

        rank = piece.position.rank
        opponent = Color.BLACK if piece.color == Color.WHITE else Color.WHITE

        # King-side castling
        h_rook = self.get_piece(Position(7, rank))
        if (h_rook and h_rook.type == PieceType.ROOK and
                h_rook.color == piece.color and not h_rook.has_moved and
                not self.get_piece(Position(5, rank)) and
                not self.get_piece(Position(6, rank)) and
                not self.is_attacked(Position(4, rank), opponent) and
                not self.is_attacked(Position(5, rank), opponent) and
                not self.is_attacked(Position(6, rank), opponent)):
            moves.append(Move(piece.position, Position(6, rank), is_castle=True))

        # Queen-side castling
        a_rook = self.get_piece(Position(0, rank))
        if (a_rook and a_rook.type == PieceType.ROOK and
                a_rook.color == piece.color and not a_rook.has_moved and
                not self.get_piece(Position(1, rank)) and
                not self.get_piece(Position(2, rank)) and
                not self.get_piece(Position(3, rank)) and
                not self.is_attacked(Position(4, rank), opponent) and
                not self.is_attacked(Position(3, rank), opponent) and
                not self.is_attacked(Position(2, rank), opponent)):
            moves.append(Move(piece.position, Position(2, rank), is_castle=True))

        return moves
    
    def _get_straight_moves(self, piece: Piece) -> List[Move]:
        """Get moves in straight lines (rook/queen)"""
        return self._slide_moves(piece, self._STRAIGHT)
    
    def _get_diagonal_moves(self, piece: Piece) -> List[Move]:
        """Get moves on diagonals (bishop/queen)"""
        return self._slide_moves(piece, self._DIAGONAL)
