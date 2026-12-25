# WorldChess runtime architecture

WorldChess has one required state service: the PostgreSQL database identified
by the existing `DATABASE_URL`. Redis is not required.

PostgreSQL stores game sessions, users, matchmaking entries, one-time SSE
tickets, short-lived notification events, and analysis results. Matchmaking
claims use `FOR UPDATE SKIP LOCKED`; cross-worker game mutations use advisory
locks. Every transient table has an expiry index and the five-minute cleanup
loop removes expired rows. Notification events are retained for five minutes.
Analysis results default to a 30-day TTL.
The cache is also capped at 5,000 entries, evicting the oldest first, to protect the
hosted PostgreSQL free-tier storage allowance.

CPU-heavy work — bot moves, Position Studio and Game Review — runs in the
stateless analysis service (`ANALYSIS_SERVICE_URL`, the private
`worldchess-analysis` service in `render.yaml`), or in the web process when
that is unset. Python runs one thread of a process at a time, so a search in
the web process slows every request it handles; in the service it slows
nothing but other searches. The web application caches identical
variant-aware positions in PostgreSQL, so review navigation reuses completed
work and a separate analysis container does not need database credentials.

Bot moves:

- The web server thinks without holding the game's lock, then applies the move
  under the lock only if the game has not moved on (otherwise 409, and the
  client resynchronises).
- Every bot move has a deadline (10 s, or the level's thinking time plus 8 s).
  The service runs one bot search per worker process and shortens queued
  searches (`bot.plan_seconds`): with one move waiting, Master's 6 s becomes
  3 s. Scale with the service's `WORKERS`, one per CPU.
- If the service fails or times out, the web server chooses the move itself
  with the time left.

Database connections:

- With one `DATABASE_URL` on Supabase's session-mode pooler (15 clients,
  shared by old and new servers during a deploy), run `WORKERS=1`.
- To run more web processes, set `DATABASE_URL` to the transaction-mode pooler
  (port 6543) and `DATABASE_SESSION_URL` to the session-mode pooler. Only the
  event listener (`LISTEN`) needs a session; advisory locks are
  transaction-scoped and work on either.

Required production configuration:

```text
DATABASE_URL=postgresql://...
```

Analysis service configuration (wired automatically by `render.yaml`):

```text
ANALYSIS_SERVICE_URL=host:port or https://...
ANALYSIS_SERVICE_SECRET=...
ANALYSIS_CACHE_TTL=2592000
# on the service
WORKERS=1            # one per CPU
BOT_CONCURRENCY=1    # bot searches per worker process
ANALYSIS_CONCURRENCY=2
```

Optional, for more than one web process:

```text
DATABASE_URL=postgresql://...:6543/...           # transaction-mode pooler
DATABASE_SESSION_URL=postgresql://...:5432/...   # session-mode pooler
```
