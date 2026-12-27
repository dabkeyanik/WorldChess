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
bot = importlib.import_module("app.services.bot")
GameEngine = importlib.import_module("app.models.engine").GameEngine
Color = importlib.import_module("app.models.types").Color

app = FastAPI(title="WorldChess Analysis Service", docs_url=None, redoc_url=None)
SECRET = os.environ.get("ANALYSIS_SERVICE_SECRET", "")
SLOTS = asyncio.Semaphore(int(os.environ.get("ANALYSIS_CONCURRENCY", "2")))
# Bot moves get their own slot, so a long Game Review never makes a player
# wait for the bot. Python runs one thread of a process at a time, so two
# searches in one process would each get half the CPU and play weaker moves:
# one bot search per process, and more processes (WORKERS) for more capacity.
BOT_SLOTS = asyncio.Semaphore(int(os.environ.get("BOT_CONCURRENCY", "1")))
_bot_waiting = 0


class AnalysisBody(BaseModel):
    engine_state: dict
    depth: int = 3
    budget: float = 1.2
    multipv: int = 5


class ReviewBody(BaseModel):
    engine_state: dict


class BotBody(BaseModel):
    engine_state: dict
    color: str
    level: str
    seconds_left: float = 10.0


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
            min(max(body.budget, .05), 8.0), None, body.multipv, judge=True
        )


@app.post("/review")
async def review(request: Request):
    raw = await _authorized(request)
    body = ReviewBody.model_validate(json.loads(raw))
    engine = GameEngine.from_persistence_dict(body.engine_state)
    async with SLOTS:
        return await asyncio.to_thread(analysis_engine.review_game, engine)


@app.post("/bot")
async def bot_move(request: Request):
    """Choose a bot move. The think is shortened to meet ``seconds_left`` and
    shared out while other bot moves are queued (see ``bot.plan_seconds``)."""
    global _bot_waiting
    raw = await _authorized(request)
    body = BotBody.model_validate(json.loads(raw))
    if body.level not in bot.BOT_LEVELS or body.color not in ("white", "black"):
        raise HTTPException(400, "Unsupported bot parameters")
    engine = GameEngine.from_persistence_dict(body.engine_state)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + min(max(body.seconds_left, 0.5), 30.0)
    _bot_waiting += 1
    started = False
    try:
        async with BOT_SLOTS:
            started = True
            _bot_waiting -= 1
            seconds = bot.plan_seconds(body.level, _bot_waiting, deadline - loop.time())
            move = await asyncio.to_thread(bot.choose_move, engine, Color(body.color),
                                           body.level, None, seconds)
    finally:
        if not started:  # cancelled while queued
            _bot_waiting -= 1
    if move is None:
        return {"move": None, "seconds": seconds}
    frm, to, promotion = move
    return {"move": [frm, to, promotion.value if promotion else None], "seconds": seconds}
