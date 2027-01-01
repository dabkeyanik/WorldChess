# WorldChess runtime architecture

WorldChess has one required state service: the PostgreSQL database identified
by the existing `DATABASE_URL`. Redis is not required.

PostgreSQL stores game sessions, users, matchmaking entries, one-time SSE
tickets, short-lived notification events, and analysis results. Matchmaking
claims use `FOR UPDATE SKIP LOCKED`; cross-worker game mutations use advisory
locks. Every transient table has an expiry index and the five-minute cleanup
loop removes expired rows. Notification events are retained for five minutes.
Analysis results default to a 30-day TTL.
The cache is also capped at 5,000 entries, evicting the oldest first, to protect the
hosted PostgreSQL free-tier storage allowance.

CPU-heavy work — bot moves, Position Studio and Game Review — runs in the
optional stateless analysis service (`ANALYSIS_SERVICE_URL`,
`Dockerfile.analysis`), or on the web server when that is unset, as on the
free Render plan. Python runs one thread of a process at a time, so on the web
server bot searches run in a separate low-priority process
(`backend/bot_worker.py`, enabled by `BOT_WORKER=process` in the Dockerfile):
the operating system serves the web server first, so other players' moves and
live updates stay responsive while a bot thinks. The worker runs on PyPy
(`BOT_WORKER_PYTHON`, copied into the image from the official PyPy image),
about twice as fast as CPython for the engine, and falls back to the web
server's own Python if PyPy cannot start. The web application caches identical
variant-aware positions in PostgreSQL, so review navigation reuses completed
work and a separate analysis container does not need database credentials.

Bot moves:

- The web server thinks without holding the game's lock, then applies the move
  under the lock only if the game has not moved on (otherwise 409, and the
  client resynchronises).
- Every bot move has a deadline (10 s, or the level's thinking time plus 8 s).
  One bot search runs at a time (per web process, or per analysis-service
  process), and queued searches are shortened (`bot.plan_seconds`).
- Every level is limited by a fixed amount of work (`nodes` in
  `bot.BOT_LEVELS`, plus a depth for the lower levels), so it plays the same
  on any machine and calibration on a desktop holds in production. The time
  limit is only a safety cap. On the free Render instance (measured: about
  15% of one CPU) the budgets are sized so Master thinks for about 7–8 s,
  never more than 8 s.
- Each `bot.search` log line records the depth reached, positions searched,
  and CPU and wall time, to check this on any host.
- If the service fails or times out, the web server chooses the move itself
  with the time left.

Database connections:

- With one `DATABASE_URL` on Supabase's session-mode pooler (15 clients,
  shared by old and new servers during a deploy), run `WORKERS=1`.
- To run more web processes, set `DATABASE_URL` to the transaction-mode pooler
  (port 6543) and `DATABASE_SESSION_URL` to the session-mode pooler. Only the
  event listener (`LISTEN`) needs a session; advisory locks are
  transaction-scoped and work on either.
- With one web process, `SESSION_CACHE=local` (set in the Dockerfile and
  render.yaml) keeps games in that process: a game's lock is in memory, a
  reload rebuilds it from the last row read or written, and an update reaches
  the process's own streams without a trip to the database. A move then costs
  two database statements (the write and the event) instead of about seven;
  with Render and Supabase about 57 ms apart, that measured 358 → 146 ms from a
  move to the opponent's screen. Writes are conditional on the row's
  `updated_at`, so while a deploy hands over, a server holding an old copy has
  its write refused (409, which the browser retries) instead of overwriting
  the other's. With `WORKERS` above 1 the setting is ignored. Remove it before
  running more than one web process or instance.

Required production configuration:

```text
DATABASE_URL=postgresql://...
```

Optional analysis service configuration:

```text
ANALYSIS_SERVICE_URL=host:port or https://...
ANALYSIS_SERVICE_SECRET=...
ANALYSIS_CACHE_TTL=2592000
# on the service
WORKERS=1            # one per CPU
BOT_CONCURRENCY=1    # bot searches per worker process
ANALYSIS_CONCURRENCY=2
```

Optional, for more than one web process:

```text
DATABASE_URL=postgresql://...:6543/...           # transaction-mode pooler
DATABASE_SESSION_URL=postgresql://...:5432/...   # session-mode pooler
```

## Game Review, Studio and the eval bar in the browser

Game Review runs in the player's browser when it can, so a review costs the server
one small request instead of a minute of searching.

- `GET /api/session/{id}/review-plan` (and `/api/auth/games/{id}/review-plan` for
  archived games) replays the game in Python and returns, without searching: every
  position in the Rust core's text form, the changes to its repetition history, and
  per move whether it is a book move, a recapture, or a move of an attacked piece,
  plus the judge profile and the review settings (`engine_core.review_plan`).
- The Rust core (engine-rs), built for WebAssembly, runs in a Web Worker
  (`frontend/src/engine/reviewWorker.ts`) and grades each move with its `grade`
  command (`engine-rs/src/review.rs`, a port of `analysis_engine.grade_move`),
  posting each analysis as it is ready. Its passes (the first, four half-moves
  ahead; the deeper `refined_config` one, seven ahead; then `final_config`, nine
  ahead, over only the moves whose grade is most in doubt: those the second pass
  grades as one of `final_grades` and those the first called a Mistake or Blunder,
  about one move in six) share the moves out between up to four cores, one left free,
  each search on a fresh table so a grade doesn't depend on which moves a core
  searched before.
- Grading a move takes two searches: the best `REVIEW_LINES` (2) moves of the
  position before it, scored exactly, and the position after it, one half-move
  shallower, which scores the played move when it isn't one of those two and gives
  the evaluation shown. The best move, the runner-up (for Great and Brilliant) and the
  played move are all a grade needs; scoring every legal move exactly, as review
  versions up to 16 did, cost 4 to 6 times as much for the same accuracy.
- If the browser cannot (no WebAssembly, or the core is missing from the build),
  or anything fails, the page asks the server for the review as before.
- Search is the Rust core's alone; the Python search is only a fallback and may
  differ. CI checks the grading port: `tools/compare.py review` grades random games both ways (every search on the core) on
  fresh tables and requires every field to match, and the WebAssembly build must
  compile. The Docker image builds the core into the frontend.

Studio and the eval bar use the same core (`frontend/src/engine/core.ts`, one Web
Worker per use; a search the player has moved away from stops its worker):

- A recorded position of a finished game is searched from the review plan, with no
  further request. Branching from it fetches its full game state once
  (`GET .../position-state?ply=N`).
- Any other Studio position is converted by `POST /api/analysis/lab-position` (no
  search) and searched with the core's `analyzejson` command, which answers with the
  fields of `analyze_position` and the server's time per depth.
  `tools/compare.py json` checks it against the server module.
- Moves and legal moves in Studio still come from the server: they need the full
  Python rules and cost little.
