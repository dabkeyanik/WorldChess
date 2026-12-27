# World Chess

A web-based chess variant where each player picks a country with unique rules that alter piece behavior and board setup.

## Project Structure

```
WorldChess/
├── backend/
│   ├── app/
│   │   ├── models/         # Domain entities and country rules
│   │   ├── controllers/    # FastAPI request/response controllers
│   │   ├── services/       # Analysis and bot orchestration
│   │   ├── repositories/   # PostgreSQL coordination and caching
│   │   └── __init__.py     # FastAPI composition root
│   ├── run.py              # Server entry point
│   ├── requirements.txt
│   └── .env.example        # Environment variable reference
└── frontend/
    ├── src/
    │   ├── models/         # TypeScript domain contracts and pure helpers
    │   ├── views/          # React presentation components and styles
    │   ├── controllers/    # Navigation and application state flows
    │   └── services/       # API, auth, persistence and asset gateways
    └── package.json
```

## Local Development

### Backend

```bash
cd backend

# First time only
python -m venv venv
# Windows:
venv\Scripts\activate
# Mac/Linux:
source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env   # edit as needed
```

```bash
python run.py
```

Server runs on `http://localhost:8000`. Set `DEV=0` for production mode (no auto-reload).

### Frontend (dev server)

```bash
cd frontend
npm install
npm run dev
```

Dev server runs on `http://localhost:5173` and proxies API calls to the backend.

### Rebuilding the Frontend

The backend serves the built frontend from `frontend/dist/`. After changing frontend code, rebuild before testing against the backend directly:

```bash
cd frontend
npm run build
```

Then visit `http://localhost:8000` — the backend serves the fresh build.

## Deployment

The backend is hosted on **Render**. The `Dockerfile` at the repo root handles the full build:

1. Builds the React frontend (`npm run build`)
2. Packages it with the Python backend
3. Starts the FastAPI server via `uvicorn`

To deploy, push to the main branch — Render picks up the change and rebuilds automatically.

Required environment variables on Render:

| Variable | Description |
|---|---|
| `PORT` | Port to listen on (Render sets this automatically) |
| `DATABASE_URL` | PostgreSQL connection used for durable state and coordination |
| `ALLOWED_ORIGINS` | Comma-separated allowed CORS origins |
| `SUPABASE_URL` | Supabase project URL used to discover JWT signing keys |
| `SUPABASE_JWT_SECRET` | Supabase secret for HS256 authentication tokens |
| `DEV` | Set to `0` in production |

## Country Rules

| Country | Rules |
|---|---|
| USA | No rooks; pawns attack without moving |
| UK | No queen; king slides like a queen and cannot castle; pawns attack directly in front |
| France | Pawns can en passant from anywhere; queen is removed at move 15 |
| Germany | Sacrifice opposite-color bishop; knights explode on capture (1-tile radius) |
| Russia | Pawns can retreat; nesting doll queen — respawns on d1/d8 (or the nearest empty square) as rook → bishop → knight → pawn |
| India | Knights need 2+ attackers to capture; can't move two turns in a row; bishops replaced by pawns |
| Vatican City | Knights replaced by bishops; king (pope) moves 1–2 squares any direction; no pawns in front of bishops |
| Saudi Arabia | Bishops explode on capture; rooks replaced by knights |
| Jeff | Standard army; queen moves like a rook and explodes in a 2-tile radius on capture |
| Ndongo | Standard army, but the king is replaced by a second queen; when one dies the other becomes king |
| Japan | Rooks and knights replaced by bishops; all bishops die on capture and explode; pawns promote one rank early (bishops only) |
| Australia | Pawns start on the 5th rank and move toward rank 1; promote at rank 1; any piece that captures an Australian bishop is poisoned and dies unless it returns home |
| Mexico | Rooks, bishops, and queen can slide through friendly pawns; pawns cannot promote; pawns on the 4th rank wall block enemy pieces from jumping over |
| Colombia | A secret target square is assigned on the enemy's back rank; designate any non-royal piece as the Cartel Boss — if it reaches the target it becomes a queen |

## API Endpoints

All endpoints are prefixed with `/api`:

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `GET` | `/countries` | List all countries |
| `POST` | `/session` | Create a new game session |
| `GET` | `/session/<id>` | Get session state |
| `POST` | `/session/<id>/join` | Join a session |
| `POST` | `/session/<id>/start` | Start the game with country selections |
| `POST` | `/session/<id>/move` | Submit a move |
| `GET` | `/session/<id>/legal-moves/<pos>` | Get legal moves for a piece |
