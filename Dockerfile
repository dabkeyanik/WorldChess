# ── Stage 1: build the frontend ───────────────────────────────────────────────
FROM node:20-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ARG VITE_SUPABASE_URL
ARG VITE_SUPABASE_ANON_KEY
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

# Production defaults — override via environment variables
ENV DEV=0
ENV PORT=8000
ENV WORKERS=1
ENV ALLOWED_ORIGINS=*
ENV SESSIONS_FILE=/data/sessions.pkl
ENV SUPABASE_JWT_SECRET=changeme-set-in-render
# DATABASE_URL must be set at runtime (Render env var) — no default here

VOLUME ["/data"]
EXPOSE 8000

CMD ["python", "run.py"]
