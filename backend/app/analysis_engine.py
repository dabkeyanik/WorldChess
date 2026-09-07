"""Compatibility alias for :mod:`app.services.analysis_engine`."""
import sys
from .services import analysis_engine as _service
sys.modules[__name__] = _service
