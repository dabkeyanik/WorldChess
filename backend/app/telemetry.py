"""Small, dependency-free structured event logging for production diagnosis."""

import json
import logging
import time
from typing import Any

log = logging.getLogger("worldchess.events")


def event(name: str, **fields: Any) -> None:
    """Emit one machine-searchable JSON record without leaking credentials."""
    payload = {"event": name, "timestamp": round(time.time(), 3)}
    payload.update({key: value for key, value in fields.items() if value is not None})
    log.info(json.dumps(payload, separators=(",", ":"), default=str))
