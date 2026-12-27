"""Checks the Rust prototype against the Python engine and times both.

  python3 tools/compare.py check [games]     legal moves agree in positions from random games
  python3 tools/compare.py perft DEPTH       perft counts and speed from each starting position
  python3 tools/compare.py search DEPTH      Python's analysis search vs the Rust search, nodes per second
Runs under CPython or PyPy.
"""
import os, random, subprocess, sys, time, types as _t
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "..", "backend")
BIN = os.path.join(HERE, "..", "target", "release", "worldchess-core")
PAIRS = [("NORMAL", "UK"), ("UK", "GERMANY"), ("GERMANY", "NORMAL"), ("GERMANY", "UK"), ("UK", "NORMAL"), ("NORMAL", "GERMANY")]

sys.path.insert(0, BACKEND)
pkg = _t.ModuleType("app"); pkg.__path__ = [BACKEND + "/app"]; sys.modules["app"] = pkg   # skip the web app
stub = _t.ModuleType("app.state"); stub.session_manager = stub.user_db = stub.coordination = None
sys.modules["app.state"] = stub
import logging; logging.disable(logging.CRITICAL)
from app.models.engine import GameEngine
from app.models.types import Country, Color, Move
from app.services import analysis_engine as ae

LETTER = {"pawn": "p", "knight": "n", "bishop": "b", "rook": "r", "queen": "q", "king": "k"}

def encode(e):
    pieces, moved = [], []
    for s in range(64):
        p = e.board.board[s >> 3][s & 7]
        if p is None: pieces.append("."); moved.append("0"); continue
        c = LETTER[p.type.value]
        pieces.append(c.upper() if p.color == Color.WHITE else c); moved.append("1" if p.has_moved else "0")
    ep = e.board.en_passant_target
    return "/".join(["".join(pieces), "".join(moved), e.current_player.value[0],
                     str(ep.rank * 8 + ep.file) if ep else "-", e.white_country.value, e.black_country.value])

def uci(m): return m.from_pos.to_notation() + m.to_pos.to_notation()

class Rust:
    def __init__(self): self.p = subprocess.Popen([BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def ask(self, line): self.p.stdin.write(line + "\n"); self.p.stdin.flush(); return self.p.stdout.readline().split()

def py_moves(e):
    out = []
    for piece in e.board.get_all_pieces(e.current_player): out.extend(e.get_effective_legal_moves(piece))
    return out

def check(games):
    rust, rng, positions, bad = Rust(), random.Random(1), 0, 0
    for g in range(games):
        w, b = PAIRS[g % len(PAIRS)]
        e = GameEngine(Country(w), Country(b), initial_time_seconds=10**7)
        while not e.game_over and len(e.move_history) < 150:
            mine = sorted(uci(m) for m in py_moves(e))
            theirs = rust.ask("moves " + encode(e))
            positions += 1
            if mine != theirs:
                bad += 1
                if bad <= 3: print("MISMATCH", w, b, encode(e), "\n python", mine, "\n rust  ", theirs)
            moves = py_moves(e)
            if not moves: break
            # Prefer captures half the time so games reach explosions, promotions and royal captures.
            caps = [m for m in moves if e.board.get_piece(m.to_pos)]
            e.make_move(rng.choice(caps if caps and rng.random() < .5 else moves))
    print(f"{positions} positions from {games} games, {bad} disagreements")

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
        for uci_move in ["e2e4", "e7e5", "g1f3", "b8c6"]:
            mv = next(m for m in py_moves(e) if uci(m) == uci_move); e.make_move(mv)
        t = time.time(); r = ae.analyze_position(e, depth, 600, multipv=1, max_nodes=10**9); py_s = time.time() - t
        rm, rs, rn, rms = rust.ask(f"search {depth} " + encode(e))
        py_nps, rust_nps = r["nodes"] / py_s, int(rn) / (float(rms) / 1000)
        print(f"{w}-{b} depth {depth}: python {r['nodes']} nodes {py_s:.2f}s ({py_nps:,.0f}/s)  "
              f"rust {rn} nodes {float(rms) / 1000:.3f}s ({rust_nps:,.0f}/s)  per-node speed-up {rust_nps / py_nps:.0f}x")

if __name__ == "__main__":
    {"check": lambda: check(int(sys.argv[2]) if len(sys.argv) > 2 else 200),
     "perft": lambda: perft(int(sys.argv[2])), "search": lambda: search(int(sys.argv[2]))}[sys.argv[1]]()
