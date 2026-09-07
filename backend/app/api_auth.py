"""Compatibility alias for :mod:`app.controllers.account`."""
import sys
from .controllers import account as _controller
sys.modules[__name__] = _controller
