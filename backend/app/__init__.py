"""
Main FastAPI application
"""

import os
import re
import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from .controllers.game import router, limiter, _auto_concede_loop
from .controllers.account import router as auth_router
from .controllers.friends import router as friends_router
from .controllers.matchmaking import router as queue_router
from .state import session_manager, user_db, coordination
from .models.session import StaleSession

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
            session_manager.cleanup(
                waiting_ttl=WAITING_TTL, active_ttl=ACTIVE_TTL, finished_ttl=FINISHED_TTL
            )
            user_db.cleanup_expired_invites()
            coordination.cleanup()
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


@app.middleware("http")
async def request_logging(request, call_next):
    """One searchable line per request, with an ID users can report."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("request_failed id=%s method=%s path=%s", request_id,
                      request.method, request.url.path)
        raise
    duration_ms = (time.perf_counter() - started) * 1000
    response.headers["X-Request-ID"] = request_id
    log.info("request id=%s method=%s path=%s status=%s duration_ms=%.1f",
             request_id, request.method, request.url.path,
             response.status_code, duration_ms)
    return response

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.exception_handler(StaleSession)
async def _stale_session(request: Request, exc: StaleSession):
    # Another server wrote the game first (only while a deploy hands over).
    # Nothing was saved and the next request reads the game afresh, so the
    # browser retries this quietly, as it does a busy game lock.
    return JSONResponse({"detail": "Another game action changed the game first; please try again"},
                        status_code=409)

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


@app.get("/api/health/ready")
async def readiness():
    """Dependency-aware readiness check for the sole state dependency."""
    checks = {"postgres": False}
    try:
        checks["postgres"] = bool(await asyncio.to_thread(coordination.ping))
    except Exception:
        log.exception("Postgres readiness check failed")
    if not all(checks.values()):
        from fastapi.responses import JSONResponse
        return JSONResponse({"status": "unavailable", "checks": checks}, status_code=503)
    return {"status": "ready", "checks": checks}

FRONTEND_DIST = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")
# Vite names each built script, stylesheet and WebAssembly module after a hash of
# its contents (index-2e4e2a86.js), so a name never changes meaning: browsers may keep it
# for a year without asking. Other files there (piece and board images) keep
# their names across deploys, so they are kept a day and then rechecked.
_HASHED_ASSET = re.compile(r"-[A-Za-z0-9_-]{8}\.(?:js|css|wasm)$")


class _CachedStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = ("public, max-age=31536000, immutable"
                                                 if _HASHED_ASSET.search(path)
                                                 else "public, max-age=86400")
        return response


if os.path.isdir(FRONTEND_DIST):
    app.mount("/assets", _CachedStaticFiles(directory=os.path.join(FRONTEND_DIST, "assets")), name="assets")

    _DIST_ROOT = os.path.realpath(FRONTEND_DIST)
    # Paths that name a file, not an app route (a username may contain a dot).
    _FILE_PATH = re.compile(r"\.(?:txt|xml|ico|png|jpe?g|gif|svg|webp|js|mjs|css|map|json|"
                            r"webmanifest|wasm|html?|php|env|ya?ml)$", re.IGNORECASE)

    @app.get("/{full_path:path}")
    def serve_frontend(full_path: str):
        # A file the build wrote (robots.txt, icons, the country pages under
        # /countries/) is served as itself. A missing path that names a file
        # (robots.txt, logo.png) is a real 404, so crawlers don't index the app
        # under made-up URLs. Every other path is one of the app's own routes.
        target = os.path.realpath(os.path.join(_DIST_ROOT, full_path))
        if target.startswith(_DIST_ROOT + os.sep):
            if os.path.isdir(target):
                if not full_path.endswith("/"):
                    index = os.path.join(target, "index.html")
                    if os.path.isfile(index):
                        return RedirectResponse(f"/{full_path}/", status_code=308)
                target = os.path.join(target, "index.html")
            if os.path.isfile(target) and target != os.path.join(_DIST_ROOT, "index.html"):
                return FileResponse(target, headers={"Cache-Control": "public, max-age=3600"})
        if full_path != "index.html" and (_FILE_PATH.search(full_path)
                                          or full_path.startswith("countries/")):
            return PlainTextResponse("Not found", status_code=404)
        # index.html names content-hashed JS chunks.  Caching the shell across
        # a deployment can leave an open/reloaded browser requesting chunks
        # that no longer exist in the new container.
        return FileResponse(
            os.path.join(FRONTEND_DIST, "index.html"),
            headers={"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"},
        )
