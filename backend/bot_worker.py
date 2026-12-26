"""Low-priority bot search process for the web server.

The web server starts one of these (see ``bot._ProcessWorker``) and sends it
one JSON request per line; it answers one JSON line per request. Running the
search here instead of in a thread of the web process means the operating
system, not Python's interpreter lock, shares the CPU, and the lowered
priority makes it serve the web server first: other players' moves and live
updates stay responsive while a bot thinks. It loads only the pure engine,
never the web app or its database connections.
"""

from __future__ import annotations

import importlib
import json
import os
import platform
import sys
import types
from pathlib import Path

try:
    os.nice(int(os.environ.get("BOT_WORKER_NICE", "10")))
except (AttributeError, OSError):
    pass

# Import the engine without running app/__init__ (which builds the web app
# and connects to the database).
package = types.ModuleType("app")
package.__path__ = [str(Path(__file__).resolve().parent / "app")]
sys.modules.setdefault("app", package)
bot = importlib.import_module("app.services.bot")
GameEngine = importlib.import_module("app.models.engine").GameEngine
Color = importlib.import_module("app.models.types").Color


def handle(request: dict) -> dict:
    engine = GameEngine.from_persistence_dict(request["engine_state"])
    move = bot.choose_move(engine, Color(request["color"]), request["level"], None,
                           request.get("max_seconds"))
    if move is None:
        return {"move": None}
    frm, to, promotion = move
    return {"move": [frm, to, promotion.value if promotion else None]}


def main() -> None:
    print(json.dumps({"ready": True, "python": platform.python_implementation()}), flush=True)
    for line in sys.stdin:
        try:
            reply = handle(json.loads(line))
        except Exception as exc:  # report and keep serving
            reply = {"error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(reply), flush=True)


def self_test() -> None:
    """One real search, for checking an interpreter (used by CI on the image)."""
    Country = importlib.import_module("app.models.types").Country
    state = GameEngine(Country.NORMAL, Country.GERMANY).to_persistence_dict()
    reply = handle({"engine_state": state, "color": "white", "level": "hard",
                    "max_seconds": 30})
    assert reply.get("move"), reply
    print(json.dumps({"python": platform.python_implementation(), **reply}))


if __name__ == "__main__":
    self_test() if "--self-test" in sys.argv else main()
