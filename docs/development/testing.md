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

API tests live flat in `services/api/tests/` and are named after the feature package (`test_library_search.py`, `test_spools_ledger.py`) or the core module (`test_jobs.py`); `check:changed` selects them by that prefix. Fixtures: `session` (one open transaction), `session_factory` (for code that commits), `client` (HTTP, sign-in off) and `handover_fixtures`.
