import os
os.environ.setdefault('DATABASE_URL', 'postgresql://x:x@localhost/x')

from unittest.mock import MagicMock, patch
patch('psycopg2.pool.ThreadedConnectionPool', MagicMock()).start()
