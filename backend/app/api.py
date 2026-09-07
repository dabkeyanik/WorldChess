"""Compatibility alias for the MVC game controller.

New code should import :mod:`app.controllers.game` directly.
"""
import sys
from .controllers import game as _controller
sys.modules[__name__] = _controller
