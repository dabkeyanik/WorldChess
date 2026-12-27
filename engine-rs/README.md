# World Chess core in Rust

The search core for all 15 countries: legal moves and move effects. Phase 1 of the
port (see the plan below). It isn't used by the game yet.

The Python engine in `backend/app/models` stays the authority. The Rust core copies its
rules exactly, odd behaviour included, and `tools/compare.py` holds the two together:
it plays random games for every pairing and, after every move, requires the same
legal moves (with their capture, en passant and castling flags), the same board, the
same rule state for both sides (France's move count, Russia's nesting dolls,
Australia's poison, Colombia's boss) and the same result.

    cargo build --release && cargo test --release
    python3 tools/compare.py check 3            # 3 games per pairing, all 210 pairings
    python3 tools/compare.py check 20 RUSSIA    # only one country's pairings
    python3 tools/compare.py perft 3            # move generation speed vs Python
    python3 tools/compare.py search 4           # search speed per node

CI runs `cargo test` and `check 3` on every pull request, so a rule changed in Python
alone fails the build. **Change a rule in both places.**

## What matches what

The core copies the Python search's way of applying a move (`_apply_search_move`),
which is the same rules code the game uses. One known difference between the game and
the search sits in Python itself: the UK king slides like a queen, so its castling
move and a plain slide join the same two squares. The game applies the first match,
the slide, so the rook stays put; the search applies the castle. The check sends the
Rust core the move the game actually applied.

## The plan

1. **Rules for all 15 countries** (this). 
2. Evaluation and search, ported exactly: same scores to the centipawn and the same
   node counts at fixed depth.
3. A Python module (PyO3), behind `ENGINE_CORE=rust|python`, off by default.
4. Review and Studio on the Rust core.
5. Bots on the Rust core; keep or raise their strength.
6. Optional: Review and Studio in the browser (WebAssembly).

The search in `src/lib.rs` is still a simple stand-in (material and centre only) used
for timing; phase 2 replaces it.
