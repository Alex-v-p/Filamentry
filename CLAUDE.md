# CLAUDE.md

## What we're building

Filamentry is a private, self-hosted web app for one owner: a refined 3D model library, a filament tracker, a print scheduling tool and a **read-only** printer monitor (ELEGOO Centauri Carbon 2 first). The model library is the main reason to open the app. Stack: Angular web UI with Tailwind CSS (`apps/web`, npm), one modular Python API plus a worker (`services/api`, uv, FastAPI, SQLAlchemy, Alembic, PostgreSQL), all run with Docker Compose (see `README.md`).

## Doc map

Start at [the context map](docs/README.md); read the relevant doc **section**, not every doc. Each requirement has one owning document: link to it, don't copy it.

| Need                              | Document                                                                                    |
| --------------------------------- | ------------------------------------------------------------------------------------------- |
| How a session or a long run works | `docs/workflows/quick-changes.md`, `docs/workflows/orchestration.md` (see "Session modes")  |
| Owner decisions and boundaries    | `docs/handover/OWNER.md` (wins over the other handover docs)                                |
| What a feature must do            | `docs/handover/PRODUCT.md`, `docs/handover/PLATFORM.md`                                     |
| Printer, import, planning rules   | `docs/handover/ENGINEERING.md`                                                              |
| Test data and the replay mock     | `docs/handover/MOCK.md`, `docs/handover/fixtures/README.md`                                 |
| Module layout and shared rules    | `docs/architecture/README.md`                                                               |
| Build/run, verification, CI       | `docs/development/containers.md`, `testing.md`, `ci.md`                                     |
| Commit messages                   | `docs/development/commits.md`                                                               |
| Local task plans (gitignored)     | `.agents/`, `.claude/crew/` (search with `rg --hidden --no-ignore -g '!.git/**'`)           |

## Boundaries

- **The printer is read-only, for the owner and for AI.** No endpoint, adapter method, job or AI tool may start, pause, stop, move, heat, upload to or configure a printer. A plan is advice, never a dispatch queue.
- Keep work within the user's scope and preserve unrelated changes.
- **One modular API.** A feature module owns its tables and rules; other modules call its public service functions, never its tables or internals.
- **Unknown stays unknown.** Missing grams, times or states are never stored or shown as 0, done or failed. Estimated, measured, stale and simulated values stay distinguishable.
- **Exact quantities.** Grams are fixed-precision decimals, durations integer seconds, instants UTC (local days in Europe/Brussels).
- **Replays are harmless.** The same event, attempt or request processed twice changes nothing the second time.
- **AI proposes, the owner decides.** AI output is a suggestion until accepted; owner edits survive reruns; deterministic code owns grams, schedules and allocation. No cloud fallback. Everything else works with AI off.
- **This repository is public.** Synthetic data only: no secrets, printer access codes or serials, private network addresses, personal model files, dumps or camera frames in Git, images, logs or chats.
- Update the owning doc when behaviour or boundaries change. User-visible changes go in `CHANGELOG.md` (Unreleased).
- When code relies on an open question, mark it `ASSUMPTION(<id>): <what we assumed>`.

## Containers

- Builds, dev servers, dependency installs/locks, generators and migrations run in Docker containers (`docs/development/containers.md`). Tests may run on the host with isolated dependencies; the app and infrastructure they target run in containers. Git, editing, search and doc checks run on the host.
- The full dev stack: `./scripts/up-dev` (main checkout) or `npm run wt:up -- <name>` (a worktree's own stack).
- **At most 5 dev stacks at once** on Alex's machine, across all sessions and agents.
- **Docker is shared.** Use a unique Compose project per worktree or test run (`wt.mjs` and `check-changed.mjs` do this). Never stop, reuse or remove the developer's own stack, containers or volumes, or another agent's.

## Checks

- **While working: only `npm run check:changed`** (from the repo or worktree root). It builds the CI tooling images for the touched areas and runs the scoped checks in containers: Prettier, the API-client drift check and the touched tests for `apps/web`; Ruff, mypy, the matching non-PostgreSQL pytest files, the OpenAPI drift check and the single-Alembic-head check for `services/api`; Compose validation; the hook and script tests. A slice passes against its base: `npm run check:changed -- --base <sha>`. Add `--postgres` when persistence changed, `--build` for the web production build.
- **No full matrix locally** (`npm run check` + `npm test` for all of web, full pytest suites) unless Alex asks. CI (`.github/workflows/ci.yml`) runs everything on every push to a PR into `dev` or `main`, drafts included, so push rarely.
- **Generated files**: the web API client (`apps/web/src/app/core/api/generated/`), the committed OpenAPI file (`services/api/openapi/`) and lockfiles are generated; the guard hook blocks hand edits. Regenerate with `scripts/generate_openapi.py` and `npm run api:generate`, in containers.
- Report actual commands and results, and the checks you did not run. Never claim a tool works that you didn't run.

## Done means

- Before saying a feature is done, use it in the browser (the worktree's stack, browser pane) as a non-technical user would, with synthetic data. In an orchestrated run a `smoke-checker` agent does this and reports pass/fail.
- Every hand-off ends with an explicit **"Not verified:"** list.

## Human readability

- Write code for a reviewer seeing the file for the first time: clear control flow and descriptive names over compact expressions or abbreviations.
- Separate imports, declarations, state, computed views, lifecycle setup and methods with blank lines. Inside methods, separate distinct steps with a blank line, not every statement.
- Keep HTML elements and Angular control-flow blocks visually distinct: nested content on its own indented lines, blank lines between meaningful sections, no chained closing/opening tags or isolated angle brackets. Follow the configured formatter (Prettier for `apps/web`, Ruff for Python).
- One declaration per statement. Name nontrivial data shapes; extract a small helper when it makes a dense expression readable. No layers or abstractions just to shorten a file.
- Short comments for non-obvious assumptions, invariants, units, ordering or workarounds: say why, don't repeat the code.
- Keep reusable UI styles and theme tokens easy to find with section labels; keep large fixture data visibly separate from logic.
- Don't hand-format generated files, lockfiles or vendor code. Check formatting changes for altered text spacing, Angular bindings and responsive layouts.

## Working

- **Plan mode** only for multi-slice work (features, refactors, anything spanning several slices). Small fixes and UI tweaks: a 2–3 line summary, then straight to work.
- **Parallelism**: run 6–8 agents at once for most features (more when Alex asks), split by file ownership: one writer per file, including contracts, generated clients, lockfiles, migrations, tests and docs. Before two agents work in related areas, the plan names which one builds the shared piece; the others use its contract.
- **Review**: substantive behaviour, contract, migration, security, ledger or planner changes get an independent `reviewer`. Small obvious edits don't need a team.
- **Worktrees**: never work in the main checkout. Create each with `npm run wt:new -- <name> [--branch <type/name>] [--up]` (fresh `origin/dev`, `.env` from `.env.example`, own Compose project, database and port slot). Remove it with `npm run wt:rm -- <name> [--delete-branch]` when done. When you hand Alex a URL, say which branch, commit and Compose project it runs against.
- **Status**: long runs post a one-line status at each milestone or wave, and send a push notification (PushNotification tool) when done or blocked on Alex.

## Unattended runs

Alex starts unattended runs in bypass/auto permission mode. Agents never edit `.claude/settings*.json` permissions (the guard hook asks Alex) and never touch the guard's secret rules: `.env` stays unreadable in every run. When Alex says the run is unattended:

- **No questions.** Pick the proposed default (or the safest reasonable one) and log each choice under "Open questions" in a doc Alex names (or a `<!-- delete-before-merge -->` notes file on the branch), with the alternative.
- Commit, push your own work branches and open draft PRs into `dev` freely. **Never merge a PR.**

## Session modes

The SessionStart hook (`.claude/hooks/session-mode.mjs`) loads the workflow and names the mode; if there is no "Session mode:" line in your context, read the file yourself.

- **Local** (desktop app, VS Code, CLI): [`docs/workflows/quick-changes.md`](docs/workflows/quick-changes.md).
- **Web app** (`CLAUDE_CODE_REMOTE=true`), or a local session asked to orchestrate: [`docs/workflows/orchestration.md`](docs/workflows/orchestration.md).

Subagents follow their own definition in `.claude/agents/` plus this file.

## Agents, skills, hooks and scripts

- **Agents** (`.claude/agents/`): `Explore` (Haiku, search), `implementer` (Sonnet, one slice), `reviewer` (Opus, read-only review), `test-runner` (Haiku, checks), `drift-checker` (Haiku, Markdown-only doc fixes), `ux-evaluator` (Opus, rendered UI), `smoke-checker` (Sonnet, done check in the browser). An implementer that fails its checks twice is re-run with `model: "claude-opus-5-6"`.
- **Skills** (`.claude/skills/`): `git-commit`, `conventional-branch`, `create-pr`, `parallel-slices`. User-level `simple-ux` (what goes on a screen) and `polished-ui` (how it looks) for UI work; the approved design in `docs/design/` wins where they differ.
- **Hooks** (`.claude/hooks/`): `session-mode`, `guard` (blocks `.env` access and environment dumps, forced adds, commits to `main`/`dev`, skipped git hooks, pushes to `main`/`dev`, force-pushes and hand edits to generated files; asks before PR merges, `gh pr ready`, workflow runs and permission-settings edits), `format` (Prettier for `apps/web`, Ruff via `uvx` for Python, when available), `docs-only` (drift-checker's edit limit). Tests: `node --test .claude/hooks/guard.test.mjs`.
- **Scripts**: `scripts/wt.mjs` (`npm run wt:new|wt:rm|wt:list|wt:up|wt:down`), `scripts/check-changed.mjs` (`npm run check:changed`). The root `package.json` only holds these scripts; the web app's dependencies live in `apps/web`.

## Git

- Use the `git-commit`, `conventional-branch` and `create-pr` skills. Commit format: `type(scope): short description` (`docs/development/commits.md`). Work branches come from `dev`.
- You may push your own work branches and open **draft** PRs into `dev` without asking. Never push to `main` or `dev`, never force-push, never merge PRs, never `gh pr ready`. "Merge into dev" always means via a PR; `main` takes PRs from `dev`.
- Temporary work docs start with `<!-- delete-before-merge -->` and are deleted before the branch merges.
