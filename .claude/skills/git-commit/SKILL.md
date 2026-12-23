---
name: git-commit
description: 'Create git commits in this repo using its Conventional Commits format (docs/development/commits.md). Use whenever committing changes, writing a commit message, or when the user says "commit" or "/git-commit". Analyzes the diff, stages logically grouped files, picks type and scope, and commits. Never commits to main or dev.'
allowed-tools: Bash
---

# Git Commit

The format is owned by [`docs/development/commits.md`](../../../docs/development/commits.md): read it if you haven't this session. This skill adds the repo's safety rules and the workflow.

## Repo rules (non-negotiable)

- **Never commit directly to `main` or `dev`.** They only change through a PR. Work happens on a branch created from `dev` (see the `conventional-branch` skill). The guard hook blocks it anyway.
- **Commit only when the user (or your brief) asks.** Pushing your own work branch is fine (see "Git" in `CLAUDE.md`); never push `main` or `dev`.
- **Never** change git config, skip hooks (`--no-verify`), force-push, or amend/rewrite already-pushed commits.
- **Never commit secrets or private data**: `.env`, credentials, tokens, printer access codes or serials, private network addresses, personal model files, database dumps. Tests and fixtures use synthetic data only. If such a file is staged, stop and warn the user.
- Respect `.gitignore`; never force-add (`.agents/` planning files and local worktree files stay out).

## Message format (summary of commits.md)

```
type(scope): short description

[optional body: why, consequences, migration steps; wrapped at 72 chars]

Co-Authored-By: <the trailer given by the harness>
```

- Imperative, lowercase start, no trailing period, about 72 characters or fewer.
- Several related changes in one commit: separate them with commas after one prefix (`feat(library): add 3MF import, validate archive limits`).
- A feature or fix includes its tests and docs in the same commit.
- Breaking public change: `!` after type/scope plus a `BREAKING CHANGE:` footer with migration guidance.
- End with the attribution trailer from the current system instructions.

### Scopes

| Scope       | Area                                                        |
| ----------- | ----------------------------------------------------------- |
| `web`       | `apps/web` (shell, shared UI)                               |
| `api`       | `services/api` (app core, auth, shared code)                |
| `library`   | Models, revisions, files, import and previews               |
| `spools`    | Filament inventory, weigh-ins and the ledger                |
| `planner`   | Projects, plates, scheduling and reservations               |
| `printer`   | Observer plugins, attempts, camera and alerts (read-only)   |
| `ai`        | AI provider, controls, search, tagging and detection        |
| `activity`  | Action history                                              |
| `infra`     | Compose files, Dockerfiles, `infra/`, `scripts/`, `tools/`  |
| `ci`        | `.github/`                                                  |
| `claude`    | `CLAUDE.md`, `.claude/` (agents, skills, hooks, settings), `docs/workflows/` |

Omit the scope for truly repo-wide changes (`docs: clarify local setup`). Propose a new scope to the user rather than inventing one silently.

## Workflow

1. **Check where you are**: `git branch --show-current` and `git status --porcelain`. On `main` or `dev`: stop and offer a work branch.
2. **Analyze the diff**: `git diff --staged` (or `git diff`), and `git log --oneline -10` to match the existing style.
3. **Stage deliberately**: specific paths (`git add path/to/file`), never blindly `git add -A`. One coherent change per commit; split unrelated changes and tell the user. Re-check `git diff --staged`.
4. **Commit** with a heredoc so multi-line messages survive:

   ```bash
   git commit -m "$(cat <<'MSG'
   feat(spools): add quick weigh-in

   Co-Authored-By: <attribution trailer>
   MSG
   )"
   ```

5. **Verify and report**: `git log --oneline -3`, `git status -sb`. Report the hash and header and whether the branch is ahead of its remote.

If a git hook fails: fix the underlying issue and create a **new** commit; don't bypass the hook.
