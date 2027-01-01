"""Checks the Rust core against the Python rules engine and times both.

  python3 tools/compare.py check [games] [COUNTRY]   random games for every pairing (or one
                                             country's): moves, board and rule state must agree
  python3 tools/compare.py perft DEPTH       perft counts and speed from each starting position
  python3 tools/compare.py evals [games]     evaluations and repetition keys agree (both profiles)
  python3 tools/compare.py searches [count]  how far Python's fallback search differs from the
                                             core's (scores, lines, counters); not a CI check:
                                             search is Rust's alone
  python3 tools/compare.py service [count]   the same, through the server module
  python3 tools/compare.py review [games]    Game Review graded by the core (review.rs, as in the
                                             browser) equals analysis_engine.review_game's, move by move
  python3 tools/compare.py json [count]      the core's analyzejson (Studio in the browser) equals
                                             the server module's result, field for field
  python3 tools/compare.py search DEPTH      timing: Python's analysis search vs the Rust one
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

from app.services.engine_core import encode, profile_spec, search_view   # the server's own copy

def uci(m): return m.from_pos.to_notation() + m.to_pos.to_notation()
def tagged(m): return uci(m) + ("x" if m.is_capture else "") + ("e" if m.is_en_passant else "") + ("o" if m.is_castle else "")

class Rust:
    def __init__(self):
        self.p = subprocess.Popen([BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert self.ask("profile play " + profile_spec(ae.PLAY)) == ["ok"]
        assert self.ask("profile judge " + profile_spec(ae.JUDGE)) == ["ok"]
    def history(self, keys):
        keys = list(keys)
        self.p.stdin.write(f"history {len(keys)}\n" + "".join(k + "\n" for k in keys)); self.p.stdin.flush()
        return self.p.stdout.readline().split()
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
                mine = [tagged(m) for m in moves]   # in order: search sorts are stable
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
                # The game applies the first legal move between the same squares, which need
                # not be the one picked if two moves share both squares.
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

def evals(per_pair, seed=1):
    """Evaluation (both profiles) and repetition key agree in every position of random games."""
    assert not ae.ENDGAME_TERMS, "the Rust core does not have the endgame terms"
    rust, rng = Rust(), random.Random(seed)
    countries = [c.value for c in Country]
    positions = problems = 0
    for w in countries:
        for b in countries:
            if w == b: continue
            for _ in range(per_pair):
                e = new_game(w, b, rng)
                while not e.game_over and len(e.move_history) < 200:
                    view = search_view(e)   # what Python's search starts from
                    text = encode(view)
                    for name, profile in (("play", ae.PLAY), ("judge", ae.JUDGE)):
                        mine = (str(ae._evaluate(ae.SearchPosition(e, profile))), view._repetition_key())
                        theirs = tuple(rust.ask(f"eval {name} {text}"))
                        positions += 1
                        if mine != theirs:
                            problems += 1
                            if problems <= 5:
                                print(f"EVAL {name} {w}-{b} ply {len(e.move_history)}\n  {text}\n  python {mine}\n  rust   {theirs}")
                    moves = py_moves(e)
                    if not moves: break
                    e.make_move(_pick(e, moves, rng))
    print(f"{positions} evaluations, {problems} disagreements")
    return problems

class ExactTable:
    """Python's transposition table keyed by the whole position (no shared slots), so a
    search's result depends only on the positions it meets."""
    def __init__(self): self.entries, self.generation = {}, 0
    def new_search(self): self.generation += 1; return self.generation
    def get(self, key): return self.entries.get(key)
    def put(self, entry):
        old = self.entries.get(entry.key)
        if old is None or entry.depth >= old.depth or entry.generation > old.generation:
            self.entries[entry.key] = entry

def _py_search(e, judge, depth, lines, exact_roots, nodes):
    ae.PLAY.tt, ae.JUDGE.tt = ExactTable(), ExactTable()
    ae._CACHE.clear()
    # Freeze the search's clock so only the node budget stops it (it also stops at 15 s),
    # whatever the machine's speed.
    real_time = ae.time
    ae.time = _t.SimpleNamespace(monotonic=lambda: 0.0)
    t = time.time()
    try:
        r = ae.analyze_position(e, depth, 600, multipv=lines, exact_roots=exact_roots, max_nodes=nodes, judge=judge)
    finally:
        ae.time = real_time
    return r, time.time() - t

def _rust_search(rust, e, judge, depth, lines, exact_roots, nodes, table="exact"):
    rust.history(e.position_counts.keys())
    out = rust.ask(f"analyze {'judge' if judge else 'play'} {depth} {lines} {int(exact_roots)} {nodes or '-'} {table} {encode(search_view(e))}")
    fields = dict(zip(out[0::2], out[1::2]))
    return fields

def _summary_py(r):
    lines = [(l["move"]["from"] + l["move"]["to"], [m["from"] + m["to"] for m in l["principal_variation"]], l["score_pawns"])
             for l in r["top_lines"]]
    return {"depth": r["completed_depth"], "score": r["score"], "nodes": r["nodes"], "qnodes": r["qnodes"],
            "hits": r["transposition_hits"], "cutoffs": r["transposition_cutoffs"], "sel": r["selective_depth"],
            "lines": lines, "roots": dict(sorted(r["root_scores"].items()))}

def _summary_rust(f):
    lines = []
    for item in ([] if f["lines"] == "-" else f["lines"].split(";")):
        score, moves = item.split(":", 1)
        pv = moves.split(",")
        lines.append((pv[0], pv, ae._present(int(score))))
    roots = {} if f["roots"] == "-" else dict(sorted((k, int(v)) for k, v in (x.split(":") for x in f["roots"].split(","))))
    return {"depth": int(f["depth"]), "score": int(f["score"]), "nodes": int(f["nodes"]), "qnodes": int(f["qnodes"]),
            "hits": int(f["hits"]), "cutoffs": int(f["cutoffs"]), "sel": int(f["sel"]), "lines": lines, "roots": roots}

SEARCH_SETTINGS = [   # (judge, depth, lines, exact roots, node cap): bots, Review, Studio
    (False, 3, 2, False, 6_000), (True, 3, 3, False, 12_000), (True, 2, 5, True, 12_000), (True, 4, 3, False, 20_000),
    (False, 10, 2, False, 14_000), (False, 10, 1, False, 30_000), (True, 6, 2, False, 25_000),
]

def searches(count, seed=1):
    """Whole searches agree: depth, score, every counter, top lines and root scores."""
    assert ae.NULL_MOVE and ae.LATE_MOVE_REDUCTION and not ae.ENDGAME_TERMS
    rust, rng = Rust(), random.Random(seed)
    countries = [c.value for c in Country]
    done = problems = 0
    py_seconds = rust_seconds = 0.0
    while done < count:
        w, b = rng.sample(countries, 2)
        e = new_game(w, b, rng)
        for _ in range(rng.randrange(0, 50)):
            moves = py_moves(e)
            if e.game_over or not moves: break
            e.make_move(_pick(e, moves, rng))
        if e.game_over or not py_moves(e): continue
        judge, depth, lines, exact_roots, nodes = SEARCH_SETTINGS[done % len(SEARCH_SETTINGS)]
        r, seconds = _py_search(e, judge, depth, lines, exact_roots, nodes)
        f = _rust_search(rust, e, judge, depth, lines, exact_roots, nodes)
        py_seconds += seconds; rust_seconds += float(f["ms"]) / 1000
        mine, theirs = _summary_py(r), _summary_rust(f)
        done += 1
        if mine != theirs:
            problems += 1
            if problems <= 5:
                print(f"SEARCH {w}-{b} ply {len(e.move_history)} {'judge' if judge else 'play'} depth {depth}\n  {encode(e)}")
                for k in mine:
                    if mine[k] != theirs[k]: print(f"  {k}: python {mine[k]}\n  {' ' * len(k)}  rust   {theirs[k]}")
    print(f"{done} searches, {problems} disagreements; python {py_seconds:.1f}s, rust {rust_seconds:.2f}s")
    return problems

TIMING_FIELDS = {"elapsed_ms", "nodes_per_second", "engine", "engine_clones", "cache_hit"}

def service(count, seed=1):
    """The server's module (app.services.engine_core) end to end: the result it builds from
    the Rust core equals analyze_position's own, field for field (timings aside)."""
    from app.services import engine_core
    os.environ["ENGINE_CORE_BIN"] = BIN
    rng = random.Random(seed)
    countries = [c.value for c in Country]
    done = problems = 0
    while done < count:
        w, b = rng.sample(countries, 2)
        e = new_game(w, b, rng)
        for _ in range(rng.randrange(0, 50)):
            moves = py_moves(e)
            if e.game_over or not moves: break
            e.make_move(_pick(e, moves, rng))
        if e.game_over or not py_moves(e): continue
        judge, depth, lines, exact_roots, nodes = SEARCH_SETTINGS[done % len(SEARCH_SETTINGS)]
        mine, _ = _py_search(e, judge, depth, lines, exact_roots, nodes)
        theirs = engine_core.analyze(e, depth, 600, lines, exact_roots, nodes, judge, table="exact")
        done += 1
        assert theirs is not None, "the Rust core did not answer"
        diff = sorted(k for k in set(mine) | set(theirs) if k not in TIMING_FIELDS and mine.get(k) != theirs.get(k))
        if diff:
            problems += 1
            if problems <= 3:
                print(f"SERVICE {w}-{b} ply {len(e.move_history)}: " + "; ".join(f"{k}: {mine.get(k)!r} vs {theirs.get(k)!r}" for k in diff)[:1500])
    print(f"{done} results through the server module, {problems} disagreements")
    return problems

def json_results(count, seed=1):
    """`analyzejson`, as the browser's Studio asks it (position and history from the
    server's lab-position), gives the server module's result (timings aside)."""
    import json
    from app.services import engine_core, analysis_engine as ae
    os.environ["ENGINE_CORE_BIN"] = BIN
    rust = subprocess.Popen([BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    rng = random.Random(seed)
    countries = [c.value for c in Country]
    done = problems = 0
    try:
        while done < count:
            w, b = rng.sample(countries, 2)
            e = new_game(w, b, rng)
            for _ in range(rng.randrange(0, 50)):
                moves = py_moves(e)
                if e.game_over or not moves: break
                e.make_move(_pick(e, moves, rng))
            depth = 1 + done % 5
            core = engine_core.core_position(e)
            commands = engine_core.studio_setup() + [
                f"history {len(core['history'])}", *core["history"],
                f"analyzejson judge {depth} 5 0 400000 exact {core['position']} 60000"]
            rust.stdin.write("\n".join(commands) + "\n")
            for _ in range(2 + 1): rust.stdout.readline()     # profile, reviewconfig, history: ok
            theirs = json.loads(rust.stdout.readline())
            mine = engine_core.analyze(e, depth, 60, 5, False, 400000, True, table="exact")
            done += 1
            diff = sorted(k for k in set(mine) | set(theirs) if k not in TIMING_FIELDS and mine.get(k) != theirs.get(k))
            if diff:
                problems += 1
                if problems <= 3:
                    print(f"JSON {w}-{b} depth {depth}: " + "; ".join(f"{k}: {mine.get(k)!r} vs {theirs.get(k)!r}" for k in diff)[:1500])
    finally:
        rust.stdin.close()
    print(f"{done} analyses as JSON, {problems} disagreements")
    return problems


def review(games, seed=1, settings=None):
    """Game Review in the browser: the core's `grade` commands, fed the server's review plan,
    give the analyses review_game gives (both on fresh search tables, timings aside).
    `settings`: "refined" or "final", at the settings of the browser's deeper second or
    third pass."""
    import functools, json
    from app.services import engine_core, analysis_engine as ae
    if settings:
        (ae.REVIEW_DEPTH, ae.REVIEW_NODES, ae.AFTER_DEPTH, ae.AFTER_NODES, ae.DEEP_DEPTH,
         ae.DEEP_NODES, ae.SACRIFICE_MIN) = {"refined": ae.REFINED_REVIEW, "final": ae.FINAL_REVIEW}[settings]
    os.environ["ENGINE_CORE_BIN"] = BIN
    os.environ["ENGINE_CORE"] = "judge"
    real = engine_core.analyze
    engine_core.analyze = functools.partial(real, table="exact")
    rust = subprocess.Popen([BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    rng = random.Random(seed)
    countries = [c.value for c in Country]
    plies = problems = 0
    grades = {}
    py_seconds = rust_seconds = 0.0
    try:
        for g in range(games):
            w, b = rng.sample(countries, 2)
            e = new_game(w, b, rng)
            for _ in range(rng.randrange(10, 60)):
                moves = py_moves(e)
                if e.game_over or not moves: break
                e.make_move(_pick(e, moves, rng))
            ae._CACHE.clear()
            started = time.time()
            mine = ae.review_game(e)["analyses"]
            py_seconds += time.time() - started
            started = time.time()
            commands = engine_core.review_commands(engine_core.review_plan(e), table="exact")
            rust.stdin.write(commands[0] + "\n")
            for _ in commands[0].split("\n"): rust.stdout.readline()
            theirs = []
            for i, command in enumerate(commands[1:]):
                rust.stdin.write(command + "\n")
                rust.stdout.readline(); rust.stdout.readline()   # `history` and `afterhistory`: ok
                before, after = rust.stdout.readline(), rust.stdout.readline()
                if i == 0: theirs.append(json.loads(before))
                theirs.append(json.loads(after))
            rust_seconds += time.time() - started
            for i, (m, t) in enumerate(zip(mine, theirs)):
                plies += 1
                quality = (m.get("move_quality") or {}).get("classification")
                grades[quality] = grades.get(quality, 0) + 1
                diff = sorted(k for k in set(m) | set(t) if k not in TIMING_FIELDS | {"cache_hit"} and m.get(k) != t.get(k))
                if diff or len(mine) != len(theirs):
                    problems += 1
                    if problems <= 4:
                        print(f"REVIEW {w}-{b} analysis {i}: " + "; ".join(f"{k}: {m.get(k)!r} vs {t.get(k)!r}" for k in diff)[:1500])
    finally:
        engine_core.analyze = real
        rust.stdin.close()
    print(f"{plies} analyses in {games} games, {problems} disagreements; grades {grades}; "
          f"python (Rust searches) {py_seconds:.1f}s, core alone {rust_seconds:.1f}s")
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
    """Timing: the same search in Python and in Rust (whole-position tables in both)."""
    rust = Rust()
    for w, b in PAIRS:
        e = GameEngine(Country(w), Country(b), initial_time_seconds=10**7)
        for uci_move in ["e2e4", "e7e5", "b1c3", "b8c6"]:
            mv = next(m for m in py_moves(e) if uci(m) == uci_move); e.make_move(mv)
        r, py_s = _py_search(e, False, depth, 1, False, None)
        f = _rust_search(rust, e, False, depth, 1, False, None)
        rust_s = float(f["ms"]) / 1000
        same = "same" if _summary_py(r) == _summary_rust(f) else "DIFFERENT"
        print(f"{w}-{b} depth {depth}: {r['nodes']} nodes; python {py_s:.2f}s, rust {rust_s:.3f}s, "
              f"{py_s / max(rust_s, 1e-4):.0f}x faster, {same}")

if __name__ == "__main__":
    {"check": lambda: sys.exit(1 if check(int(sys.argv[2]) if len(sys.argv) > 2 else 5,
                                          only=sys.argv[3] if len(sys.argv) > 3 else None) else 0),
     "evals": lambda: sys.exit(1 if evals(int(sys.argv[2]) if len(sys.argv) > 2 else 1) else 0),
     "searches": lambda: sys.exit(1 if searches(int(sys.argv[2]) if len(sys.argv) > 2 else 40) else 0),
     "service": lambda: sys.exit(1 if service(int(sys.argv[2]) if len(sys.argv) > 2 else 14) else 0),
     "json": lambda: sys.exit(1 if json_results(int(sys.argv[2]) if len(sys.argv) > 2 else 20) else 0),
     "review": lambda: sys.exit(1 if review(int(sys.argv[2]) if len(sys.argv) > 2 else 6,
                                           settings=sys.argv[3] if len(sys.argv) > 3 else None) else 0),
     "perft": lambda: perft(int(sys.argv[2])), "search": lambda: search(int(sys.argv[2]))}[sys.argv[1]]()
