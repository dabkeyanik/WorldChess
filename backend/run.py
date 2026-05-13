"""
Application entry point.

Development:  python run.py          (auto-reload on file changes)
Production:   DEV=0 python run.py    (no reload, uses PORT and WORKERS env vars)
"""

import os
import uvicorn

if __name__ == '__main__':
    dev = os.environ.get('DEV', '1').lower() not in ('0', 'false', 'no')
    uvicorn.run(
        "app:app",
        host="0.0.0.0",
        port=int(os.environ.get('PORT', '8000')),
        reload=dev,
        workers=None if dev else int(os.environ.get('WORKERS', '1')),
        log_level="info",
    )
