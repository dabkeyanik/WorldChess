"""Compatibility alias for :mod:`app.services.analysis_gateway`."""
import sys
from .services import analysis_gateway as _service
sys.modules[__name__] = _service
