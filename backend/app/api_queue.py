"""Compatibility alias for :mod:`app.controllers.matchmaking`."""
import sys
from .controllers import matchmaking as _controller
sys.modules[__name__] = _controller
