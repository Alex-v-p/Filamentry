# Container-first development

From the root, `./scripts/up-dev` starts the hot-reloading development stack; `./scripts/make-backups-folder && docker compose -f compose.yaml -f compose.dev.yaml --env-file .env up --build` starts the production-style stack on local ports (`compose.yaml` alone publishes none; installing for real use is in the [README](../../README.md)). In a worktree use `npm run wt:up -- <name>`. Add `--profile demo` to the production-style stack for the synthetic printer.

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
- The file reader is kept from other processes' memory and environment with Landlock. On a host without Landlock the worker logs one warning, and the reader can then read the environment of other processes of its user, such as the health check.
- `postgres`, `mock-printer` and other infrastructure stay on the internal network; published ports bind to loopback by default.
- Separate volumes for the database, original files, derived files, kept camera pictures and caches, so each can be backed up or cleared on its own.
- A fresh demo needs no NAS mount, printer or AI node.
- The folder for backups (`FILAMENTRY_BACKUPS_PATH`, `./backups` by default) must exist before the first start: Docker would make it as root, and `scripts/backup` couldn't write in it. `up-dev` and `wt:up` make it with `scripts/make-backups-folder`.
- Example values live in `.env.example`; real credentials never enter Git or images. Locked dependencies, pinned images, health checks and graceful shutdown.

Use a unique Compose project for tests and remove only what the current run created. If Docker is unavailable, report the blocked checks.

## Running it

- **Database rights.** The migrations create the PostgreSQL extensions `pg_trgm` (search) and `btree_gist` (one spool per slot at a time). The Compose database user may do that. With your own server, give the user `CREATE` on the database, or let an administrator create both extensions first.
- **Forgotten password.** `docker compose exec api python -m filamentry.auth.reset` clears the password, signs out every device and prints a new one-time setup code (or asks for the one in `FILAMENTRY_AUTH_SETUP_TOKEN`). Nothing else changes.
- **Ollama and the cloud.** Ollama can answer with hosted models through its local address, so a local address alone does not prove that data stays at home. The app refuses model names that end in `cloud`. Also switch the feature off on the Ollama machine: `OLLAMA_NO_CLOUD=1`, or `"disable_ollama_cloud": true` in `~/.ollama/server.json` ([Ollama's FAQ](https://docs.ollama.com/faq)).

## Commands inside a container

Build the tooling image once (`docker build --target development -t filamentry-api-check -f services/api/Dockerfile .`), then mount the folder you want to change. Docker Desktop only shares folders under your home directory.

```bash
# Dependencies: edit pyproject.toml or package.json, then lock
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD/services/api:/w" -w /w ghcr.io/astral-sh/uv:0.14.0-python3.14-trixie-slim uv lock
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/r" -w /r/apps/web node:24.24.0-trixie-slim npm install --package-lock-only

# The API contract, then the web types
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD/services/api:/app/services/api" filamentry-api-check python scripts/generate_openapi.py
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD/services/api/openapi:/app/services/api/openapi:ro" -v "$PWD/apps/web/src:/app/apps/web/src" filamentry-web-check npm run api:generate
```
