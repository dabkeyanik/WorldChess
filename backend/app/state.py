"""
Shared application state — imported by api.py, api_queue.py, api_friends.py.

Persistence layer:
  - Sessions  → Postgres (game_sessions table, via SessionManager)
  - SSE events → Redis pub/sub  (channels: notify:session:{id}, notify:friends:{uid})
  - Queues    → Redis hashes    (queue:ranked, queue:casual_random, queue:casual_choice)
  - SSE tickets → Redis strings with TTL (sse_ticket:{uuid})
"""

import os
from urllib.parse import urlsplit

from .models.session import SessionManager
from .models.users import UserDatabase

import redis
import redis.asyncio as aioredis

_database_url = os.environ.get('DATABASE_URL')
_redis_url = os.environ.get('REDIS_URL', 'redis://localhost:6379')


def _redis_options() -> dict:
    """Conservative connection settings for remote/serverless Redis.

    Upstash speaks the normal Redis protocol over TLS.  Short socket timeouts
    keep a transient network problem from tying up a web worker, while health
    checks replace dead pooled connections automatically.
    """
    return {
        'decode_responses': True,
        'socket_connect_timeout': float(os.environ.get('REDIS_CONNECT_TIMEOUT', '3')),
        'socket_timeout': float(os.environ.get('REDIS_SOCKET_TIMEOUT', '4')),
        'health_check_interval': 30,
        'retry_on_timeout': True,
        'max_connections': int(os.environ.get('REDIS_MAX_CONNECTIONS', '24')),
    }


if urlsplit(_redis_url).scheme not in ('redis', 'rediss'):
    raise RuntimeError('REDIS_URL must use redis:// or rediss://')

if not _database_url:
    raise RuntimeError(
        'DATABASE_URL is not set. Provide your Supabase connection string.'
    )

user_db = UserDatabase(dsn=_database_url)
session_manager = SessionManager(dsn=_database_url)

# Sync Redis client — used from sync endpoint handlers (notify, queue ops, tickets)
redis_sync = redis.from_url(_redis_url, **_redis_options())

# Async Redis client — used inside async SSE generators
redis_async = aioredis.from_url(_redis_url, **_redis_options())
