# World Chess Project Audit

Updated: 2026-08-04

## Scope reviewed

Every maintained project file was inventoried and reviewed: root documentation and Docker configuration; all backend application, model, API, setup, dependency, and test files; all frontend components, styles, utilities, types, build configuration, setup scripts, and public piece documentation. Generated dependencies, build output, Git internals, and binary presentation assets were excluded from source review.

## Architecture summary

- React/Vite owns navigation, lobby state, live game rendering, local identity, and SSE reconnection.
- FastAPI exposes session, matchmaking, social, auth, and game endpoints.
- `GameEngine`, `ChessBoard`, and country rule classes are authoritative for moves.
- Postgres persists sessions, profiles, ratings, friends, invites, and game history.
- Redis provides matchmaking, SSE notifications, tickets, and background-task leadership.
- Render/Docker builds the frontend and runs four Uvicorn workers in production.

## Completed in this audit

### Critical game reliability

- Prevented a repeated ready/start request from replacing a live engine and resetting the board.
- Disabled the unauthenticated legacy direct-start endpoint.
- Reconciled clock- and bot-ended engines with the session lifecycle.
- Reset abandonment timestamps when play actually begins.
- Made abandonment checks use authoritative Postgres heartbeat data across workers.
- Rejected heartbeats from players outside the session.
- Kept the client game alive through SSE outages, with background polling and indefinite reconnect.
- Added a recoverable React crash boundary instead of leaving a blank application.

### Rules and bot

- Prevented promotion to illegal types such as king or pawn.
- Made all engine legal-move helpers apply defensive country vetoes consistently.
- Improved bot evaluation with central control, development, mobility, and capture pressure.
- Retained deterministic immediate-win detection and iterative deepening.

### Security and operations

- Bound ranked queue join/status/leave operations to the authenticated account ID.
- Added request IDs, duration logs, exception logs, and dependency-aware readiness checks.
- Logged rating failures instead of silently swallowing them.
- Made the Supabase JWKS project URL configurable.
- Replaced predictable friend-code randomness with `secrets`.
- Added the missing production `python-dotenv` dependency and removed an unused AI SDK.

### UI and accessibility

- Made the global home/header navigation sticky and mobile-safe.
- Added visible connecting/reconnecting status without ejecting the player.
- Converted board squares to keyboard-focusable, labelled controls.
- Added visible keyboard focus styling.
- Added a crash diagnostic users can copy for developers.

### Maintenance

- Added regression tests for abandonment, timeout detection, and engine reset prevention.
- Corrected zero-value rating history serialization.
- Removed a duplicate workspace folder entry and corrected custom-piece documentation.

## Remaining priority roadmap

### P0 — integrity and data consistency

1. Introduce private per-seat session credentials. Player IDs are currently identifiers, not secrets; guest actions need a server-issued seat token so spectators cannot impersonate a player.
2. Add distributed per-session mutation locks or optimistic session versions. Multiple workers can still race if two mutating requests for one session arrive simultaneously.
3. Replace Python pickle session engine persistence with a versioned, validated schema. Pickles are fragile across code releases and unsafe if database contents are compromised.
4. Add database migrations rather than running table alterations during every application startup.

### P1 — game correctness and test depth

1. Build matchup tests for every country pair, not only isolated country mechanics.
2. Add explicit terminal reasons: royal capture, explosion, resignation, timeout, abandonment, draw, and no-legal-move draw.
3. Add deterministic rule RNG seeds for Colombia targets and random country assignment so incidents and replays can be reproduced.
4. Add invariant/property tests: one piece per square, valid positions, correct turn changes, royal-state validity, and serialization round trips.
5. Decide and document how special attacks affect castling safety and multi-attacker rules; the current base-board attack detector does not model every country-specific attack.

### P1 — product experience

1. Replace the crowded always-visible theme/upload toolbar with a compact settings drawer.
2. Add a focused onboarding match that explains each selected country rule contextually.
3. Show end reasons and a concise move/event timeline for explosions, poison, nesting dolls, and Cartel Boss events.
4. Add sound controls, reduced-motion support, color-blind board palettes, and board/piece size settings.
5. Add a network quality indicator, manual reconnect action, and user-facing incident/reference ID on failed API actions.

### P2 — bot and competitive play

1. Add country-specific evaluation terms and tactical handling for blast radius, poison, protected pieces, and secret objectives.
2. Add a transposition table, position hashing, quiescence search, and seeded tie-breaking.
3. Run bot-vs-bot matchup simulations to find unbalanced countries and nonsensical strategies.
4. Add configurable clocks and increment, challenge settings, and rematch color/country options.

### P2 — engineering quality

1. Add frontend unit/component tests and end-to-end tests for create → join → ready → play → reconnect → finish.
2. Add CI for backend tests, TypeScript build, linting, dependency audit, and Docker build.
3. Split `api.py`, `App.tsx`, `GameBoard.tsx`, and the large CSS files into domain-focused modules.
4. Centralize API error formatting and modal primitives; several components currently suppress errors.
5. Add metrics for active games, move rejection rates, reconnects, abandonment, bot latency, and rating failures.

## File-by-file disposition

- Root docs/config: README and piece docs needed environment and behavior corrections; Docker depends on production dependency completeness; artist assets remain product references.
- Backend entry/state/auth: startup coupling, readiness, configurable Supabase identity, Redis/Postgres failure visibility, and CORS production policy are the main concerns.
- Backend APIs: session lifecycle and ranked identity received fixes; endpoint splitting, seat credentials, mutation locking, and uniform authorization remain.
- Backend models: engine/session consistency received fixes; serialization, deterministic randomness, matchup invariants, and attack semantics remain.
- Backend tests/setup: country coverage is a good base; integration, concurrency, serialization, and end-to-end coverage remain. Setup should install development requirements when requested.
- Frontend app/API/types: reconnect survival received fixes; identity credentials, centralized errors, routing, and smaller state domains remain.
- Frontend components/styles: board accessibility and crash recovery received fixes; modal focus management, reduced motion, responsive simplification, and design-system consolidation remain.
- Frontend build/public utilities: configuration is serviceable; offline font fallbacks, asset validation, object-URL cleanup, and automated tests remain.

