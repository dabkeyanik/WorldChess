"""Small, dependency-free structured event logging for production diagnosis."""

import json
import logging
import time
from typing import Any

log = logging.getLogger("worldchess.events")
# Nothing configures logging for the app, and Python drops INFO records by
# default, so give the events their own handler (stderr, which Render keeps).
if not log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)


def event(name: str, **fields: Any) -> None:
    """Emit one machine-searchable JSON record without leaking credentials."""
    payload = {"event": name, "timestamp": round(time.time(), 3)}
    payload.update({key: value for key, value in fields.items() if value is not None})
    log.info(json.dumps(payload, separators=(",", ":"), default=str))
