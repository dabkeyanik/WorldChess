"""Compatibility alias for :mod:`app.controllers.friends`."""
import sys
from .controllers import friends as _controller
sys.modules[__name__] = _controller
