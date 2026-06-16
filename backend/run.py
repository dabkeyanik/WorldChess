"""
Application entry point.

Development:  python run.py
Production:   DEV=0 WORKERS=4 python run.py

Environment variables:
  DATABASE_URL  — Supabase Postgres connection string (required)
  REDIS_URL     — Redis connection string (default: redis://localhost:6379)
  PORT          — HTTP port (default: 8000)
  WORKERS       — Number of uvicorn workers (default: 1 in dev, 4 in prod)
  DEV           — Set to 0 to disable auto-reload and enable multi-worker mode
"""

import os
import uvicorn
from dotenv import load_dotenv

load_dotenv()

if __name__ == '__main__':
    dev     = os.environ.get('DEV', '1').lower() not in ('0', 'false', 'no')
    workers = None if dev else int(os.environ.get('WORKERS', '4'))
    uvicorn.run(
        "app:app",
        host="0.0.0.0",
        port=int(os.environ.get('PORT', '8000')),
        reload=dev,
        workers=workers,
        log_level="info",
    )
