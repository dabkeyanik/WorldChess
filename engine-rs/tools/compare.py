"""Checks the Rust prototype against the Python engine and times both.

  python3 tools/compare.py check [games] [COUNTRY]   random games for every pairing (or one
                                             country's): moves, board and rule state must agree
  python3 tools/compare.py perft DEPTH       perft counts and speed from each starting position
  python3 tools/compare.py search DEPTH      Python's analysis search vs the Rust search, nodes per second
Runs under CPython or PyPy.
"""
import os, random, subprocess, sys, time, types as _t
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "..", "backend")
BIN = os.path.join(HERE, "..", "target", "release", "worldchess-core")
PAIRS = [("NORMAL", "UK"), ("UK", "GERMANY"), ("GERMANY", "NORMAL")]

sys.path.insert(0, BACKEND)
pkg = _t.ModuleType("app"); pkg.__path__ = [BACKEND + "/app"]; sys.modules["app"] = pkg   # skip the web app
stub = _t.ModuleType("app.state"); stub.session_manager = stub.user_db = stub.coordination = None
sys.modules["app.state"] = stub
import logging; logging.disable(logging.CRITICAL)
from app.models.engine import GameEngine
from app.models.types import Country, Color, Move, PieceType
from app.services import analysis_engine as ae

LETTER = {"pawn": "p", "knight": "n", "bishop": "b", "rook": "r", "queen": "q", "king": "k"}

def _square(pos): return str(pos.rank * 8 + pos.file)

def _on_board(e, piece): return piece is not None and e.board.get_piece(piece.position) is piece

def _state(e, rules):
    flag = lambda v: "1" if v else "0"
    boss = getattr(rules, "cartel_boss", None)
    boss_text = "-" if boss is None else _square(boss.position) if _on_board(e, boss) else "x"
    target = getattr(rules, "target_square", None)
    poison = [f"{_square(x['piece'].position)}:{x['expiry']}:{x['cure_rank']}:{flag(x.get('left_home', True))}"
              for x in getattr(rules, "poisoned", []) if _on_board(e, x["piece"])]
    return ",".join([str(getattr(rules, "move_count", 0)), str(getattr(rules, "queen_killed_at_move", 15)),
                     flag(getattr(rules, "queen_removed", False)), str(getattr(rules, "_nesting_index", 0)),
                     flag(getattr(rules, "_nesting_started", False)), str(getattr(rules, "_bishop_count", 2)),
                     str(getattr(rules, "half_move_clock", 0)), boss_text,
                     flag(getattr(rules, "cartel_boss_dead", False)), flag(getattr(rules, "cartel_boss_selected", False)),
                     _square(target) if target is not None else "-", ";".join(poison) or "-"])

def encode(e):
    """The position in the Rust core's text form (Position::parse)."""
    pieces, moved, dolls = [], [], []
    for s in range(64):
        p = e.board.board[s >> 3][s & 7]
        if p is None: pieces.append("."); moved.append("0"); dolls.append("0"); continue
        c = LETTER[p.type.value]
        pieces.append(c.upper() if p.color == Color.WHITE else c)
        moved.append("1" if p.has_moved else "0"); dolls.append("1" if p.id == "nesting_doll" else "0")
    ep = e.board.en_passant_target
    return "|".join(["".join(pieces), "".join(moved), "".join(dolls), e.current_player.value[0],
                     str(ep.rank * 8 + ep.file) if ep else "-", e.white_country.value, e.black_country.value,
                     _state(e, e.white_rules), _state(e, e.black_rules)])

def uci(m): return m.from_pos.to_notation() + m.to_pos.to_notation()
def tagged(m): return uci(m) + ("x" if m.is_capture else "") + ("e" if m.is_en_passant else "") + ("o" if m.is_castle else "")

class Rust:
    def __init__(self): self.p = subprocess.Popen([BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def ask(self, line): self.p.stdin.write(line + "\n"); self.p.stdin.flush(); return self.p.stdout.readline().split()

def py_moves(e):
    out = []
    for piece in e.board.get_all_pieces(e.current_player): out.extend(e.get_effective_legal_moves(piece))
    return out

SECTIONS = ["board", "moved", "dolls", "side", "en passant", "white", "black", "white rules", "black rules"]

def _difference(a, b):
    return [f"{name}: python {x} rust {y}" for name, x, y in zip(SECTIONS, a.split("|"), b.split("|")) if x != y]

SEEN = {k: 0 for k in ("explosion", "castle", "en passant", "promotion", "poisoned", "poison death",
                        "doll reborn", "boss crowned", "French queen removed", "Ndongo queen crowned",
                        "capture refused", "wall blocked")}

def _count(name, method, test):
    """Wrap a rules method so the check can report how often its rule fired."""
    def wrapped(self, *args, **kwargs):
        before = test(self, *args)
        out = method(self, *args, **kwargs)
        SEEN[name] += bool(test(self, *args, after=before))
        return out
    return wrapped

def _install_counters():
    from app.models import rules as R
    pieces = lambda board: sum(1 for row in board.board for p in row if p)
    R.AustraliaRules._process_poison = _count("poison death", R.AustraliaRules._process_poison,
        lambda self, board, after=None: pieces(board) if after is None else pieces(board) < after)
    def poisoned(self, move, board, result=None, after=None):
        return len(self.poisoned) if after is None else len(self.poisoned) > after
    R.AustraliaRules.on_opponent_move = _count("poisoned", R.AustraliaRules.on_opponent_move, poisoned)
    def reborn(self, move, board, result=None, after=None):
        return self._nesting_index if after is None else self._nesting_index > after
    R.RussiaRules.on_opponent_move = _count("doll reborn", R.RussiaRules.on_opponent_move, reborn)
    def crowned(self, move, board, result=None, after=None):
        return board.find_king(self.color) is not None if after is None else (not after and board.find_king(self.color) is not None)
    R.NdongoRules.on_opponent_move = _count("Ndongo queen crowned", R.NdongoRules.on_opponent_move, crowned)
    def removed(self, move, board, after=None):
        return self.queen_removed if after is None else (self.queen_removed and not after)
    R.FranceRules.apply_move = _count("French queen removed", R.FranceRules.apply_move, removed)
    for cls in (R.USARules, R.IndiaRules):
        original = cls.allows_capture_at
        def allows(self, target_pos, board, _o=original):
            ok = _o(self, target_pos, board); SEEN["capture refused"] += not ok; return ok
        cls.allows_capture_at = allows
    original_veto = R.MexicoRules.veto_opponent_move
    def veto(self, move, piece, board):
        v = original_veto(self, move, piece, board); SEEN["wall blocked"] += v; return v
    R.MexicoRules.veto_opponent_move = veto

def _pick(e, moves, rng):
    """A random move, leaning toward captures, and toward Colombia's boss heading for its square."""
    rules = e.white_rules if e.current_player == Color.WHITE else e.black_rules
    boss, target = getattr(rules, "cartel_boss", None), getattr(rules, "target_square", None)
    if boss is not None and target is not None and rng.random() < .6:
        mine = [m for m in moves if e.board.get_piece(m.from_pos) is boss]
        closer = sorted(mine, key=lambda m: max(abs(m.to_pos.file - target.file), abs(m.to_pos.rank - target.rank)))
        if closer: return closer[0]
    caps = [m for m in moves if m.is_capture]
    return rng.choice(caps if caps and rng.random() < .5 else moves)

def new_game(w, b, rng):
    e = GameEngine(Country(w), Country(b), initial_time_seconds=10**7)
    e.untimed = True
    for color, rules in ((Color.WHITE, e.white_rules), (Color.BLACK, e.black_rules)):
        if hasattr(rules, "set_cartel_boss") and rng.random() < 0.9:   # usually a boss, as in real games
            options = [p for p in e.board.get_all_pieces(color) if p.type not in (PieceType.KING, PieceType.QUEEN)]
            rules.set_cartel_boss(rng.choice(options))
    return e

def check(per_pair, seed=1, only=None):
    """Random games for every ordered pairing; after every move the legal moves, the board,
    both sides' rule state and the result must match."""
    _install_counters()
    rust, rng = Rust(), random.Random(seed)
    countries = [c.value for c in Country]
    pairs = [(w, b) for w in countries for b in countries if w != b and (not only or only in (w, b))]
    positions, problems, shown = 0, 0, 0
    for w, b in pairs:
        for _ in range(per_pair):
            e = new_game(w, b, rng)
            while not e.game_over and len(e.move_history) < 200:
                before = encode(e)
                moves = py_moves(e)
                mine = sorted(tagged(m) for m in moves)
                theirs = rust.ask("moves " + before)
                positions += 1
                if mine != theirs:
                    problems += 1
                    if shown < 5:
                        shown += 1
                        print(f"MOVES {w}-{b} ply {len(e.move_history)}\n  {before}\n  python only {sorted(set(mine) - set(theirs))}"
                              f"\n  rust only   {sorted(set(theirs) - set(mine))}")
                    break
                if not moves: break
                move = _pick(e, moves, rng)
                piece = e.board.get_piece(move.from_pos)
                promoting = piece is not None and piece.type == PieceType.PAWN
                e.make_move(move)
                done = e.move_history[-1][1] or {}
                landed = e.board.get_piece(move.to_pos)
                SEEN["explosion"] += bool(done.get("explosions"))
                SEEN["en passant"] += move.is_en_passant
                SEEN["promotion"] += promoting and landed is not None and landed.type != PieceType.PAWN
                SEEN["boss crowned"] += "boss_reached_target" in done
                # The game applies the first legal move between the same squares, which is not
                # always the one picked: the UK king's castle loses to its plain slide.
                applied = e.move_history[-1][0]
                SEEN["castle"] += applied.is_castle
                reply = rust.ask(f"play {before} {tagged(applied)}")
                after, result = reply if len(reply) == 2 else (" ".join(reply) or "no answer", "?")
                expected = encode(e)
                python_result = ("w" if e.winner == Color.WHITE else "b") if e.termination_reason in (
                    "royal_capture", "royal_destroyed", "self_destruction") else None
                if python_result is None and not e.game_over:
                    python_result = "-"
                if after != expected or (python_result is not None and result != python_result):
                    problems += 1
                    if shown < 5:
                        shown += 1
                        print(f"AFTER {w}-{b} ply {len(e.move_history)} move {tagged(move)}\n  before {before}\n  "
                              + "\n  ".join(_difference(expected, after))
                              + (f"\n  result python {python_result} rust {result}" if python_result != result else ""))
                    break
    print("rules exercised: " + ", ".join(f"{k} {v}" for k, v in SEEN.items()))
    print(f"{positions} positions, {len(pairs) * per_pair} games, {len(pairs)} pairings, {problems} disagreements")
    return problems

def py_perft(pos, d):
    if d == 0 or pos.engine.game_over: return 1
    n = 0
    for m in pos.moves():
        pos.make(m); n += py_perft(pos, d - 1); pos.unmake()
    return n

def perft(depth):
    rust = Rust()
    for w, b in PAIRS[:3]:
        e = GameEngine(Country(w), Country(b), initial_time_seconds=10**7)
        t = time.time(); n = py_perft(ae.SearchPosition(e), depth); py_ms = (time.time() - t) * 1000
        rn, rms = rust.ask(f"perft {depth} " + encode(e))
        print(f"{w}-{b} depth {depth}: python {n} in {py_ms:.0f} ms, rust {rn} in {float(rms):.1f} ms"
              f"  {'same' if int(rn) == n else 'DIFFERENT'}  speed-up {py_ms / max(float(rms), .01):.0f}x")

def search(depth):
    rust = Rust()
    for w, b in PAIRS[:3]:
        e = GameEngine(Country(w), Country(b), initial_time_seconds=10**7)
        for uci_move in ["e2e4", "e7e5", "b1c3", "b8c6"]:
            mv = next(m for m in py_moves(e) if uci(m) == uci_move); e.make_move(mv)
        t = time.time(); r = ae.analyze_position(e, depth, 600, multipv=1, max_nodes=10**9); py_s = time.time() - t
        rm, rs, rn, rms = rust.ask(f"search {depth} " + encode(e))
        py_nps, rust_nps = r["nodes"] / py_s, int(rn) / (float(rms) / 1000)
        print(f"{w}-{b} depth {depth}: python {r['nodes']} nodes {py_s:.2f}s ({py_nps:,.0f}/s)  "
              f"rust {rn} nodes {float(rms) / 1000:.3f}s ({rust_nps:,.0f}/s)  per-node speed-up {rust_nps / py_nps:.0f}x")

if __name__ == "__main__":
    {"check": lambda: sys.exit(1 if check(int(sys.argv[2]) if len(sys.argv) > 2 else 5,
                                          only=sys.argv[3] if len(sys.argv) > 3 else None) else 0),
     "perft": lambda: perft(int(sys.argv[2])), "search": lambda: search(int(sys.argv[2]))}[sys.argv[1]]()
