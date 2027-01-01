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
    python3 tools/compare.py searches 40        # how far Python's fallback search differs
    python3 tools/compare.py perft 3            # move generation speed vs Python
    python3 tools/compare.py search 4           # search speed vs Python

Search is the Rust core's alone. Until review version 17 the Python search was a
line-for-line twin and `searches` required the same scores, lines and node counts;
now search changes (pruning, ordering, speed) are made in Rust only, and the Python
search is a fallback for when the core can't run. Rules and evaluation stay shared and
checked (`check`, `evals`); `searches` and `service` remain as tools that show how far
the fallback has drifted, not as CI checks. Grading logic is still in both
(`review.rs` and `analysis_engine.grade_move`): `review` compares them with every
search made by the core.

`tools/bench.py` times the search and fingerprints what it decides: `make` writes 48
positions from all 15 countries, `exact` runs them with bot, Review and Studio settings
on a collision-free table and prints positions per second and a fingerprint. A change
meant only to make the search faster must keep the fingerprint.

A change meant to make the bots play better changes the fingerprint, so it is judged
by games instead: `tools/match.py OLD_BIN NEW_BIN 300 100 7` plays 300 games (each
opening twice, colours swapped) at 100 ms a move and prints the new build's score and
rating difference with a 95% range. Keep a change only if that range is above zero.
A budget like `45000n` limits each move by positions instead of time, as the bots are
limited, so the games are the same on any machine.
The pruning (futility, reverse futility, late-move pruning) and the root aspiration
window apply to the bots' play profile only (`Profile::prunes`); Game Review and
Studio search as before, so their grades do not move.

The piece values and army constants are not copied into Rust: the caller passes them
(`profile` command, `search::Profile`), so a refit in Python reaches both engines.

CI runs `cargo test`, `check 3`, `evals 1`, `json 20`, `review 6`, `review 2 refined`, `review 1 final` and
`known_grades.py` on every pull request, so a rule changed in Python alone fails the build.
**Change a rule in both places.** A pull request that changes the core also plays 200
games against its base branch's core at Master's budget (`match.py ... 200 45000n 4
--gate`), and fails if the new core is clearly weaker.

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
