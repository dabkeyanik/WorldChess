"""
Application entry point.

Development:  python run.py          (auto-reload on file changes)
Production:   DEV=0 python run.py    (no reload, uses PORT and WORKERS env vars)
"""

import os
import logging
import uvicorn
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

if __name__ == '__main__':
    dev = os.environ.get('DEV', '1').lower() not in ('0', 'false', 'no')
    workers = None if dev else int(os.environ.get('WORKERS', '1'))
    if workers and workers > 1:
        log.warning(
            "WORKERS=%d but SSE uses in-memory session events — push notifications "
            "will not work across workers. Set WORKERS=1.", workers
        )
    uvicorn.run(
        "app:app",
        host="0.0.0.0",
        port=int(os.environ.get('PORT', '8000')),
        reload=dev,
        workers=workers,
        log_level="info",
    )
