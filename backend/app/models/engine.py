"""
Game engine that manages game state and validates moves
"""

from typing import List, Optional, Tuple, Dict
from .types import Country, Color, Move, Piece, Position
from .board import ChessBoard
from .rules import get_country_rules, CountryRules

class GameEngine:
    """Main game engine managing a world chess game"""
    
    def __init__(self, white_country: Country, black_country: Country):
        """Initialize game with two countries"""
        if white_country == black_country:
            raise ValueError("Both players cannot be the same country")
        
        self.white_country = white_country
        self.black_country = black_country
        
        self.board = ChessBoard()
        self.white_rules = get_country_rules(white_country)
        self.black_rules = get_country_rules(black_country)
        
        # Apply country-specific setup
        self.white_rules.setup_pieces(self.board)
        self.black_rules.setup_pieces(self.board)
        
        self.current_player = Color.WHITE
        self.move_history: List[Tuple[Move, Dict]] = []
        self.game_over = False
        self.winner: Optional[Color] = None
    
    def get_current_player_rules(self) -> CountryRules:
        """Get rules for current player's country"""
        return self.white_rules if self.current_player == Color.WHITE else self.black_rules
    
    def get_legal_moves_for_player(self, color: Color) -> List[Tuple[Piece, List[Move]]]:
        """Get all legal moves for a player"""
        pieces = self.board.get_all_pieces(color)
        moves = []
        
        for piece in pieces:
            rules = self.white_rules if color == Color.WHITE else self.black_rules
            piece_moves = rules.get_legal_moves(piece, self.board)
            if piece_moves:
                moves.append((piece, piece_moves))
        
        return moves
    
    def is_move_legal(self, piece: Piece, move: Move) -> bool:
        """Check if a move is legal"""
        rules = self.get_current_player_rules()
        legal_moves = rules.get_legal_moves(piece, self.board)
        
        return any(m.from_pos == move.from_pos and m.to_pos == move.to_pos 
                  for m in legal_moves)
    
    def make_move(self, move: Move) -> bool:
        """Make a move and return success status"""
        if self.game_over:
            return False
        
        piece = self.board.get_piece(move.from_pos)
        if not piece or piece.color != self.current_player:
            return False
        
        if not self.is_move_legal(piece, move):
            return False
        
        # Apply move using country rules
        rules = self.get_current_player_rules()
        result = rules.apply_move(move, self.board)
        
        # Check win condition (king captured, not checkmate)
        opponent_color = Color.BLACK if self.current_player == Color.WHITE else Color.WHITE
        opponent_king = self.board.find_king(opponent_color)
        
        if opponent_king is None:
            self.game_over = True
            self.winner = self.current_player
            return True
        
        # Record move
        self.move_history.append((move, result))
        
        # Switch player
        self.current_player = opponent_color
        
        return True
    
    def get_game_state(self) -> Dict:
        """Get current game state as dict"""
        pieces = []
        for rank in self.board.board:
            for piece in rank:
                if piece:
                    pieces.append({
                        "type": piece.type.value,
                        "color": piece.color.value,
                        "position": piece.position.to_notation(),
                        "has_moved": piece.has_moved
                    })
        
        return {
            "white_country": self.white_country.value,
            "black_country": self.black_country.value,
            "pieces": pieces,
            "current_player": self.current_player.value,
            "move_count": len(self.move_history),
            "game_over": self.game_over,
            "winner": self.winner.value if self.winner else None
        }
