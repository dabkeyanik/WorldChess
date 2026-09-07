"""Compatibility alias for :mod:`app.services.bot`."""
import sys
from .services import bot as _service
sys.modules[__name__] = _service
