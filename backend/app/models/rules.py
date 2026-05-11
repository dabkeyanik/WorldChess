"""
Country-specific chess variant rules and modifiers
"""

from typing import List, Dict, Optional
from .types import Country, PieceType, Color, Move, Piece, Position
from .board import ChessBoard

class CountryRules:
    """Base class for country-specific rules"""
    
    def __init__(self, country: Country):
        self.country = country
    
    def setup_pieces(self, board: ChessBoard) -> None:
        """Modify initial board setup based on country rules"""
        pass
    
    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        """Get legal moves for a piece, modified by country rules"""
        return board.get_legal_moves(piece)
    
    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        """Apply move to board, returns dict with effects (captures, explosions, etc)"""
        result = {"captures": []}
        
        # Standard move execution
        piece = board.remove_piece(move.from_pos)
        captured = board.remove_piece(move.to_pos)
        if piece:
            piece.position = move.to_pos  # Update piece position
            piece.has_moved = True
            board.place_piece(piece)
            if captured:
                result["captures"].append(captured)
        
        return result


class USARules(CountryRules):
    """USA: No Rooks, Pawns can attack without moving"""
    
    def setup_pieces(self, board: ChessBoard) -> None:
        """Remove rooks and replace with something"""
        # Remove rooks for white
        board.remove_piece(Position(0, 0))
        board.remove_piece(Position(7, 0))
        # Remove rooks for black
        board.remove_piece(Position(0, 7))
        board.remove_piece(Position(7, 7))
        # Can replace with knights or other pieces later
    
    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        """USA pawns can attack without moving (stay in place after attacking)"""
        moves = board.get_legal_moves(piece)
        
        if piece.type == PieceType.PAWN:
            # Add attack-in-place moves
            direction = -1 if piece.color == Color.BLACK else 1
            for file_offset in [-1, 1]:
                attack_pos = Position(piece.position.file + file_offset, piece.position.rank + direction)
                if board.is_valid_position(attack_pos):
                    target = board.get_piece(attack_pos)
                    if target and target.color != piece.color:
                        # Add special move that captures but doesn't move pawn
                        moves.append(Move(piece.position, piece.position, is_capture=True))
        
        return moves


class UKRules(CountryRules):
    """UK: No Queen, Pawns can attack directly in front of them"""
    
    def setup_pieces(self, board: ChessBoard) -> None:
        """Remove queens"""
        board.remove_piece(Position(3, 0))  # White queen
        board.remove_piece(Position(3, 7))  # Black queen
    
    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        """UK pawns can attack directly in front"""
        moves = board.get_legal_moves(piece)
        
        if piece.type == PieceType.PAWN:
            direction = -1 if piece.color == Color.BLACK else 1
            # Attack directly in front
            front_pos = Position(piece.position.file, piece.position.rank + direction)
            if board.is_valid_position(front_pos):
                target = board.get_piece(front_pos)
                if target and target.color != piece.color:
                    # Add attack move
                    moves.append(Move(piece.position, front_pos, is_capture=True))
        
        return moves


class FranceRules(CountryRules):
    """FRANCE: Pawns can always perform en passant and in any piece, Queen gets killed 15 moves in"""
    
    def __init__(self, country: Country):
        super().__init__(country)
        self.move_count = 0
        self.queen_killed_at_move = 15
    
    def get_legal_moves(self, piece: Piece, board: ChessBoard) -> List[Move]:
        """France pawns can en passant at any time"""
        moves = board.get_legal_moves(piece)
        
        if piece.type == PieceType.QUEEN and self.move_count >= self.queen_killed_at_move:
            # Queen is killed, no moves available
            return []
        
        # TODO: Implement en passant logic for any pawn position
        
        return moves
    
    def apply_move(self, move: Move, board: ChessBoard) -> Dict:
        """Apply move and track move count"""
        result = super().apply_move(move, board)
        self.move_count += 1
        
        # Check if queen should die
        if self.move_count == self.queen_killed_at_move:
            # Kill the queen
            for piece in board.get_all_pieces(Color.WHITE):
                if piece.type == PieceType.QUEEN:
                    board.remove_piece(piece.position)
            for piece in board.get_all_pieces(Color.BLACK):
                if piece.type == PieceType.QUEEN:
                    board.remove_piece(piece.position)
        
        return result


# Country rules registry
COUNTRY_RULES: Dict[Country, type] = {
    Country.USA: USARules,
    Country.UK: UKRules,
    Country.FRANCE: FranceRules,
}

def get_country_rules(country: Country) -> CountryRules:
    """Factory function to get country rules instance"""
    rules_class = COUNTRY_RULES.get(country, CountryRules)
    return rules_class(country)
