# World Chess core in Rust (prototype)

A timing and correctness prototype, not used by the game. It covers three countries,
Normal, the UK and Germany, with the same rules as the Python engine in
`backend/app/models`. No other countries yet.

    cargo build --release
    python3 tools/compare.py check 300    # legal moves agree with Python
    python3 tools/compare.py perft 3      # move generation speed, same counts
    python3 tools/compare.py search 4     # search speed per node

`check` plays random games in Python and asks the Rust binary for the legal moves in
every position; any difference is printed. The search here is simpler than Python's
(material plus centre only, no null move or endgame terms), so its node counts differ;
compare speed per node, not the moves chosen.
