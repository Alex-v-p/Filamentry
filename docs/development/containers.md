# Container-first development

From the root, `./scripts/up-dev` starts the hot-reloading development stack; `docker compose --env-file .env up --build` starts the production-style stack. In a worktree use `npm run wt:up -- <name>`.

| Activity | Where |
| --- | --- |
| Git, editing, search, documentation checks | Host allowed |
| Application dependency installation/locking and generators | Container |
| Builds, dev servers, API, worker, migrations | Container |
| PostgreSQL | Container |
| Tests | Host or container |

## Compose conventions

- Services: `web` (container port 8080), `api` (8000), `worker`, `migrate` (one-shot), `postgres`, and `mock-printer` in development and demo use.
- `compose.yaml` holds the portable topology, `compose.dev.yaml` publishes local ports, `compose.develop.yaml` adds development targets, hot reload and source mounts. `scripts/wt.mjs` and `scripts/check-changed.mjs` rely on these file and service names, and on a `development` target in `apps/web/Dockerfile` and `services/api/Dockerfile` with the repository root as build context.
- Migrations run in the one-shot `migrate` service before the API and worker start, never in every replica.
- `postgres`, `mock-printer` and other infrastructure stay on the internal network; published ports bind to loopback by default.
- Separate volumes for the database, original files, derived files and caches, so each can be backed up or cleared on its own.
- A fresh demo needs no NAS mount, printer or AI node.
- Example values live in `.env.example`; real credentials never enter Git or images. Locked dependencies, pinned images, health checks and graceful shutdown.

Use a unique Compose project for tests and remove only what the current run created. If Docker is unavailable, report the blocked checks.
