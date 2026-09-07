# MVC architecture

WorldChess uses MVC across its API and browser application while retaining thin
compatibility entry points for stable imports.

## Backend

- `app/models/` contains the chess domain, country rules, users and sessions.
- `app/controllers/` contains FastAPI request validation and HTTP controllers.
- `app/services/` contains bot play, analysis search and analysis orchestration.
- `app/repositories/` contains PostgreSQL coordination and cache persistence.
- `app/state.py` is the composition root that constructs shared dependencies.
- Root modules such as `app/api.py` are compatibility aliases only; new code
  imports the MVC package directly.

Controllers may call services and models. Services may call models and
repositories, but models must not import controllers or browser concerns.

## Frontend

- `src/models/` contains TypeScript domain contracts and pure chess helpers.
- `src/views/` contains React presentation components and their styles.
- `src/controllers/` owns application state, routing and user-flow orchestration.
- `src/services/` contains HTTP, Supabase and asset-loading gateways.
- `src/App.tsx` is a stable compatibility entry point for Vite.

Views receive state and callbacks from controllers. Network access is isolated
behind services, and service payloads use the shared model types.
