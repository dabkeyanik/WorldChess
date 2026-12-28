# ── The Rust search core (engine-rs) ──────────────────────────────────────────
# An exact port of the Python search, run as a helper process. It is used only
# when ENGINE_CORE asks for it (see backend/app/services/engine_core.py). The
# same core, built for WebAssembly, reviews games in the players' browsers
# (frontend/src/engine/browserReview.ts).
FROM rust:1-slim-bookworm AS core-builder
WORKDIR /build
RUN rustup target add wasm32-unknown-unknown
COPY engine-rs/Cargo.toml ./
COPY engine-rs/src ./src
RUN cargo build --release && cargo build --release --target wasm32-unknown-unknown --lib

# ── Stage 1: build the frontend ───────────────────────────────────────────────
FROM node:20-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
COPY --from=core-builder /build/target/wasm32-unknown-unknown/release/worldchess_core.wasm src/engine/worldchess-core.wasm
RUN npm run build

# ── PyPy for the bot worker ───────────────────────────────────────────────────
# Bot searches run in a separate process (backend/bot_worker.py) that needs
# only the pure-Python engine; PyPy runs it about twice as fast as CPython.
FROM pypy:3.11-slim AS pypy

# ── Stage 2: production backend ───────────────────────────────────────────────
FROM python:3.12-slim
COPY --from=pypy /opt/pypy /opt/pypy

# Mirror the local dev layout so __init__.py's relative path to frontend/dist works:
#   local:  WorldChess/backend/app/__init__.py  →  ../../frontend/dist
#   docker: /app/backend/app/__init__.py        →  ../../frontend/dist  ✓
WORKDIR /app/backend

# Install dependencies
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend source
COPY backend/ ./

# The Rust core's program, where engine_core.binary() looks for it
COPY --from=core-builder /build/target/release/worldchess-core /app/engine-rs/worldchess-core

# Copy built frontend two levels up (same relative position as local dev)
COPY --from=frontend-builder /app/frontend/dist /app/frontend/dist

# Production defaults — override via environment variables at runtime
ENV DEV=0
ENV PORT=8000
ENV WORKERS=1
# Bot searches run in a low-priority process so the site stays responsive
# while a bot thinks (see backend/bot_worker.py).
ENV BOT_WORKER=process
# Falls back to this image's own Python if PyPy cannot start.
ENV BOT_WORKER_PYTHON=/opt/pypy/bin/pypy3
# Which searches use the Rust core: "python" (none), "judge" (Game Review,
# Position Studio, the evaluation bar) or "all" (bots too). Any failure of the
# Rust core falls back to Python. Override in the host's settings to roll back.
ENV ENGINE_CORE=all
# One server process: games are locked and read in memory (backend/app/state.py).
ENV SESSION_CACHE=local
ENV ALLOWED_ORIGINS=*
# Required at runtime (set in Render / Railway / Fly.io dashboard):
#   DATABASE_URL        — Supabase Postgres connection string
#   SUPABASE_JWT_SECRET — Supabase JWT secret (project settings → API → JWT secret)

EXPOSE 8000

CMD ["python", "run.py"]
