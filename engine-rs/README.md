# World Chess core in Rust

The search core for all 15 countries: legal moves and move effects (`src/lib.rs`) and
the analysis search (`src/search.rs`). Phases 1–3 of the port (see the plan below).
The server uses it for the bots, Game Review, Position Studio and the evaluation bar.

## Using it from the server

`backend/app/services/engine_core.py` runs the core as a helper program (the
`worldchess-core` binary) and talks to it over a pipe, one line per request. The
`ENGINE_CORE` setting decides which searches go to it:

| `ENGINE_CORE` | Rust core used for |
|---|---|
| `python` | nothing |
| `judge` | Game Review, Position Studio, the evaluation bar |
| `all` (the image's default) | those, and the bots |

If the core is missing, crashes or answers wrongly, that search runs in Python
instead, and the core isn't tried again for a minute. The Docker image builds the
core in its own stage and puts it at `/app/engine-rs/worldchess-core`; locally,
`cargo build --release` puts it where the server looks. `ENGINE_CORE_BIN` names
another path.

The Python engine in `backend/app/models` stays the authority. The Rust core copies its
rules exactly, odd behaviour included, and `tools/compare.py` holds the two together:
it plays random games for every pairing and, after every move, requires the same
legal moves (with their capture, en passant and castling flags), the same board, the
same rule state for both sides (France's move count, Russia's nesting dolls,
Australia's poison, Colombia's boss) and the same result.

    cargo build --release && cargo test --release
    python3 tools/compare.py check 3            # 3 games per pairing, all 210 pairings
    python3 tools/compare.py check 20 RUSSIA    # only one country's pairings
    python3 tools/compare.py evals 1            # evaluations and repetition keys agree
    python3 tools/compare.py searches 40        # whole searches agree exactly
    python3 tools/compare.py perft 3            # move generation speed vs Python
    python3 tools/compare.py search 4           # search speed vs Python

`searches` runs Python's `analyze_position` and the Rust `analyze` on positions from
random games, with bot, Review and Studio settings, and requires the same completed
depth, score, top lines, root scores and counters (positions, quiescence positions,
table hits, cut-offs, selective depth). Both use a transposition table keyed by the
whole position for this: Python's slot table is indexed by Python's own randomised
hash, so its exact counts vary from one process to the next. In use, the Rust core
has the same kind of slot table.

The piece values and army constants are not copied into Rust: the caller passes them
(`profile` command, `search::Profile`), so a refit in Python reaches both engines.

CI runs `cargo test`, `check 3`, `evals 1` and `searches 21` on every pull request, so a rule changed in Python
alone fails the build. **Change a rule in both places.**

## What matches what

The core copies the Python search's way of applying a move (`_apply_search_move`),
which is the same rules code the game uses. The check sends the Rust core the move the
game actually applied: the game takes the first legal move between the two squares
given, so two moves sharing both squares would make it differ from the search. (That
once happened with the UK king's castle and its slide; the UK can no longer castle.)

## The plan

1. **Rules for all 15 countries.** Done.
2. **Evaluation and search, ported exactly.** Done: same scores, lines and node counts.
3. **Connected to the server, switched off.** Done, as a helper program (see above)
   rather than a PyO3 module: no new libraries, and the same under PyPy.
4. **Review and Studio on the Rust core** (`ENGINE_CORE=judge`). Done; same depth, faster.
5. **Bots on the Rust core** (`ENGINE_CORE=all`). Done, at the same strength: every level
   keeps its position budget, so it plays the same moves, sooner.
6. Optional: Review and Studio in the browser (WebAssembly).

Not ported: the endgame terms, which are switched off in Python (`ENDGAME_TERMS`); the
check refuses to run if they are switched on.
