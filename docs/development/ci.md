# CI

`.github/workflows/ci.yml` runs on pull requests into `dev` or `main`, on pushes to them, and by hand.

- It uses the same `development` images and commands as `npm run check:changed`, but on everything.
- Required check names stay stable; no path filters on the whole workflow, and no placeholder successes.
- Read-only repository permission, synthetic values from `.env.example`, disposable Compose projects that are removed afterwards. CI never deploys.
- Branch protection is configured on GitHub, not in the workflow file.

When an application area gets its first code, the same change adds its CI job.
