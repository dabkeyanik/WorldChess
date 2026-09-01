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

CPU-heavy analysis can run in the web process, or through the optional
stateless `ANALYSIS_SERVICE_URL`. The web application caches identical
variant-aware positions in PostgreSQL, so review navigation reuses completed
work and a separate analysis container does not need database credentials.

Required production configuration:

```text
DATABASE_URL=postgresql://...
```

Optional analysis-service configuration remains unchanged:

```text
ANALYSIS_SERVICE_URL=https://...
ANALYSIS_SERVICE_SECRET=...
ANALYSIS_CACHE_TTL=2592000
```
