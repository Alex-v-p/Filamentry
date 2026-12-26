# Commit messages

Use this format:

```text
type(scope): short description
```

Scope is optional. Use the owning module or area, such as `library`, `spools`, `planner`, `printer`, `ai`, `web`, or `infra`.

| Type | Use for |
| --- | --- |
| `feat` | New user-facing capability |
| `fix` | Correcting incorrect behavior |
| `docs` | Documentation-only changes |
| `refactor` | Code restructuring without changing behavior |
| `test` | Test-only additions or corrections |
| `perf` | Performance improvements |
| `build` | Build tooling or dependency changes |
| `ci` | Continuous integration workflows |
| `chore` | Other maintenance |
| `style` | Formatting-only changes, not UI behavior |
| `revert` | Reverting an earlier commit |

- Use a concise imperative description: “add”, “fix”, “preserve”; no trailing period. Aim for about 72 characters or fewer in the subject.
- Keep each commit focused on one coherent change. A feature or fix includes its related tests and docs; do not split them just to use separate types.
- When a commit describes multiple related changes, separate them with commas: `feat(library): add 3MF import, validate archive limits`. Keep one type/scope prefix; put lengthy details in the body. Unrelated changes should remain separate commits.
- Add a body when useful to explain why, important consequences, or migration steps. Reference related issues when available.
- Mark breaking public changes with `!` after the type/scope and explain them in a `BREAKING CHANGE:` footer, including migration guidance.
- Choose the type by intent, not file extension. Commit types do not replace the changelog.
- Inspect staged changes before committing. Respect `.gitignore`; do not force-add local planning files unless the user requests it. Commit/push only when authorized.

Examples:

```text
feat(spools): add quick weigh-in
feat(library): add 3MF import, validate archive limits
fix(library): keep the original file when a preview fails
docs: clarify local setup
chore: remove unused configuration
test(planner): cover a failed plate and its retry
build(web): update Angular dependencies
```

Breaking change example:

```text
feat(api)!: rename the plate estimate fields

BREAKING CHANGE: `weight` is now `estimated_grams`. Regenerate API clients.
```
