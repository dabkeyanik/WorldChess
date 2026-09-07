"""Stateless deployment target for WorldChess's exact variant engine."""

from __future__ import annotations

import hashlib
import hmac
import importlib
import asyncio
import json
import os
from pathlib import Path
import sys
import types

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

# Load only the pure engine package.  The regular ``app.__init__`` constructs
# the public API and database pools, neither of which belongs in this process.
package = types.ModuleType("app")
package.__path__ = [str(Path(__file__).parent / "app")]
sys.modules.setdefault("app", package)
analysis_engine = importlib.import_module("app.services.analysis_engine")
GameEngine = importlib.import_module("app.models.engine").GameEngine

app = FastAPI(title="WorldChess Analysis Service", docs_url=None, redoc_url=None)
SECRET = os.environ.get("ANALYSIS_SERVICE_SECRET", "")
SLOTS = asyncio.Semaphore(int(os.environ.get("ANALYSIS_CONCURRENCY", "2")))


class AnalysisBody(BaseModel):
    engine_state: dict
    depth: int = 3
    budget: float = 1.2
    multipv: int = 5


class ReviewBody(BaseModel):
    engine_state: dict


async def _authorized(request: Request) -> bytes:
    body = await request.body()
    if not SECRET and os.environ.get("ALLOW_UNSIGNED_ANALYSIS") != "1":
        raise HTTPException(503, "ANALYSIS_SERVICE_SECRET is required")
    if SECRET:
        supplied = request.headers.get("x-analysis-signature", "")
        expected = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied, expected):
            raise HTTPException(401, "Invalid analysis service signature")
    return body


@app.get("/health")
def health():
    return {"status": "ready", "engine": "worldchess-variant"}


@app.post("/analyze")
async def analyze(request: Request):
    raw = await _authorized(request)
    body = AnalysisBody.model_validate(json.loads(raw))
    if body.depth < 1 or body.depth > 5 or body.multipv < 1 or body.multipv > 5:
        raise HTTPException(400, "Unsupported analysis parameters")
    engine = GameEngine.from_persistence_dict(body.engine_state)
    async with SLOTS:
        return await asyncio.to_thread(
            analysis_engine.analyze_position, engine, body.depth,
            min(max(body.budget, .05), 8.0), None, body.multipv
        )


@app.post("/review")
async def review(request: Request):
    raw = await _authorized(request)
    body = ReviewBody.model_validate(json.loads(raw))
    engine = GameEngine.from_persistence_dict(body.engine_state)
    async with SLOTS:
        return await asyncio.to_thread(analysis_engine.review_game, engine)
