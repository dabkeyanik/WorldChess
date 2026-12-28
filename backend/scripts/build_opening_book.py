"""Build the opening book (see docs/OPENING_BOOK.md).

    python scripts/build_opening_book.py build book.jsonl [workers]   # resumable; PyPy is about 2x faster
    python scripts/build_opening_book.py convert book.jsonl           # -> app/data/opening_book.json

For each pairing of two different countries, searches the first 16 plies (eight
moves each side) with the judge evaluation. Every position lists up to LISTED
moves within MARGIN of the best; the first WIDTH[ply] of them are followed
further, so the tree branches early and then follows the best line. It uses the
Rust core when it is built (engine-rs: cargo build --release): about 15 minutes
on 8 cores, against days in Python.
"""
import itertools, json, os, sys, time, types as _t
os.environ.setdefault("ENGINE_CORE", "judge")

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIDTH = [3, 2, 2] + [1] * 13        # book moves followed at each ply
LISTED = 3                          # book moves listed in each position
MARGIN = 30                         # centipawns from the best move
DEPTH, NODES, SECONDS = 7, 500_000, 120


def setup():
    sys.path.insert(0, BACKEND)
    if "app" not in sys.modules:   # skip app/__init__ (the web app), which the search doesn't need
        pkg = _t.ModuleType("app"); pkg.__path__ = [BACKEND + "/app"]; sys.modules["app"] = pkg
    stub = _t.ModuleType("app.state"); stub.session_manager = stub.user_db = stub.coordination = None
    sys.modules["app.state"] = stub
    import logging; logging.disable(logging.CRITICAL)


def build(pair):
    setup()
    from app.models.engine import GameEngine
    from app.models.types import Country, Move, Position, PieceType
    from app.services import analysis_engine as ae
    white, black = pair
    started, book, nodes, frontier = time.time(), {}, 0, [[]]
    for width in WIDTH:
        following = []
        for line in frontier:
            engine = GameEngine(Country(white), Country(black), initial_time_seconds=10**7)
            if not all(engine.make_move(Move(Position.from_notation(u[:2]), Position.from_notation(u[2:4]),
                                             promotion_to=PieceType(u[4:]) if len(u) > 4 else None))
                       for u in line) or engine.game_over:
                continue
            result = ae.analyze_position(engine, DEPTH, SECONDS, multipv=3, max_nodes=NODES, judge=True)
            nodes += result.get("nodes", 0)
            lines = result.get("top_lines") or []
            if not lines:
                continue
            best, keep = lines[0]["score_pawns"] * 100, []
            for top in lines:
                if abs(best - top["score_pawns"] * 100) > MARGIN:
                    continue
                m = top["move"]
                keep.append({"move": m["from"] + m["to"] + (m["promotion"] or ""),
                             "score": top["score_pawns"], "depth": result.get("completed_depth")})
                if len(keep) >= LISTED:
                    break
            book[" ".join(line)] = keep
            following.extend(line + [k["move"]] for k in keep[:width])
        frontier = following
    return {"white": white, "black": black, "book": book, "nodes": nodes,
            "seconds": round(time.time() - started, 1)}


def run_build(out, workers):
    setup()
    from app.models.types import Country
    done = set()
    if os.path.exists(out):
        done = {(d["white"], d["black"]) for d in map(json.loads, open(out))}
    pairs = [p for p in itertools.permutations([c.value for c in Country], 2) if p not in done]
    import multiprocessing as mp
    with mp.get_context("spawn").Pool(workers, maxtasksperchild=4) as pool, open(out, "a") as f:
        for r in pool.imap_unordered(build, pairs):
            f.write(json.dumps(r) + "\n"); f.flush()


def convert(src, dst=os.path.join(BACKEND, "app", "data", "opening_book.json")):
    book, positions, depths = {}, 0, []
    for d in map(json.loads, open(src)):
        book[f"{d['white']}|{d['black']}"] = {k: [[m["move"], m["score"]] for m in v] for k, v in d["book"].items() if v}
        positions += sum(1 for v in d["book"].values() if v)
        depths += [m["depth"] for v in d["book"].values() for m in v[:1]]
    meta = {"pairings": len(book), "positions": positions, "plies": len(WIDTH), "margin_pawns": MARGIN / 100,
            "median_depth": sorted(depths)[len(depths) // 2] if depths else 0, "evaluation": "judge"}
    json.dump({"meta": meta, "book": book}, open(dst, "w"), separators=(",", ":"))
    print(meta)


if __name__ == "__main__":
    if sys.argv[1] == "build":
        run_build(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else os.cpu_count() or 1)
    elif sys.argv[1] == "convert":
        convert(sys.argv[2])
    else:
        sys.exit(__doc__)
