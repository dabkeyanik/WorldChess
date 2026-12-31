"""Engine match: one build of the core against another, at the same time per move.

  python3 tools/match.py OLD_BIN NEW_BIN [games] [budget] [processes] [--gate]

Each opening (random countries, a few random moves) is played twice, colours swapped.
Every move is the core's best move from the bots' "play" profile, on the server's slot
table, kept between moves as the server keeps it. The budget per move is a time in ms
("100") or a number of positions ("45000n", as the bots are limited: the same games on
any machine). Prints NEW's score and the rating difference with a 95% range; --gate
exits 1 when NEW is clearly weaker (the whole range below zero).
"""
import math, os, random, subprocess, sys
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__))
sys.argv, ARGS = sys.argv[:1], sys.argv[1:]
import compare  # noqa: E402  (sets up the backend import path)
from app.models.types import Country, Color  # noqa: E402
from app.services import engine_core  # noqa: E402
from app.services.analysis_engine import PLAY, JUDGE  # noqa: E402


class Core:
    def __init__(self, binary):
        self.proc = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        for name, prof in (("play", PLAY), ("judge", JUDGE)):
            self.proc.stdin.write(f"profile {name} {engine_core.profile_spec(prof)}\n")
            self.proc.stdout.readline()

    def best(self, e, budget):
        history = list(getattr(e, "position_counts", {}) or ())
        self.proc.stdin.write("\n".join([f"history {len(history)}", *history,
                                         f"analyze play 30 1 0 {budget[0]} fixed {engine_core.encode(engine_core.search_view(e))} {budget[1]}"]) + "\n")
        self.proc.stdout.readline()
        fields = self.proc.stdout.readline().split()
        f = dict(zip(fields[0::2], fields[1::2]))
        uci = f["lines"].split(":", 1)[1].split(",")[0] if f.get("lines", "-") != "-" else None
        return uci, int(f.get("depth", 0))

    def close(self):
        self.proc.stdin.close(); self.proc.wait()


def play(job):
    old_bin, new_bin, seed, new_white, ms = job
    rng = random.Random(seed)
    countries = [c.value for c in Country]
    w, b = rng.sample(countries, 2)
    e = compare.new_game(w, b, rng)
    for _ in range(rng.randrange(2, 7)):
        moves = compare.py_moves(e)
        if e.game_over or not moves: break
        e.make_move(rng.choice(moves))
    cores = {"new": Core(new_bin), "old": Core(old_bin)}
    side = {Color.WHITE: "new" if new_white else "old", Color.BLACK: "old" if new_white else "new"}
    depths = {"new": [], "old": []}
    plies = 0
    while not e.game_over and plies < 200:
        moves = compare.py_moves(e)
        if not moves: break
        who = side[e.current_player]
        uci, depth = cores[who].best(e, ms)
        depths[who].append(depth)
        move = next((m for m in moves if (m.from_pos.to_notation() + m.to_pos.to_notation()) == (uci or "")[:4]), None)
        if move is None: break
        e.make_move(move)
        plies += 1
    for c in cores.values(): c.close()
    if e.game_over and e.winner is not None:
        score = 1.0 if side[e.winner] == "new" else 0.0
    else:
        score = 0.5
    return score, sum(depths["new"]) / max(1, len(depths["new"])), sum(depths["old"]) / max(1, len(depths["old"]))


def main(old_bin, new_bin, games="200", budget="100", procs="7", gate=None):
    games, procs = int(games), int(procs)
    # (node limit, time limit in ms) for the core's analyze command
    ms = ("-", int(budget)) if not budget.endswith("n") else (int(budget[:-1]), 60_000)
    jobs = [(old_bin, new_bin, 1000 + g // 2, g % 2 == 0, ms) for g in range(games)]
    with Pool(procs) as pool:
        results = pool.map(play, jobs, chunksize=1)
    scores = [r[0] for r in results]
    n, s = len(scores), sum(scores)
    mean = s / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in scores) / max(1, n - 1)) / math.sqrt(n)
    elo = lambda p: -400 * math.log10(1 / min(max(p, 1e-3), 1 - 1e-3) - 1)
    wins, draws = scores.count(1.0), scores.count(0.5)
    low, high = elo(mean - 1.96 * sd), elo(mean + 1.96 * sd)
    text = (f"new scored {s:g}/{n} ({100 * mean:.1f}%): +{wins} ={draws} -{n - wins - draws}; "
            f"rating {elo(mean):+.0f} (95% {low:+.0f} to {high:+.0f}); "
            f"average depth new {sum(r[1] for r in results) / n:.1f}, old {sum(r[2] for r in results) / n:.1f}")
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            summary.write(f"**Engine match ({budget} per move):** {text}\n")
    if gate == "--gate" and high < 0:
        print("the new build is clearly weaker than the old one")
        sys.exit(1)


if __name__ == "__main__":
    main(*ARGS)
