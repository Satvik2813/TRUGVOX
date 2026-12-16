# Acceptance report — 2026-12-16

Full product acceptance: NOT PASSED. Local operations implementation verified with 13 automated tests.

Commands:

```powershell
.\.venv\Scripts\python -m pytest -q --basetemp=.test-tmp-4
.\.venv\Scripts\python -m compileall -q backend scripts
node --check web/operations.js
```

Actual output: [test-output.txt](test-output.txt). Thirteen tests passed, with one Starlette/AnyIO deprecation warning. Coverage includes intake/restart, idempotency, auth and throttling, review conflicts/audits, audio preservation, CSV formula protection, evidence/taxonomy validation, unavailable inference, incident transitions, CSV import/search/analytics/jobs, leased queue recovery/backoff/conflicts, backup/restore, report date validation, host/origin protections and security headers.

Browser checks: logged into the actual loopback app with its local operator token; verified empty dashboard totals, review filter controls and store analytics empty states. No fake records seeded. The live dashboard remains open for user review. Full intake-to-incident browser interaction has not yet been tested; corresponding APIs have automated tests.

Failures encountered and resolved: initial pytest Windows temp-directory permissions (explicit basetemp); Windows backup temporary database handle retained (explicit connection closing). Browser checking revealed a CSS hidden/layout collision; a global hidden attribute rule now enforces panel visibility.

Not verified: machine-level airplane-mode acceptance, external integrations, concurrent load, process-kill recovery, production cloud Auth/RLS, official model metrics, organizer evaluator, all 65 stress scenarios, clean installation on another machine. A test blocks socket.create_connection during the exercised intake/restart path; this is not full network isolation.

See SECURITY.md and LOCAL_WORKFLOWS.md for known limitations. Credential-independent implementation remains for provider adapters/migrations, more complete reporting/export, scoped authorization, PII protection and research tooling. No model, official classification score, cloud success or full completion is claimed.
