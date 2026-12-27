"""Boundary between the gameplay API and CPU-heavy variant analysis.

The web service never needs to know where analysis runs.  Production can set
``ANALYSIS_SERVICE_URL`` to a stateless analysis container; development keeps
the exact same engine in-process.  Results are cached by the complete persisted
variant position so review navigation does not repeatedly spend CPU.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
from typing import Optional

import httpx
from fastapi import HTTPException

from . import analysis_engine
from ..models.engine import GameEngine
from ..state import coordination

log = logging.getLogger(__name__)
SERVICE_URL = os.environ.get("ANALYSIS_SERVICE_URL", "").rstrip("/")
# Render's private network gives "host:port" without a scheme.
if SERVICE_URL and "://" not in SERVICE_URL:
    SERVICE_URL = f"http://{SERVICE_URL}"
SERVICE_SECRET = os.environ.get("ANALYSIS_SERVICE_SECRET", "")
CACHE_TTL = int(os.environ.get("ANALYSIS_CACHE_TTL", str(30 * 24 * 60 * 60)))
_LOCAL_ANALYSIS_SLOT = asyncio.Semaphore(1)
# blake2b personalization is limited to 16 bytes; a longer value raised
# ValueError on every analysis and review request.
_CACHE_PERSON = b"WCAnalysis"


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()


def _cache_key(operation: str, payload: dict) -> str:
    digest = hashlib.blake2b(_canonical(payload), digest_size=20,
                             person=_CACHE_PERSON).hexdigest()
    return f"analysis:v3:{operation}:{digest}"


def _signature(body: bytes) -> str:
    return hmac.new(SERVICE_SECRET.encode(), body, hashlib.sha256).hexdigest()


async def _cache_get(key: str) -> Optional[dict]:
    try:
        result = await asyncio.to_thread(coordination.cache_get, key)
        if result:
            result["cache_hit"] = True
            return result
    except Exception:
        log.warning("analysis_cache_read_failed key=%s", key, exc_info=True)
    return None


async def _cache_put(key: str, result: dict) -> None:
    try:
        await asyncio.to_thread(coordination.cache_put, key, result, CACHE_TTL)
    except Exception:
        log.warning("analysis_cache_write_failed key=%s", key, exc_info=True)


async def _remote(operation: str, payload: dict, timeout_seconds: Optional[float] = None) -> dict:
    body = _canonical(payload)
    headers = {"content-type": "application/json"}
    if SERVICE_SECRET:
        headers["x-analysis-signature"] = _signature(body)
    timeout_name = "ANALYSIS_REVIEW_TIMEOUT" if operation == "review" else "ANALYSIS_SERVICE_TIMEOUT"
    timeout_default = "120" if operation == "review" else "20"
    if timeout_seconds is None:
        timeout_seconds = float(os.environ.get(timeout_name, timeout_default))
    timeout = httpx.Timeout(timeout_seconds, connect=min(4.0, timeout_seconds))
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{SERVICE_URL}/{operation}", content=body, headers=headers)
        response.raise_for_status()
        return response.json()


async def analyze(engine: GameEngine, depth: int, budget: float, multipv: int = 5,
                  cancel=None) -> dict:
    payload = {"engine_state": engine.to_persistence_dict(), "depth": depth,
               "budget": budget, "multipv": multipv}
    identity = {**analysis_engine.cache_identity(engine), "depth": depth,
                "budget": budget, "multipv": multipv}
    key = _cache_key("position", identity)
    cached = await _cache_get(key)
    if cached:
        return cached
    if SERVICE_URL:
        try:
            result = await _remote("analyze", payload)
        except (httpx.HTTPError, ValueError):
            # Publish a quick exact-rule answer instead of blocking gameplay on
            # a failed analysis deployment.  Deep work never falls back into a
            # long-running public API request.
            log.warning("analysis_service_unavailable operation=analyze", exc_info=True)
            result = await asyncio.to_thread(analysis_engine.analyze_position, engine, 1,
                                             min(budget, .18), cancel, multipv, judge=True)
            result["fallback_used"] = True
            result["preliminary"] = True
    else:
        # Variant search copies board states aggressively. Serializing local
        # searches avoids multiple large trees exhausting the web container.
        async with _LOCAL_ANALYSIS_SLOT:
            result = await asyncio.to_thread(analysis_engine.analyze_position, engine, depth,
                                             budget, cancel, multipv, judge=True)
    # Never let a temporary remote outage poison the deep-result cache with a
    # deliberately shallow emergency response.
    if not result.get("fallback_used"):
        await _cache_put(key, result)
    return result


async def review(engine: GameEngine) -> dict:
    payload = {"engine_state": engine.to_persistence_dict()}
    key = _cache_key("review", {**payload, "search_version": analysis_engine.SEARCH_VERSION,
                                "evaluation_version": analysis_engine.EVALUATION_VERSION,
                                "review_version": analysis_engine.REVIEW_VERSION})
    cached = await _cache_get(key)
    if cached:
        return cached
    if SERVICE_URL:
        try:
            result = await _remote("review", payload)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("analysis_service_unavailable operation=review", exc_info=True)
            raise HTTPException(503, "Game Review is warming up. Position navigation remains available.") from exc
    else:
        result = await _review_in_worker(engine)
        if result is None:
            async with _LOCAL_ANALYSIS_SLOT:
                result = await asyncio.to_thread(analysis_engine.review_game, engine)
    await _cache_put(key, result)
    return result


# Moves reviewed per worker request. The worker also plays the bots' moves, so
# a review takes it a couple of moves at a time and a waiting bot move goes
# next, instead of waiting for the whole game.
_REVIEW_CHUNK = 2


async def _review_in_worker(engine: GameEngine) -> Optional[dict]:
    """The review from the bot worker process (PyPy in production), or None without one."""
    from . import bot
    worker = bot._process_worker()
    if worker is None:
        return None
    state = engine.to_persistence_dict()
    total = len(engine.move_history)
    analyses: list = []
    try:
        for start in range(0, max(total, 1), _REVIEW_CHUNK):
            stop = min(total, start + _REVIEW_CHUNK)
            async with worker.lock:
                reply = await worker.call(
                    {"op": "review", "engine_state": state, "start": start, "stop": stop},
                    timeout=analysis_engine.REVIEW_SECONDS * 2 * _REVIEW_CHUNK + 15)
            analyses.extend(reply["analyses"])
            if len(analyses) < stop + 1:
                break  # the stored game stopped replaying; keep what was graded
    except asyncio.CancelledError:
        raise
    except Exception:
        log.warning("review_worker_failed; reviewing in a thread", exc_info=True)
        return None
    return {"analyses": analyses, "calibration": "reversible-search-v1",
            "search_version": analysis_engine.SEARCH_VERSION,
            "evaluation_version": analysis_engine.EVALUATION_VERSION}


async def bot_move(engine: GameEngine, bot_color, level: str, deadline: float):
    """The bot's move as (from_sq, to_sq, promotion), thought out of this process if possible.

    With ``ANALYSIS_SERVICE_URL`` set, the analysis service searches, so bot
    thinking never competes with request handling here. ``deadline`` is a
    ``time.monotonic()`` value; the service shortens the think to meet it and
    to keep its queue moving. If the service fails or is slow, the move is
    chosen here with whatever time is left.
    """
    import time
    from ..models.types import PieceType
    from . import bot

    if SERVICE_URL:
        remaining = deadline - time.monotonic()
        payload = {"engine_state": engine.to_persistence_dict(), "color": bot_color.value,
                   "level": level, "seconds_left": round(remaining, 3)}
        try:
            result = await _remote("bot", payload, timeout_seconds=max(1.0, remaining - 0.5))
            if result.get("move") is None:
                return None
            frm, to, promotion = result["move"]
            return frm, to, PieceType(promotion) if promotion else None
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            log.warning("analysis_service_unavailable operation=bot", exc_info=True)
    return await bot.pick_move(engine, bot_color, level=level, deadline=deadline)
