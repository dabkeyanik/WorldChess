"""
Game engine that manages game state and validates moves
"""

import time
from typing import List, Optional, Tuple, Dict
from .types import Country, Color, Move, Piece, Position, PieceType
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
        self.white_rules = get_country_rules(white_country, Color.WHITE)
        self.black_rules = get_country_rules(black_country, Color.BLACK)

        # Apply country-specific setup
        self.white_rules.setup_pieces(self.board)
        self.black_rules.setup_pieces(self.board)

        self.current_player = Color.WHITE
        self.move_history: List[Tuple[Move, Dict]] = []
        self.move_log: List[Dict] = []  # {notation, pieces, move_number, player}
        self._initial_snapshot = self._get_pieces_snapshot()
        self.game_over = False
        self.winner: Optional[Color] = None
        self.white_time: float = 900.0   # 15 minutes in seconds
        self.black_time: float = 900.0
        self.turn_start: float = time.time()

    def __getstate__(self) -> Dict:
        """Pickle: bake in elapsed time so the clock survives a restart."""
        d = self.__dict__.copy()
        if not self.game_over:
            elapsed = time.time() - self.turn_start
            if self.current_player == Color.WHITE:
                d['white_time'] = max(0.0, self.white_time - elapsed)
            else:
                d['black_time'] = max(0.0, self.black_time - elapsed)
        d.pop('turn_start', None)
        return d

    def __setstate__(self, state: Dict) -> None:
        self.__dict__.update(state)
        self.turn_start = time.time()

    def _get_pieces_snapshot(self) -> List[Dict]:
        pieces = []
        for rank in self.board.board:
            for piece in rank:
                if piece:
                    pieces.append({
                        "type": piece.type.value,
                        "color": piece.color.value,
                        "position": piece.position.to_notation(),
                        "has_moved": piece.has_moved,
                    })
        return pieces

    def _compute_san(self, move: Move, piece: Piece) -> str:
        """
        Compute Standard Algebraic Notation for a move.
        Must be called BEFORE apply_move so the board reflects the pre-move state.
        """
        PROMO = {PieceType.QUEEN: 'Q', PieceType.ROOK: 'R',
                 PieceType.BISHOP: 'B', PieceType.KNIGHT: 'N'}
        LETTER = {PieceType.ROOK: 'R', PieceType.KNIGHT: 'N',
                  PieceType.BISHOP: 'B', PieceType.QUEEN: 'Q', PieceType.KING: 'K'}

        if move.is_castle:
            return 'O-O' if move.to_pos.file > move.from_pos.file else 'O-O-O'

        dest = move.to_pos.to_notation()
        is_cap = move.is_capture or move.is_en_passant

        if piece.type == PieceType.PAWN:
            if is_cap:
                san = f"{chr(ord('a') + move.from_pos.file)}x{dest}"
            else:
                san = dest
            if move.promotion_to:
                san += f"={PROMO.get(move.promotion_to, '?')}"
            return san

        # Non-pawn: find other same-type/color pieces that could also reach dest
        rules = self.white_rules if piece.color == Color.WHITE else self.black_rules
        rivals = []
        for rank_row in self.board.board:
            for other in rank_row:
                if (other and other is not piece
                        and other.type == piece.type and other.color == piece.color):
                    other_moves = rules.get_legal_moves(other, self.board)
                    if any(m.to_pos == move.to_pos for m in other_moves):
                        rivals.append(other)

        disambig = ''
        if rivals:
            if all(r.position.file != move.from_pos.file for r in rivals):
                disambig = chr(ord('a') + move.from_pos.file)
            elif all(r.position.rank != move.from_pos.rank for r in rivals):
                disambig = str(move.from_pos.rank + 1)
            else:
                disambig = move.from_pos.to_notation()

        san = LETTER[piece.type] + disambig
        if is_cap:
            san += 'x'
        san += dest
        return san
    
    def get_effective_legal_moves(self, piece: Piece) -> List[Move]:
        """All legal moves for a piece after every defensive filter (wall, 2-attacker rule, etc.)."""
        rules = self.white_rules if piece.color == Color.WHITE else self.black_rules
        defending = self.black_rules if piece.color == Color.WHITE else self.white_rules
        result = []
        for m in rules.get_legal_moves(piece, self.board):
            target = self.board.get_piece(m.to_pos)
            if target and not defending.allows_capture_at(m.to_pos, self.board):
                continue
            if defending.veto_opponent_move(m, piece, self.board):
                continue
            result.append(m)
        return result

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

        if not any(m.from_pos == move.from_pos and m.to_pos == move.to_pos
                   for m in legal_moves):
            return False

        # Let the defending country veto captures (e.g. India's 2-attacker rule)
        target = self.board.get_piece(move.to_pos)
        if target:
            defending_rules = (self.black_rules if self.current_player == Color.WHITE
                               else self.white_rules)
            if not defending_rules.allows_capture_at(move.to_pos, self.board):
                return False

        return True
    
    def make_move(self, move: Move) -> bool:
        """Make a move and return success status"""
        if self.game_over:
            return False
        
        piece = self.board.get_piece(move.from_pos)
        if not piece or piece.color != self.current_player:
            return False

        move_num = len(self.move_history) + 1
        player_str = self.current_player.value

        rules = self.get_current_player_rules()
        effective_moves = self.get_effective_legal_moves(piece)

        matched = next(
            (m for m in effective_moves if m.from_pos == move.from_pos and m.to_pos == move.to_pos),
            None
        )

        if matched is None:
            return False

        # Preserve client's promotion choice, use server flags for everything else
        if move.promotion_to:
            matched = Move(matched.from_pos, matched.to_pos, move.promotion_to,
                           matched.is_capture, matched.is_en_passant, matched.is_castle)

        # Compute SAN before applying — board must still be in pre-move state
        san = self._compute_san(matched, piece)

        result = rules.apply_move(matched, self.board)

        # Update standard en passant target (cleared every turn; set only on double pawn moves)
        self.board.en_passant_target = None
        moved_piece = self.board.get_piece(matched.to_pos)
        if (moved_piece and moved_piece.type == PieceType.PAWN and
                matched.to_pos.file == matched.from_pos.file and
                abs(matched.to_pos.rank - matched.from_pos.rank) == 2):
            ep_rank = (matched.from_pos.rank + matched.to_pos.rank) // 2
            self.board.en_passant_target = Position(matched.to_pos.file, ep_rank)

        # Notify the opponent's rules about this move (e.g. France en passant tracking)
        opponent_rules = self.black_rules if self.current_player == Color.WHITE else self.white_rules
        opponent_rules.on_opponent_move(matched, self.board, result)

        # Check win condition (king captured, not checkmate)
        opponent_color = Color.BLACK if self.current_player == Color.WHITE else Color.WHITE
        own_king = rules.find_royal_piece(self.board)
        opponent_king = opponent_rules.find_royal_piece(self.board)

        # Record move before any early return
        self.move_history.append((matched, result))
        self.move_log.append({
            "notation": san,
            "pieces": self._get_pieces_snapshot(),
            "move_number": move_num,
            "player": player_str,
        })

        mover = self.current_player  # capture before any switch

        if opponent_king is None:
            self.game_over = True
            self.winner = self.current_player
        elif own_king is None:
            self.game_over = True
            self.winner = opponent_color
        else:
            self.current_player = opponent_color

        # Deduct clock for the player who just moved
        elapsed = time.time() - self.turn_start
        if mover == Color.WHITE:
            self.white_time = max(0.0, self.white_time - elapsed)
            if self.white_time == 0.0 and not self.game_over:
                self.game_over = True
                self.winner = Color.BLACK
        else:
            self.black_time = max(0.0, self.black_time - elapsed)
            if self.black_time == 0.0 and not self.game_over:
                self.game_over = True
                self.winner = Color.WHITE
        self.turn_start = time.time()

        return True
    
    def get_game_state(self) -> Dict:
        """Get current game state as dict"""
        # Timeout detection: check on every poll so the frontend sees it promptly
        if not self.game_over:
            elapsed = time.time() - self.turn_start
            if self.current_player == Color.WHITE and self.white_time - elapsed <= 0:
                self.white_time = 0.0
                self.game_over = True
                self.winner = Color.BLACK
            elif self.current_player == Color.BLACK and self.black_time - elapsed <= 0:
                self.black_time = 0.0
                self.game_over = True
                self.winner = Color.WHITE

        # Compute live remaining times (subtract elapsed for the active player)
        if not self.game_over:
            elapsed = time.time() - self.turn_start
            if self.current_player == Color.WHITE:
                white_time = max(0.0, self.white_time - elapsed)
                black_time = self.black_time
            else:
                white_time = self.white_time
                black_time = max(0.0, self.black_time - elapsed)
        else:
            white_time = self.white_time
            black_time = self.black_time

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
        
        # Build move history: entry 0 = initial position, entries 1..n = after each move
        history = [{"notation": None, "pieces": self._initial_snapshot,
                    "move_number": 0, "player": None}] + self.move_log

        state: Dict = {
            "white_country": self.white_country.value,
            "black_country": self.black_country.value,
            "pieces": pieces,
            "current_player": self.current_player.value,
            "move_count": len(self.move_history),
            "game_over": self.game_over,
            "winner": self.winner.value if self.winner else None,
            "white_gulag": None,
            "black_gulag": None,
            "white_gulag_type": None,
            "black_gulag_type": None,
            "white_cartel_boss": None,
            "black_cartel_boss": None,
            "white_cartel_boss_dead": False,
            "black_cartel_boss_dead": False,
            "white_cartel_boss_selected": True,
            "black_cartel_boss_selected": True,
            "white_cartel_boss_target": None,
            "black_cartel_boss_target": None,
            "move_history": history,
            "white_time": round(white_time, 1),
            "black_time": round(black_time, 1),
        }

        # Expose gulag info for Russia players
        for rules, pos_key, type_key in (
            (self.white_rules, "white_gulag", "white_gulag_type"),
            (self.black_rules, "black_gulag", "black_gulag_type"),
        ):
            if hasattr(rules, "gulag_piece") and rules.gulag_piece:
                state[pos_key] = rules.gulag_piece.position.to_notation()
                state[type_key] = rules.gulag_piece.type.value

        # Expose cartel boss info for Colombia players
        for rules, boss_key, dead_key, sel_key, target_key in (
            (self.white_rules, "white_cartel_boss", "white_cartel_boss_dead",
             "white_cartel_boss_selected", "white_cartel_boss_target"),
            (self.black_rules, "black_cartel_boss", "black_cartel_boss_dead",
             "black_cartel_boss_selected", "black_cartel_boss_target"),
        ):
            if hasattr(rules, "cartel_boss"):
                if rules.cartel_boss:
                    state[boss_key] = rules.cartel_boss.position.to_notation()
                state[dead_key] = rules.cartel_boss_dead
                state[sel_key] = rules.cartel_boss_selected
                if hasattr(rules, "target_square") and rules.target_square:
                    state[target_key] = rules.target_square.to_notation()

        # Expose poisoned piece positions (Australia mechanic)
        poisoned: list = []
        for rules in (self.white_rules, self.black_rules):
            if hasattr(rules, "poisoned"):
                for entry in rules.poisoned:
                    poisoned.append(entry["piece"].position.to_notation())
        state["poisoned_squares"] = poisoned

        return state
