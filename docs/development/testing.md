# Testing

Test observable behaviour and failure modes. No placeholder or source-text tests.

| Change | Verification |
| --- | --- |
| Domain rule (grams, time, allocation) | Focused test with boundary cases; the handover's worked examples are the reference values |
| Planner | Compare with plain enumeration on tiny inputs; check the "cases worth automating" in the fixtures README |
| Persistence/migration | PostgreSQL test (`@pytest.mark.postgres`, `FILAMENTRY_TEST_DATABASE_URL`) |
| Import | The synthetic 3MF/STL fixtures plus hostile archives: traversal, expansion, external XML |
| Observation and alerts | The replay, delivered twice and after a restart |
| AI | The fake provider, plus AI off and AI failing |
| API contract | Authorization, validation, errors, OpenAPI drift |
| UI | Component checks for complex state; a browser check of the flow |

Use synthetic data only. Run focused checks while iterating (`npm run check:changed`); CI runs the whole matrix. Report exact commands and what was skipped.

`check:changed` runs a pytest step with many files in up to 4 containers side by side and names each failing test in its summary. With `--postgres` every part gets its own database on the one disposable PostgreSQL, so a test must not rely on anything the whole server shares. `CHECK_PARTS` changes the number of parts (1 turns splitting off, for a machine short of memory or to rule out load); `CHECK_SLOTS` (default 2) still limits how many checks run at once.

API tests live flat in `services/api/tests/` and are named after the feature package (`test_library_search.py`, `test_spools_ledger.py`) or the core module (`test_jobs.py`); `check:changed` selects them by that prefix. Fixtures: `session` (one open transaction), `session_factory` (for code that commits), `client` (HTTP, sign-in off) and `handover_fixtures`.
