"""
Game engine that manages game state and validates moves
"""

import json
import time
from typing import List, Optional, Tuple, Dict
from .types import Country, Color, Move, Piece, Position, PieceType
from .board import ChessBoard
from .rules import get_country_rules, CountryRules

class GameEngine:
    """Main game engine managing a world chess game"""

    def __init__(self, white_country: Country, black_country: Country,
                 initial_time_seconds: int = 900, increment_seconds: int = 0):
        """Initialize game with two countries"""
        if white_country == black_country:
            raise ValueError("Both players cannot be the same country")

        self.white_country = white_country
        self.black_country = black_country

        self.board = ChessBoard()
        self.white_rules = get_country_rules(white_country, Color.WHITE)
        self.black_rules = get_country_rules(black_country, Color.BLACK)

        self.board.attack_rules = {Color.WHITE: self.white_rules, Color.BLACK: self.black_rules}

        # Apply country-specific setup
        self.white_rules.setup_pieces(self.board)
        self.black_rules.setup_pieces(self.board)

        self.current_player = Color.WHITE
        self.move_history: List[Tuple[Move, Dict]] = []
        self.move_log: List[Dict] = []  # {notation, pieces, move_number, player}
        self._initial_snapshot = self._get_pieces_snapshot()
        self.game_over = False
        self.winner: Optional[Color] = None
        self.termination_reason: Optional[str] = None
        self.initial_time_seconds = int(initial_time_seconds)
        self.increment_seconds = int(increment_seconds)
        self.white_time: float = float(initial_time_seconds)
        self.black_time: float = float(initial_time_seconds)
        self.turn_start: float = time.time()
        # Bot games have no clock: nobody loses on time and clocks never run.
        self.untimed: bool = False
        self.position_counts: Dict[str, int] = {}
        self.position_counts[self._repetition_key()] = 1
        # Colombia's hidden setup, kept so replays (review, analysis) rebuild it:
        # each Colombia side's target square at the start, and every El Dorado piece
        # choice with the number of moves played when it was made. None for a
        # game saved before this was kept: replays then infer it.
        self.cartel_setup: Optional[Dict[str, Dict]] = {
            rules.color.value: {"target": self._position_data(rules.target_square), "boss": []}
            for rules in (self.white_rules, self.black_rules) if hasattr(rules, "cartel_boss")
        }

    def choose_cartel_boss(self, color: Color, piece: Piece) -> None:
        """Designate a Colombia side's El Dorado piece, and record the choice for replays."""
        rules = self.white_rules if color == Color.WHITE else self.black_rules
        setup = getattr(self, "cartel_setup", None)
        if setup is not None:
            setup.setdefault(color.value, {"target": None, "boss": []})["boss"].append(
                {"ply": len(self.move_history), "square": piece.position.to_notation()})
        rules.set_cartel_boss(piece)

    def apply_cartel_choices(self, ply: int) -> bool:
        """On a replay after ``ply`` moves: designate the El Dorado piece the game chose then."""
        changed = False
        for rules in (self.white_rules, self.black_rules):
            if not hasattr(rules, "cartel_boss"):
                continue
            for choice in ((getattr(self, "cartel_setup", None) or {}).get(rules.color.value) or {}).get("boss", []):
                if choice["ply"] != ply:
                    continue
                piece = self.board.get_piece(Position.from_notation(choice["square"]))
                if piece and piece.color == rules.color and piece.type not in (PieceType.QUEEN, PieceType.KING):
                    rules.set_cartel_boss(piece)
                    changed = True
        return changed

    def _infer_cartel_setup(self) -> Dict[str, Dict]:
        """Colombia's setup for a game saved before it was recorded, as far as it can be known.

        The target is the saved one while it stands; once reached, the move that
        turned El Dorado into a queen shows it. The Boss is followed back to where
        it stood before its side's first move, which is when the game asks for it.
        A Boss that was captured cannot be found.
        """
        setup: Dict[str, Dict] = {}
        moves = [move for move, _ in self.move_history]
        log = self.move_log
        for rules in (self.white_rules, self.black_rules):
            if not hasattr(rules, "cartel_boss"):
                continue
            color = rules.color
            target = rules.target_square.to_notation() if rules.target_square else None
            boss_square, boss_ply = None, len(moves)
            if rules.cartel_boss is not None:
                boss_square = rules.cartel_boss.position.to_notation()
            elif target is None:
                previous = self._initial_snapshot
                for i, entry in enumerate(log[:len(moves)]):
                    before = {p["position"]: p for p in previous}
                    after = {p["position"]: p for p in entry.get("pieces", [])}
                    mover = before.get(entry.get("from"))
                    landed = after.get(entry.get("to"))
                    if (mover and mover["color"] == color.value
                            and mover["type"] not in (PieceType.QUEEN.value, PieceType.PAWN.value)
                            and landed and landed["type"] == PieceType.QUEEN.value):
                        target, boss_square, boss_ply = entry["to"], entry["from"], i
                        break
                    previous = entry.get("pieces", [])
            choices = []
            if boss_square:
                origin = self._trace_back(boss_square, boss_ply)
                first = 0 if color == Color.WHITE else 1
                if origin:
                    choices.append({"ply": min(first, len(moves)), "square": origin})
            setup[color.value] = {"target": target, "boss": choices}
        return setup

    def _trace_back(self, square: str, ply: int) -> Optional[str]:
        """Where the piece standing on ``square`` after ``ply`` moves started the game."""
        replay = self.fresh_replay(cartel=False)
        replay.untimed = True
        origins = {id(p): p.position.to_notation()
                   for color in (Color.WHITE, Color.BLACK) for p in replay.board.get_all_pieces(color)}
        for move, _ in self.move_history[:ply]:
            if not replay.make_move(Move(move.from_pos, move.to_pos, move.promotion_to)):
                return None
        piece = replay.board.get_piece(Position.from_notation(square))
        return origins.get(id(piece)) if piece else None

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
        self.board.attack_rules = {Color.WHITE: self.white_rules, Color.BLACK: self.black_rules}
        self.board._probing = 0
        if not hasattr(self, "termination_reason"):
            self.termination_reason = None
        if not hasattr(self, "initial_time_seconds"):
            self.initial_time_seconds = 900
        if not hasattr(self, "increment_seconds"):
            self.increment_seconds = 0
        if not hasattr(self, "untimed"):
            self.untimed = False
        if not hasattr(self, "position_counts"):
            self.position_counts = {}
            self.position_counts[self._repetition_key()] = 1
        self.turn_start = time.time()

    @staticmethod
    def _position_data(pos: Optional[Position]):
        return pos.to_notation() if pos else None

    @staticmethod
    def _move_data(move: Move) -> Dict:
        return {
            "from": move.from_pos.to_notation(), "to": move.to_pos.to_notation(),
            "promotion": move.promotion_to.value if move.promotion_to else None,
            "capture": move.is_capture, "en_passant": move.is_en_passant,
            "castle": move.is_castle, "explosion": move.is_explosion,
        }

    @staticmethod
    def _move_from_data(data: Dict) -> Move:
        return Move(
            Position.from_notation(data["from"]), Position.from_notation(data["to"]),
            promotion_to=PieceType(data["promotion"]) if data.get("promotion") else None,
            is_capture=bool(data.get("capture")),
            is_en_passant=bool(data.get("en_passant")),
            is_castle=bool(data.get("castle")),
            is_explosion=bool(data.get("explosion")),
        )

    def _rules_persistence(self, rules: CountryRules) -> Dict:
        data: Dict = {}
        for name in ("move_count", "queen_killed_at_move", "queen_removed",
                     "_nesting_index", "_nesting_started", "_bishop_count",
                     "half_move_clock", "cartel_boss_dead", "cartel_boss_selected"):
            if hasattr(rules, name):
                data[name] = getattr(rules, name)
        if hasattr(rules, "target_square"):
            data["target_square"] = self._position_data(rules.target_square)
        if hasattr(rules, "cartel_boss"):
            data["cartel_boss"] = self._position_data(
                rules.cartel_boss.position if rules.cartel_boss else None
            )
        if hasattr(rules, "poisoned"):
            data["poisoned"] = [
                {"position": e["piece"].position.to_notation(),
                 "expiry": e["expiry"], "cure_rank": e["cure_rank"],
                 "left_home": e.get("left_home", True)}
                for e in rules.poisoned
                if self.board.get_piece(e["piece"].position) is e["piece"]
            ]
        return data

    def _repetition_key(self) -> str:
        """Return the complete variant position identity used for threefold repetition."""
        pieces = sorted(
            (p.color.value, p.type.value, p.position.to_notation(), bool(p.has_moved))
            for p in self.board.get_all_pieces(Color.WHITE) + self.board.get_all_pieces(Color.BLACK)
        )
        rule_states = []
        for rules in (self.white_rules, self.black_rules):
            state = self._rules_persistence(rules)
            # Absolute clocks are not position state; only their remaining
            # effect windows matter. France's counter stops mattering once the
            # original queen-removal event has happened.
            half_clock = state.pop("half_move_clock", None)
            if "poisoned" in state and half_clock is not None:
                for entry in state["poisoned"]:
                    entry["expiry"] = max(0, entry["expiry"] - half_clock)
            if state.get("queen_removed"):
                state.pop("move_count", None)
            elif "move_count" in state and "queen_killed_at_move" in state:
                state["moves_until_queen_removal"] = max(
                    0, state["queen_killed_at_move"] - state.pop("move_count")
                )
            rule_states.append(state)
        return json.dumps({
            "pieces": pieces,
            "turn": self.current_player.value,
            "en_passant": self._position_data(self.board.en_passant_target),
            "rules": rule_states,
        }, sort_keys=True, separators=(",", ":"))

    def to_persistence_dict(self) -> Dict:
        """Versioned, JSON-safe engine state; never contains executable data."""
        pieces = []
        for piece in self.board.get_all_pieces(Color.WHITE) + self.board.get_all_pieces(Color.BLACK):
            pieces.append({
                "type": piece.type.value, "color": piece.color.value,
                "position": piece.position.to_notation(), "has_moved": piece.has_moved,
                "id": piece.id,
            })
        return {
            "version": 2,
            "white_country": self.white_country.value,
            "black_country": self.black_country.value,
            "pieces": pieces,
            "en_passant_target": self._position_data(self.board.en_passant_target),
            "current_player": self.current_player.value,
            "moves": [self._move_data(move) for move, _ in self.move_history],
            "move_log": self.move_log,
            "initial_snapshot": self._initial_snapshot,
            "game_over": self.game_over,
            "winner": self.winner.value if self.winner else None,
            "termination_reason": self.termination_reason,
            # Persist the base clocks and absolute start of the current turn.
            # Baking a remaining-time snapshot and resetting turn_start on load
            # allowed every reload to restart the active player's clock.
            "white_time": max(0.0, self.white_time),
            "black_time": max(0.0, self.black_time),
            "turn_start": self.turn_start,
            "initial_time_seconds": self.initial_time_seconds,
            "increment_seconds": self.increment_seconds,
            "untimed": self.untimed,
            "position_counts": self.position_counts,
            "white_rules": self._rules_persistence(self.white_rules),
            "black_rules": self._rules_persistence(self.black_rules),
            "cartel_setup": getattr(self, "cartel_setup", None),
        }

    @classmethod
    def from_persistence_dict(cls, data: Dict) -> "GameEngine":
        version = data.get("version")
        if version not in (1, 2):
            raise ValueError("Unsupported engine persistence version")
        engine = cls(
            Country(data["white_country"]), Country(data["black_country"]),
            int(data.get("initial_time_seconds", 900)),
            int(data.get("increment_seconds", 0)),
        )
        engine.board.board = [[None for _ in range(8)] for _ in range(8)]
        for item in data["pieces"]:
            engine.board.place_piece(Piece(
                PieceType(item["type"]), Color(item["color"]),
                Position.from_notation(item["position"]),
                has_moved=bool(item.get("has_moved")), id=item.get("id"),
            ))
        engine.board.en_passant_target = (
            Position.from_notation(data["en_passant_target"])
            if data.get("en_passant_target") else None
        )
        engine.current_player = Color(data["current_player"])
        engine.move_history = [(cls._move_from_data(m), {}) for m in data.get("moves", [])]
        engine.move_log = data.get("move_log", [])
        engine._initial_snapshot = data.get("initial_snapshot", [])
        engine.game_over = bool(data.get("game_over"))
        engine.winner = Color(data["winner"]) if data.get("winner") else None
        engine.termination_reason = data.get("termination_reason")
        engine.white_time = float(data.get("white_time", 900))
        engine.black_time = float(data.get("black_time", 900))
        engine.initial_time_seconds = int(data.get("initial_time_seconds", 900))
        engine.increment_seconds = int(data.get("increment_seconds", 0))
        engine.untimed = bool(data.get("untimed", False))
        # V1 stored already-baked remaining time and has no absolute timestamp.
        # V2 keeps the real turn start so clocks continue through reloads,
        # worker changes, hidden tabs, and server restarts.
        engine.turn_start = float(data.get("turn_start", time.time()))

        for rules, state in ((engine.white_rules, data.get("white_rules", {})),
                             (engine.black_rules, data.get("black_rules", {}))):
            for name, value in state.items():
                if name in ("poisoned", "cartel_boss", "target_square"):
                    continue
                if hasattr(rules, name):
                    setattr(rules, name, value)
            if hasattr(rules, "target_square"):
                rules.target_square = (Position.from_notation(state["target_square"])
                                       if state.get("target_square") else None)
            if hasattr(rules, "cartel_boss"):
                boss = (engine.board.get_piece(Position.from_notation(state["cartel_boss"]))
                        if state.get("cartel_boss") else None)
                if state.get("cartel_boss") and (boss is None or boss.color != rules.color):
                    # Saved before boss deaths were noticed on Colombia's own move:
                    # El Dorado had already left the board.
                    boss = None
                    rules.cartel_boss_dead = True
                rules.cartel_boss = boss
            if hasattr(rules, "poisoned"):
                rules.poisoned = []
                for entry in state.get("poisoned", []):
                    piece = engine.board.get_piece(Position.from_notation(entry["position"]))
                    if piece:
                        rules.poisoned.append({"piece": piece, "expiry": entry["expiry"],
                                               "cure_rank": entry["cure_rank"],
                                               "left_home": entry.get("left_home", True)})
        engine.cartel_setup = data.get("cartel_setup")
        engine.position_counts = dict(data.get("position_counts", {}))
        if not engine.position_counts:
            engine.position_counts[engine._repetition_key()] = 1
        return engine

    def fresh_replay(self, cartel: bool = True) -> "GameEngine":
        """A new engine at this game's starting position, for replaying its moves.

        It starts from the stored starting pieces, not from today's setup, so a
        game played before a country's setup changed still replays correctly.
        Colombia's target squares and any El Dorado piece chosen before the first move
        are the game's own; a replay calls ``apply_cartel_choices(ply)`` after each
        move for a Boss chosen later.
        """
        replay = GameEngine(self.white_country, self.black_country,
                            getattr(self, "initial_time_seconds", 900),
                            getattr(self, "increment_seconds", 0))
        start = getattr(self, "_initial_snapshot", None)
        if start and start != replay._initial_snapshot:
            replay.board.board = [[None for _ in range(8)] for _ in range(8)]
            for item in start:
                replay.board.place_piece(Piece(
                    PieceType(item["type"]), Color(item["color"]),
                    Position.from_notation(item["position"]),
                    has_moved=bool(item.get("has_moved"))))
            replay._initial_snapshot = replay._get_pieces_snapshot()
        if cartel and replay.cartel_setup:
            setup = getattr(self, "cartel_setup", None)
            if setup is None:
                setup = self._infer_cartel_setup()
            replay.cartel_setup = json.loads(json.dumps(setup))
            for rules in (replay.white_rules, replay.black_rules):
                if hasattr(rules, "target_square"):
                    target = (setup.get(rules.color.value) or {}).get("target")
                    if target:
                        rules.target_square = Position.from_notation(target)
            # As in the game: the start is counted before a Boss is chosen.
            replay.position_counts = {replay._repetition_key(): 1}
            replay.apply_cartel_choices(0)
        return replay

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
            piece_moves = self.get_effective_legal_moves(piece)
            if piece_moves:
                moves.append((piece, piece_moves))
        
        return moves
    
    def is_move_legal(self, piece: Piece, move: Move) -> bool:
        """Check if a move is legal"""
        return any(m.from_pos == move.from_pos and m.to_pos == move.to_pos
                   for m in self.get_effective_legal_moves(piece))
    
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
            if move.promotion_to not in {
                PieceType.QUEEN, PieceType.ROOK, PieceType.BISHOP, PieceType.KNIGHT
            }:
                return False
            matched = Move(matched.from_pos, matched.to_pos, move.promotion_to,
                           matched.is_capture, matched.is_en_passant, matched.is_castle)

        # Compute SAN before applying — board must still be in pre-move state
        san = self._compute_san(matched, piece)

        opponent_rules = self.black_rules if self.current_player == Color.WHITE else self.white_rules
        opponent_royal_before = opponent_rules.find_royal_piece(self.board)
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
        opponent_rules.on_opponent_move(matched, self.board, result)
        rules.after_move(self.board)
        opponent_rules.after_move(self.board)

        # Check win condition (king captured, not checkmate)
        opponent_color = Color.BLACK if self.current_player == Color.WHITE else Color.WHITE
        own_king = rules.find_royal_piece(self.board)
        opponent_king = opponent_rules.find_royal_piece(self.board)

        # Record move before any early return
        self.move_history.append((matched, result))
        entry = {
            "notation": san,
            "pieces": self._get_pieces_snapshot(),
            "move_number": move_num,
            "player": player_str,
            "from": matched.from_pos.to_notation(),
            "to": matched.to_pos.to_notation(),
        }
        destroyed = (result or {}).get("explosions") or []
        if destroyed:
            # An exploding capture: the board animates the blast from this.
            entry["blast"] = {
                "center": matched.to_pos.to_notation(),
                "radius": 2 if rules.country == Country.JEFF else 1,
                "squares": list(destroyed),
            }
        self.move_log.append(entry)

        mover = self.current_player  # capture before any switch

        if opponent_king is None:
            self.game_over = True
            self.winner = self.current_player
            self.termination_reason = (
                "royal_capture" if opponent_royal_before is not None
                and matched.to_pos == opponent_royal_before.position
                else "royal_destroyed"
            )
        elif own_king is None:
            self.game_over = True
            self.winner = opponent_color
            self.termination_reason = "self_destruction"
        else:
            self.current_player = opponent_color
            if not self.get_legal_moves_for_player(opponent_color):
                self.game_over = True
                self.winner = None
                self.termination_reason = "no_legal_moves"
            else:
                position_key = self._repetition_key()
                self.position_counts[position_key] = self.position_counts.get(position_key, 0) + 1
                if self.position_counts[position_key] >= 3:
                    self.game_over = True
                    self.winner = None
                    self.termination_reason = "draw_repetition"

        # Deduct clock for the player who just moved
        elapsed = time.time() - self.turn_start
        if self.untimed:
            pass
        elif mover == Color.WHITE:
            self.white_time = max(0.0, self.white_time - elapsed)
            if self.white_time == 0.0 and not self.game_over:
                self.game_over = True
                self.winner = Color.BLACK
                self.termination_reason = "timeout"
            elif not self.game_over:
                self.white_time += self.increment_seconds
        else:
            self.black_time = max(0.0, self.black_time - elapsed)
            if self.black_time == 0.0 and not self.game_over:
                self.game_over = True
                self.winner = Color.WHITE
                self.termination_reason = "timeout"
            elif not self.game_over:
                self.black_time += self.increment_seconds
        self.turn_start = time.time()

        return True
    
    def _legal_moves_by_square(self, color: Optional[Color] = None) -> Dict[str, List[str]]:
        """Destinations by square for ``color`` (default: the side to move).

        For the waiting side this is where its pieces could go in the current
        position: a guide for premoves, which the server checks again when it
        plays them.
        """
        if self.game_over:
            return {}
        moves: Dict[str, List[str]] = {}
        for piece in self.board.get_all_pieces(color or self.current_player):
            targets = [m.to_pos.to_notation() for m in self.get_effective_legal_moves(piece)]
            if targets:
                moves[piece.position.to_notation()] = list(dict.fromkeys(targets))
        return moves

    def flag_if_out_of_time(self) -> bool:
        """End the game on time if the side to move's clock has run out. True if it did."""
        if self.game_over or self.untimed:
            return False
        elapsed = time.time() - self.turn_start
        if self.current_player == Color.WHITE and self.white_time - elapsed <= 0:
            self.white_time = 0.0
            self.winner = Color.BLACK
        elif self.current_player == Color.BLACK and self.black_time - elapsed <= 0:
            self.black_time = 0.0
            self.winner = Color.WHITE
        else:
            return False
        self.game_over = True
        self.termination_reason = "timeout"
        return True

    def needs_cartel_boss(self, color: Color) -> bool:
        """Whether ``color`` plays Colombia and has not yet chosen its El Dorado piece."""
        rules = self.white_rules if color == Color.WHITE else self.black_rules
        return hasattr(rules, "cartel_boss_selected") and not rules.cartel_boss_selected

    def get_game_state(self) -> Dict:
        """Get current game state as dict"""
        # Timeout detection: check on every poll so the frontend sees it promptly
        self.flag_if_out_of_time()

        # Compute live remaining times (subtract elapsed for the active player)
        if not self.game_over and not self.untimed:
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
            "termination_reason": getattr(self, "termination_reason", None),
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
            "untimed": self.untimed,
            # Every destination for the side to move, so the board can show
            # legal moves the moment a piece is picked up instead of asking
            # the server (a round trip per piece). Same rules as the
            # legal-moves endpoint, which stays for older clients.
            "legal_moves": self._legal_moves_by_square(),
            "premove_moves": self._legal_moves_by_square(
                Color.BLACK if self.current_player == Color.WHITE else Color.WHITE),
        }

        # Expose El Dorado piece info for Colombia players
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
