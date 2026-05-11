"""
Base chess board and piece logic
"""

from typing import List, Optional, Tuple, Set
from .types import Piece, Position, PieceType, Color, Move, Country

class ChessBoard:
    """Represents a standard chess board with pieces"""
    
    def __init__(self):
        """Initialize a standard chess board"""
        self.board: List[List[Optional[Piece]]] = [[None for _ in range(8)] for _ in range(8)]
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
        if not self.is_valid_position(pos):
            return None
        return self.board[pos.rank][pos.file]
    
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
        for rank in self.board:
            for piece in rank:
                if piece and piece.type == PieceType.KING and piece.color == color:
                    return piece
        return None
    
    def get_all_pieces(self, color: Color) -> List[Piece]:
        """Get all pieces of a given color"""
        pieces = []
        for rank in self.board:
            for piece in rank:
                if piece and piece.color == color:
                    pieces.append(piece)
        return pieces
    
    def is_attacked(self, pos: Position, by_color: Color) -> bool:
        """Check if position is attacked by given color"""
        attacking_pieces = self.get_all_pieces(by_color)
        for piece in attacking_pieces:
            if self._can_attack(piece, pos):
                return True
        return False
    
    def _can_attack(self, piece: Piece, target_pos: Position) -> bool:
        """Check if piece can attack target position"""
        # This is simplified; actual implementation would check move legality
        moves = self.get_legal_moves(piece)
        return any(move.to_pos.file == target_pos.file and 
                  move.to_pos.rank == target_pos.rank for move in moves)
    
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
        direction = -1 if piece.color == Color.BLACK else 1
        start_rank = 6 if piece.color == Color.BLACK else 1
        
        # Forward move
        forward_pos = Position(piece.position.file, piece.position.rank + direction)
        if self.is_valid_position(forward_pos) and not self.get_piece(forward_pos):
            moves.append(Move(piece.position, forward_pos))
            
            # Double move from start
            if piece.position.rank == start_rank:
                double_pos = Position(piece.position.file, piece.position.rank + 2 * direction)
                if not self.get_piece(double_pos):
                    moves.append(Move(piece.position, double_pos))
        
        # Captures
        for file_offset in [-1, 1]:
            capture_pos = Position(piece.position.file + file_offset, piece.position.rank + direction)
            if self.is_valid_position(capture_pos):
                target = self.get_piece(capture_pos)
                if target and target.color != piece.color:
                    moves.append(Move(piece.position, capture_pos, is_capture=True))
        
        return moves
    
    def _get_knight_moves(self, piece: Piece) -> List[Move]:
        """Get legal knight moves"""
        moves = []
        knight_moves = [
            (-2, -1), (-2, 1), (-1, -2), (-1, 2),
            (1, -2), (1, 2), (2, -1), (2, 1)
        ]
        
        for df, dr in knight_moves:
            new_pos = Position(piece.position.file + df, piece.position.rank + dr)
            if self.is_valid_position(new_pos):
                target = self.get_piece(new_pos)
                if not target or target.color != piece.color:
                    moves.append(Move(piece.position, new_pos, is_capture=target is not None))
        
        return moves
    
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
    
    def _get_king_moves(self, piece: Piece) -> List[Move]:
        """Get legal king moves"""
        moves = []
        for df in [-1, 0, 1]:
            for dr in [-1, 0, 1]:
                if df == 0 and dr == 0:
                    continue
                new_pos = Position(piece.position.file + df, piece.position.rank + dr)
                if self.is_valid_position(new_pos):
                    target = self.get_piece(new_pos)
                    if not target or target.color != piece.color:
                        moves.append(Move(piece.position, new_pos, is_capture=target is not None))
        return moves
    
    def _get_straight_moves(self, piece: Piece) -> List[Move]:
        """Get moves in straight lines (rook/queen)"""
        moves = []
        directions = [(0, 1), (0, -1), (1, 0), (-1, 0)]
        
        for df, dr in directions:
            for i in range(1, 8):
                new_pos = Position(piece.position.file + df * i, piece.position.rank + dr * i)
                if not self.is_valid_position(new_pos):
                    break
                target = self.get_piece(new_pos)
                if target:
                    if target.color != piece.color:
                        moves.append(Move(piece.position, new_pos, is_capture=True))
                    break
                moves.append(Move(piece.position, new_pos))
        
        return moves
    
    def _get_diagonal_moves(self, piece: Piece) -> List[Move]:
        """Get moves on diagonals (bishop/queen)"""
        moves = []
        directions = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
        
        for df, dr in directions:
            for i in range(1, 8):
                new_pos = Position(piece.position.file + df * i, piece.position.rank + dr * i)
                if not self.is_valid_position(new_pos):
                    break
                target = self.get_piece(new_pos)
                if target:
                    if target.color != piece.color:
                        moves.append(Move(piece.position, new_pos, is_capture=True))
                    break
                moves.append(Move(piece.position, new_pos))
        
        return moves
