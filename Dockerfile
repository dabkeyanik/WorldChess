# ── Stage 1: build the frontend ───────────────────────────────────────────────
FROM node:20-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ── Stage 2: production backend ───────────────────────────────────────────────
FROM python:3.12-slim
WORKDIR /app

# Install dependencies
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend source
COPY backend/ ./

# Copy built frontend into the location the backend serves it from
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

# Persist sessions to a volume-mountable path
ENV SESSIONS_FILE=/data/sessions.pkl
VOLUME ["/data"]

# Production defaults — override via docker run -e or compose environment:
ENV DEV=0
ENV PORT=8000
ENV WORKERS=1
ENV ALLOWED_ORIGINS=*

EXPOSE 8000

CMD ["python", "run.py"]
