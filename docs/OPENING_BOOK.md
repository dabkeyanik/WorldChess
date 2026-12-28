# Opening book

`backend/app/data/opening_book.json` holds deeply searched opening moves for
every pairing of two different countries (15 × 14 = 210; a mirror match has no
book). `backend/app/services/opening_book.py` reads it.

## What it holds

For each pairing the builder searched the first four moves of each side (8 plies)
from the standard start, with the **judge** evaluation (the per-country values
Game Review uses), at depth 7 with up to 500,000 nodes per position.

At each ply it kept every move within **0.30 pawns** of the best, up to a width
of 3, 2, 2, 1, 1, 1, 1, 1 moves for plies 1 to 8. So each pairing has up to three
first moves, two replies to each, two answers to those, and then one main line.

| | |
|---|---|
| Pairings | 210 |
| Positions | 13,169 (15 to 70 per pairing, median 70) |
| File size | about 570 KB, about 4.5 MB in memory |
| Search depth | median 7 |

A pairing has fewer positions when one side has only a single good move, or when
a game ends inside the first eight plies (a royal piece captured or blown up).
The smallest books are Japan v Vatican City, Mexico v Saudi Arabia and Japan v UK.

Positions are keyed by the moves played, in UCI notation (`"e2e4 e7e5"`). A game
that started from another setup — a hand-made Studio position, or a game played
before a country's setup changed — is never in book.

## Who uses it

- **Bots.** Medium, Tough, Hard and Master play a book move, picked at random
  among the book's choices, whenever the position is in book. Beginner, Easy and
  Casual never do: they are meant to make mistakes from the first move.
- **Game Review.** A move that matches the book is labelled **Book** (⌑, gold)
  instead of being graded. This is `REVIEW_VERSION = 6`, so older reviews are
  re-run.

## Rebuilding it

The book has to be rebuilt when a country's rules, setup or judge values change.
`backend/scripts/build_opening_book.py` runs
`analysis_engine.analyze_position(..., multipv=3, judge=True)` on every position
in the tree described above and writes one JSON line per pairing (it resumes if
stopped); its `convert` step turns those lines into `opening_book.json`:

```
cd backend
ENGINE_CORE=judge pypy3 scripts/build_opening_book.py build /tmp/book.jsonl 8
python3 scripts/build_opening_book.py convert /tmp/book.jsonl
```

With the Rust core built (`cd engine-rs && cargo build --release`) and
`ENGINE_CORE=judge` set, a pairing takes about 20 seconds and all 210 about 10
minutes on 8 cores; the v6 book was built that way. In Python alone a pairing
takes about 9 minutes under PyPy, and the full book ran overnight. Two builds are not identical: the search's time check makes the choice between moves within the
0.30 margin vary slightly from run to run, but the best move rarely changes.

## The Learn page

The Learn screen (`/learn`) teaches each country's openings from this book.
`backend/scripts/build_openings.py` groups the book's main lines by a country's
first move as White or first reply as Black (a family needs at least two
opponents), replays them to record the positions and a note on each move, and
writes `frontend/src/data/openings.json`. The names and ideas are written by hand
in that script. After a rebuild of the book, run it again:

```
cd backend
python3 scripts/build_openings.py
```

Each main line then goes on four more moves (eight half-moves) with the engine's
best play, and gets up to three variations: at the book moves after the
opening's first, the engine's best alternatives (no more than a pawn worse for
the side playing them) are played out sixteen half-moves with its best play, and
noted like the main line. The page lists them under the moves and offers them at
the move they replace. That is several thousand deep searches; with the Rust core
built the script takes about 5 minutes.

These taught moves are book moves too. The script writes every position on them
to `backend/app/data/opening_lines.json`, and `opening_book.py` merges that into
the searched book, so Game Review labels them **Book** and bots play the longer
lines. Bots still pick only among moves within 0.30 pawns of the best
(`BOT_MARGIN`), so a variation's weaker move never makes them play worse.

A family with no name yet is listed by the script and gets a plain one until
someone writes it; `tests/test_learn_openings.py` checks every opening has an
idea and that the lessons still follow the book.
