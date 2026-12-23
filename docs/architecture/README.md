# Architecture

One Angular app, one modular Python API, one worker from the same image, and PostgreSQL. A personal, single-owner app doesn't need separately deployed services; module boundaries keep the parts independent.

```
apps/web/                      Angular + Tailwind CSS
  src/app/core/                API client (generated), auth, shell
  src/app/shared/              design tokens and shared UI components
  src/app/features/<feature>/  one folder per destination
services/api/
  src/filamentry/<module>/     feature modules
  migrations/                  Alembic, one head
  openapi/api-v1.json          committed contract, source of the web client
tools/mock-printer/            containerised handover replay (test tool, loopback/internal only)
infra/                         reverse proxy and database helpers
```

## Modules

| Module | Owns |
| --- | --- |
| `core` | Settings, database session, errors, clock, IDs, job queue |
| `auth` | Single-password sign-in, sessions, rate limiting, CSRF |
| `activity` | Append-only action history with correlation and actor |
| `library` | Models, revisions, sources, tags, collections, stored files, search |
| `imports` | Bounded STL/3MF parsing, plates, slices, previews, watched folders |
| `spools` | Physical spools, weigh-ins, slot assignments, reservations, the ledger |
| `planner` | Projects, constraints, feasibility, schedule revisions, replanning |
| `printer` | Observer plugin interface, providers, observations, attempts, camera |
| `alerts` | Incidents and the local event inbox |
| `ai` | Provider adapter, controls, runs, proposals, detection |

## Rules

- A module exposes service functions; routes are thin. Other modules use those functions, never its tables.
- `imports` never imports `printer`. The observer interface has no method that changes printer state.
- Slow or failure-prone work (previews, scans, AI runs, observation) runs in the worker from a PostgreSQL-backed job queue. Jobs are safe to deliver twice.
- Every meaningful change writes its activity event in the same transaction. Consequential requests carry an idempotency key.
- Original files are stored by content hash and never modified. Derived files live in a separate volume and can be rebuilt.
- AI uses an OpenAI-compatible endpoint chosen in configuration, or the fake provider. There is no fallback between them.
- The CC2 provider is off by default and labelled unverified until the owner has tested it on the real printer.
