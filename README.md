# WorldChess

**Live:** [worldchess.onrender.com](https://worldchess.onrender.com) *(free hosting: the first visit after a quiet spell can take about a minute to wake the server)*

WorldChess is a real-time multiplayer chess variant platform. Each player picks one of 15 countries, and every country changes the rules: exploding knights, kings that slide like queens, a queen that is reborn as a rook, a hidden El Dorado piece, poisoned captures and more. Players can play each other live (ranked or casual, with clocks and spectators), play bots at eight strengths, and get a full engine-graded **Game Review** of every finished game.

Under the hood it is a game engine, a search engine and a real-time backend, all built from scratch.

![Game Review: every move graded and explained, with an evaluation graph, accuracy and key moments](docs/images/game-review.jpg)

<table>
  <tr>
    <td><img src="docs/images/live-game.jpg" alt="A live game: UK against Germany, with each country's rules beside the board"></td>
    <td><img src="docs/images/home.jpg" alt="The home screen: ranked, casual, bot and friend games, and Position Studio"></td>
  </tr>
  <tr>
    <td align="center"><sub>A live game, with each side's country rules beside the board</sub></td>
    <td align="center"><sub>Ranked, casual, bot and friend games, and Position Studio</sub></td>
  </tr>
</table>

## Authors

WorldChess was built by two developers:

- **[@dabkeyanik](https://github.com/dabkeyanik)**: the Rust core and its WebAssembly build, the Python/Rust differential tests, evaluation tuning and the opening book, bot levels, Game Review grading and explanations, Learn, premoves, Google sign-in, and many of the country rules.
- **[@Abhinav-Ar](https://github.com/Abhinav-Ar)**: the first search-based bot, Glicko-2 ratings and game history, matchmaking and rematches, the PostgreSQL coordination layer that replaced Redis, separating analysis from gameplay workers, the MVC reorganization, the first Position Studio and Game Review, the lobby and arena design, and countries including Colombia, Mexico and Australia.

## Technical highlights

| | |
|---|---|
| **Rules engine** | One server-authoritative rules model for 15 countries and all 210 pairings between them, including captures that explode, pieces that respawn, hidden state and timed effects. |
| **Search engine in Rust, run on the server and in the browser** | Principal-variation search with a transposition table, quiescence search, null-move pruning, late-move reductions and killer/history move ordering. It is compiled natively for the server and to **WebAssembly** for the browser, where analysis runs in parallel Web Workers. |
| **Differential testing across two implementations** | A Python reference engine and the Rust core must agree exactly. CI plays random games for every pairing and compares legal moves, evaluations, search scores and lines, node counts, and whole game reviews. |
| **Data-fitted evaluation** | Piece values per country and threat terms were fitted with logistic regression (Texel tuning) on about 213,000 positions from 6,300 self-play games. A fitted win-probability curve turns evaluations into the winning chances players see. |
| **Game Review pipeline** | Every move is graded (Brilliant, Great, Best … Blunder, plus Miss) from the winning chance it gave up. The server runs a first pass, the browser refines it with a deeper search on up to four workers, and each grade comes with a plain-language explanation. |
| **Backend on PostgreSQL alone** | FastAPI with PostgreSQL as the only stateful service, with no Redis or message broker. Transaction-scoped advisory locks serialize changes to each game; LISTEN/NOTIFY carries updates between workers, which push them to clients over Server-Sent Events; matchmaking claims use `FOR UPDATE SKIP LOCKED`. |
| **Isolated bot compute** | Bot searches run in a separate, lower-priority PyPy worker process with fixed work budgets, so live games stay responsive while a bot thinks and every level plays the same on any machine. |
| **Testing** | 900+ unit and integration tests, the integration tests running against a real PostgreSQL database, plus the Python/Rust comparison suite and a Docker build check in CI. |

## Architecture

```
 Browser (React + TypeScript)
  ├─ Game board, lobby, matchmaking, spectating      ── REST + Server-Sent Events ──┐
  └─ Rust core as WebAssembly in Web Workers                                       │
     (Position Studio, Game Review deeper pass)                                    │
                                                                                   ▼
 FastAPI web server (Python)                                     PostgreSQL (Supabase)
  ├─ Controllers: sessions, moves, clocks, ranked/casual,  ◀──▶   sessions, users, ratings,
  │  premoves, draws, rematches, friends, matchmaking             game archive, analysis cache,
  ├─ Rules engine (models/): the authority on every move          advisory locks, LISTEN/NOTIFY,
  ├─ Glicko-2 ratings and game archive                             matchmaking queue
  └─ Bot worker process (PyPy, lower priority)
       └─ Rust core (native) for search and review
```

- **The server is the authority.** Clients send moves; the server checks each one against the rules, the turn, the player's seat token and the clock before applying it under that game's lock.
- **Each component has one job.** The rules engine owns game state, the search engine reads a compact encoding of it, and the bot and review services sit behind a gateway that can move them to a separate stateless analysis service (`Dockerfile.analysis`) without changing callers.
- **Hidden information stays hidden.** Responses are filtered per viewer, so which piece is the opponent's El Dorado, and its target square, never leave the server.

More detail: [`docs/ANALYSIS_ARCHITECTURE.md`](docs/ANALYSIS_ARCHITECTURE.md) (runtime and scaling), [`docs/EVALUATION_TUNING.md`](docs/EVALUATION_TUNING.md) (how the evaluation was fitted), [`docs/MVC_ARCHITECTURE.md`](docs/MVC_ARCHITECTURE.md) (code layout), [`docs/OPENING_BOOK.md`](docs/OPENING_BOOK.md).

## Repository layout

```
backend/
  app/models/        Rules engine: board, pieces, country rules, game state
  app/controllers/   FastAPI endpoints: games, accounts, friends, matchmaking
  app/services/      Search, evaluation, bots, Game Review, opening book, Rust core gateway
  app/repositories/  PostgreSQL coordination: locks, notifications, caches
  tests/             Unit tests
  tests_integration/ Endpoint tests against a real PostgreSQL database
engine-rs/
  src/lib.rs         Move generation and game state for every country
  src/search.rs      The search and evaluation
  src/review.rs      Game Review grading and move explanations
  src/wasm.rs        The WebAssembly interface for browsers
  tools/compare.py   Python/Rust differential tests
frontend/
  src/views/         React screens: board, lobby, Game Review, Position Studio, Learn
  src/engine/        Web Worker wrappers around the WebAssembly core
docs/                Architecture and tuning notes
```

## Country rules

| Country | Rules |
|---|---|
| USA | No rooks; knights replaced by tanks (rook moves up to 5 squares, need two attackers to be taken); pawns capture without moving |
| UK | No queen; king slides like a queen and cannot castle; pawns attack directly in front |
| France | King (Napoléon) moves like a king and a knight; pawns can always en passant; queen is removed on France's 15th move |
| Germany | Sacrifice opposite-color bishop; knights explode on capture (1-tile radius) |
| Russia | Pawns can retreat; nesting doll queen respawns on d1/d8 (or the nearest empty square) as rook → bishop → knight → pawn |
| India | Knights need 2+ attackers to capture; can't move two turns in a row; bishops replaced by pawns |
| Vatican City | Knights replaced by bishops; king (pope) moves 1–2 squares any direction; no pawns in front of bishops |
| Saudi Arabia | Bishops explode on capture; rooks replaced by knights |
| Jeff | Standard army; queen moves like a rook and explodes in a 2-tile radius on capture |
| Ndongo | Standard army, but the king is replaced by a second queen; when one dies the other becomes king |
| Japan | Rooks and knights replaced by bishops; all bishops die on capture and explode; pawns promote one rank early (bishops only) |
| Australia | Pawns start on the 5th rank and move toward rank 1; promote at rank 1; any piece that captures an Australian bishop is poisoned and dies unless it returns home |
| Mexico | Rooks, bishops, and queen can slide through friendly pawns; pawns cannot promote; pawns on the 4th rank wall block enemy pieces from jumping over |
| Colombia | A secret target square is assigned on the enemy's back rank; secretly choose any non-royal piece as El Dorado. If it reaches the target it becomes a queen |
| Normal | Standard chess |

## Running locally

Requirements: Python 3.12, Node 20, Rust (stable) and PostgreSQL.

```bash
# Rust core (native, and WebAssembly for the browser)
cd engine-rs
cargo build --release
rustup target add wasm32-unknown-unknown
cargo build --release --target wasm32-unknown-unknown --lib
cp target/wasm32-unknown-unknown/release/worldchess_core.wasm ../frontend/src/engine/worldchess-core.wasm

# Backend
cd ../backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set DATABASE_URL
python run.py                 # http://localhost:8000

# Frontend (dev server, proxies the API)
cd ../frontend
npm install
npm run dev                   # http://localhost:5173
```

The backend also serves the built frontend from `frontend/dist/` (`npm run build`).

### Tests

```bash
cd backend
python -m pytest tests -q
WORLDCHESS_TEST_DATABASE_URL=postgresql://localhost/wc_test python -m pytest tests_integration -q

cd ../engine-rs
cargo test --release
python3 tools/compare.py check 3     # Rust and Python agree on random games
python3 tools/compare.py review 6    # ...and on whole Game Reviews
```

## Deployment

The root `Dockerfile` builds in stages: the Rust core (native and WebAssembly), then the React frontend with the WebAssembly core bundled, then the Python server with a PyPy runtime for the bot worker. It is hosted on Render and deploys from `main` once CI passes.

| Variable | Description |
|---|---|
| `DATABASE_URL` | PostgreSQL: durable state and cross-worker coordination |
| `DATABASE_SESSION_URL` | Optional session-mode connection for `LISTEN` when `DATABASE_URL` uses a transaction pooler |
| `ALLOWED_ORIGINS` | Comma-separated allowed CORS origins |
| `SUPABASE_URL` | Supabase project URL, used to discover JWT signing keys |
| `SUPABASE_JWT_SECRET` | Supabase secret for HS256 authentication tokens |
| `ANALYSIS_SERVICE_URL` | Optional separate analysis service for bots and review |
| `DEV` | `0` in production |
