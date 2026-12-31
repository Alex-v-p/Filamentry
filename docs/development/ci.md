# CI

`.github/workflows/ci.yml` runs on pull requests into `dev` or `main`, on pushes to them, and by hand.

- It uses the same `development` images and commands as `npm run check:changed`, but on everything.
- Required check names stay stable; no path filters on the whole workflow, and no placeholder successes.
- Read-only repository permission, synthetic values from `.env.example`, disposable Compose projects that are removed afterwards. CI never deploys.
- Branch protection is configured on GitHub, not in the workflow file.

Jobs: tooling checks, API checks (lint, types, migration head, contract), API tests, web checks, and a start of the production-style demo stack.

The API tests run as sixteen jobs side by side, "API tests (part 1 of 16)" to "(part 16 of 16)", each with its own disposable PostgreSQL. `scripts/api-test-part.mjs` gives each job its test files; to change the number of parts, change the matrix and the job name.

When an application area gets its first code, the same change adds its CI job.
