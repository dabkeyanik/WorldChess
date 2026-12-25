# ── Stage 1: build the frontend ───────────────────────────────────────────────
FROM node:20-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ── Stage 2: production backend ───────────────────────────────────────────────
FROM python:3.12-slim

# Mirror the local dev layout so __init__.py's relative path to frontend/dist works:
#   local:  WorldChess/backend/app/__init__.py  →  ../../frontend/dist
#   docker: /app/backend/app/__init__.py        →  ../../frontend/dist  ✓
WORKDIR /app/backend

# Install dependencies
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend source
COPY backend/ ./

# Copy built frontend two levels up (same relative position as local dev)
COPY --from=frontend-builder /app/frontend/dist /app/frontend/dist

# Production defaults — override via environment variables at runtime
ENV DEV=0
ENV PORT=8000
ENV WORKERS=1
# Bot searches run in a low-priority process so the site stays responsive
# while a bot thinks (see backend/bot_worker.py).
ENV BOT_WORKER=process
ENV ALLOWED_ORIGINS=*
# Required at runtime (set in Render / Railway / Fly.io dashboard):
#   DATABASE_URL        — Supabase Postgres connection string
#   SUPABASE_JWT_SECRET — Supabase JWT secret (project settings → API → JWT secret)

EXPOSE 8000

CMD ["python", "run.py"]
