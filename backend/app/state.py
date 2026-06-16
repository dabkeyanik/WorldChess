"""
Shared application state — imported by api.py, api_queue.py, api_friends.py.

Persistence layer:
  - Sessions  → Postgres (game_sessions table, via SessionManager)
  - SSE events → Redis pub/sub  (channels: notify:session:{id}, notify:friends:{uid})
  - Queues    → Redis hashes    (queue:ranked, queue:casual_random, queue:casual_choice)
  - SSE tickets → Redis strings with TTL (sse_ticket:{uuid})
"""

import os

from .models.session import SessionManager
from .models.users import UserDatabase

import redis
import redis.asyncio as aioredis

_database_url = os.environ.get('DATABASE_URL')
_redis_url = os.environ.get('REDIS_URL', 'redis://localhost:6379')

if not _database_url:
    raise RuntimeError(
        'DATABASE_URL is not set. Provide your Supabase connection string.'
    )

user_db = UserDatabase(dsn=_database_url)
session_manager = SessionManager(dsn=_database_url)

# Sync Redis client — used from sync endpoint handlers (notify, queue ops, tickets)
redis_sync = redis.from_url(_redis_url, decode_responses=True)

# Async Redis client — used inside async SSE generators
redis_async = aioredis.from_url(_redis_url, decode_responses=True)
