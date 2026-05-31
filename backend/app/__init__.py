"""
Main FastAPI application
"""

import os
import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from .api import router, limiter, _auto_concede_loop
from .api_auth import router as auth_router
from .api_friends import router as friends_router
from .api_queue import router as queue_router
from .state import session_manager, session_events, user_db

log = logging.getLogger(__name__)

CLEANUP_INTERVAL = 300   # run every 5 minutes
WAITING_TTL      = 1800  # unstarted sessions expire after 30 minutes
ACTIVE_TTL       = 7200  # playing sessions expire after 2 hours
FINISHED_TTL     = 3600  # finished sessions expire after 1 hour

# CORS — default to allow all in dev, restrict in prod via env var
# Example: ALLOWED_ORIGINS=https://yourdomain.com
_raw = os.environ.get('ALLOWED_ORIGINS', '*')
ALLOWED_ORIGINS = [o.strip() for o in _raw.split(',')] if _raw != '*' else ['*']


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL)
        try:
            removed = session_manager.cleanup(
                waiting_ttl=WAITING_TTL, active_ttl=ACTIVE_TTL, finished_ttl=FINISHED_TTL
            )
            for sid in removed:
                session_events.pop(sid, None)
            user_db.cleanup_expired_invites()
        except Exception:
            log.exception("Error during session cleanup")


@asynccontextmanager
async def lifespan(app: FastAPI):
    cleanup_task = asyncio.create_task(_cleanup_loop())
    concede_task = asyncio.create_task(_auto_concede_loop())
    yield
    cleanup_task.cancel()
    concede_task.cancel()


app = FastAPI(lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(friends_router, prefix="/api")
app.include_router(queue_router, prefix="/api")

FRONTEND_DIST = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")

if os.path.isdir(FRONTEND_DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIST, "assets")), name="assets")

    @app.get("/{full_path:path}")
    def serve_frontend(full_path: str):
        return FileResponse(os.path.join(FRONTEND_DIST, "index.html"))
