# Analysis deployment

WorldChess separates latency-sensitive gameplay from CPU-heavy analysis.

## Services

- The main API owns authentication, matchmaking, authoritative moves and game
  persistence. It uses `REDIS_URL` for queues, locks, notifications and cached
  analysis results.
- The analysis service is stateless and runs the exact country-variant engine.
  Build it with `Dockerfile.analysis` and expose port `8000`.
- Position and review responses are cached in Redis from a hash of the complete
  persisted engine state. Reopening a move therefore does not repeat the search.

## Environment

Set these on the main API:

```text
REDIS_URL=rediss://default:...@...upstash.io:6379
ANALYSIS_SERVICE_URL=https://your-analysis-service.example.com
ANALYSIS_SERVICE_SECRET=<a long random value>
```

Set the same `ANALYSIS_SERVICE_SECRET` on the analysis service. The analysis
container does not need database or Redis credentials.

`ANALYSIS_CONCURRENCY` defaults to `2`, preventing a burst of browser prefetch
requests from exhausting a small instance's memory. Review calls have a
120-second gateway timeout; interactive positions retain a 20-second timeout.

If `ANALYSIS_SERVICE_URL` is unset, local development uses an in-process
fallback. Production should set it so deep searches cannot consume gameplay
workers. `ANALYSIS_CACHE_TTL` defaults to 30 days.

## Resource behavior

The analysis container uses one process intentionally. The engine already uses
bounded search budgets; horizontal replicas provide concurrency without each
small instance multiplying Python memory. The main API can continue using
multiple workers because it no longer performs production analysis locally.
