"""Search benchmark: speed, and a fingerprint of everything the search decides.

  python3 tools/bench.py make             write tools/bench_input.txt: positions from seeded
                                          random games across all 15 countries, each searched
                                          with bot, Game Review and Studio settings
  python3 tools/bench.py run [BIN] [OUT]  run the core over it; print the time, positions per
                                          second and the fingerprint, and save every answer
                                          (timings removed) to OUT
  python3 tools/bench.py exact [BIN] [OUT] the same with every search on a table keyed by the
                                          whole position (no slot collisions)
  python3 tools/bench.py diff A B         the first answers that differ between two runs

A change meant only to make the search faster must leave the `exact` fingerprint unchanged:
the same moves, scores, lines and node counts for every search. (`run` uses the slot table
the server uses, where a change of hash function moves positions between slots, so its
fingerprint may change with one.) The input is made from the Python rules, so remake it
after a rules change and compare engines on the same input.
"""
import hashlib, os, random, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
INPUT = os.path.join(HERE, "bench_input.txt")
BIN = os.path.join(HERE, "..", "target", "release", "worldchess-core")
# (profile, depth, lines, exact roots, nodes, table): a Grandmaster bot move, the two
# searches of a Game Review move (first and second pass), and Studio.
SETTINGS = [("play", 10, 1, 0, 200_000, "fixed"), ("judge", 4, 2, 0, 120_000, "fixed"),
            ("judge", 5, 2, 0, 400_000, "exact"), ("judge", 6, 5, 0, 1_000_000, "fixed")]
TIMING = ("ms", "nps", "time")


def make(count=48, seed=7):
    sys.argv = [sys.argv[0]]
    import compare
    from app.models.types import Country
    from app.services import engine_core
    from app.services.analysis_engine import PLAY, JUDGE
    rng = random.Random(seed)
    countries = [c.value for c in Country]
    out = [f"profile play {engine_core.profile_spec(PLAY)}", f"profile judge {engine_core.profile_spec(JUDGE)}"]
    made = 0
    while made < count:
        w, b = rng.sample(countries, 2)
        e = compare.new_game(w, b, rng)
        for _ in range(rng.randrange(6, 60)):
            moves = compare.py_moves(e)
            if e.game_over or not moves: break
            e.make_move(compare._pick(e, moves, rng))
        if e.game_over or not compare.py_moves(e): continue
        prof, depth, lines, exact, nodes, table = SETTINGS[made % len(SETTINGS)]
        history = list(getattr(e, "position_counts", {}) or ())
        out += [f"history {len(history)}", *history,
                f"analyze {prof} {depth} {lines} {exact} {nodes} {table} {engine_core.encode(engine_core.search_view(e))} 600000"]
        made += 1
    open(INPUT, "w").write("\n".join(out) + "\n")
    print(f"{made} searches written to {INPUT}")


def run(binary=BIN, save=None, exact=False):
    text = open(INPUT).read()
    if exact: text = text.replace(" fixed ", " exact ")
    started = time.time()
    reply = subprocess.run([binary], input=text, capture_output=True, text=True, check=True).stdout
    seconds = time.time() - started
    answers, nodes = [], 0
    for line in reply.splitlines():
        if not line.startswith("depth "): continue
        tokens = line.split()
        fields = [(k, v) for k, v in zip(tokens[0::2], tokens[1::2]) if k not in TIMING]
        nodes += int(dict(fields).get("nodes", 0)) + int(dict(fields).get("qnodes", 0))
        answers.append(" ".join(f"{k} {v}" for k, v in fields))
    digest = hashlib.sha256("\n".join(answers).encode()).hexdigest()[:16]
    print(f"{len(answers)} searches in {seconds:.2f} s, {nodes:,} positions, {nodes / seconds:,.0f} per second; fingerprint {digest}")
    if save: open(save, "w").write("\n".join(answers) + "\n")
    return digest


def diff(a, b):
    for i, (x, y) in enumerate(zip(open(a), open(b))):
        if x != y:
            print(f"search {i}:\n  {x.strip()[:300]}\n  {y.strip()[:300]}")
            return
    print("same")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    if command == "make": make()
    elif command == "run": run(*sys.argv[2:4])
    elif command == "exact": run(*(sys.argv[2:4] + [BIN, None][len(sys.argv[2:4]):]), exact=True)
    elif command == "diff": diff(sys.argv[2], sys.argv[3])
