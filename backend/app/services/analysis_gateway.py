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


async def _remote(operation: str, payload: dict) -> dict:
    body = _canonical(payload)
    headers = {"content-type": "application/json"}
    if SERVICE_SECRET:
        headers["x-analysis-signature"] = _signature(body)
    timeout_name = "ANALYSIS_REVIEW_TIMEOUT" if operation == "review" else "ANALYSIS_SERVICE_TIMEOUT"
    timeout_default = "120" if operation == "review" else "20"
    timeout = httpx.Timeout(float(os.environ.get(timeout_name, timeout_default)), connect=4.0)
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
                                             min(budget, .18), cancel, multipv)
            result["fallback_used"] = True
            result["preliminary"] = True
    else:
        # Variant search copies board states aggressively. Serializing local
        # searches avoids multiple large trees exhausting the web container.
        async with _LOCAL_ANALYSIS_SLOT:
            result = await asyncio.to_thread(analysis_engine.analyze_position, engine, depth,
                                             budget, cancel, multipv)
    # Never let a temporary remote outage poison the deep-result cache with a
    # deliberately shallow emergency response.
    if not result.get("fallback_used"):
        await _cache_put(key, result)
    return result


async def review(engine: GameEngine) -> dict:
    payload = {"engine_state": engine.to_persistence_dict()}
    key = _cache_key("review", {**payload, "search_version": analysis_engine.SEARCH_VERSION,
                                "evaluation_version": analysis_engine.EVALUATION_VERSION})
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
        async with _LOCAL_ANALYSIS_SLOT:
            result = await asyncio.to_thread(analysis_engine.review_game, engine)
    await _cache_put(key, result)
    return result
