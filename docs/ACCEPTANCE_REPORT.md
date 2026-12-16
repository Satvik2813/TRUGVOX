# Acceptance report — 2026-12-16

Full product acceptance: NOT PASSED. Local operations, exports, privacy and mocked adapters verified with the automated Python suite; initial cloud migration tested separately in embedded PostgreSQL.

Commands:

```powershell
.\.venv\Scripts\python -m pytest -q --basetemp=.test-tmp-7
.\.venv\Scripts\python -m compileall -q backend scripts
node --check web/operations.js
node tools/test-rls.mjs
```

Actual output: [test-output.txt](test-output.txt). Twenty-one tests passed, with one Starlette/AnyIO deprecation warning. Coverage includes intake/restart, idempotency, auth and throttling, review conflicts/audits, audio preservation, CSV formula protection, evidence/taxonomy validation, unavailable inference, incident transitions, CSV import/search/analytics/jobs, leased queue recovery/backoff/conflicts, backup/restore, report date validation, host/origin protections and security headers.

Browser checks: logged into the actual loopback app with its local operator token; verified empty dashboard totals, review filter controls and store analytics empty states. No fake records seeded. The live dashboard remains open for user review. Full intake-to-incident browser interaction has not yet been tested; corresponding APIs have automated tests.

Failures encountered and resolved: initial pytest Windows temp-directory permissions (explicit basetemp); Windows backup temporary database handle retained (explicit connection closing). Browser checking revealed a CSS hidden/layout collision; a global hidden attribute rule now enforces panel visibility.

Not verified: machine-level airplane-mode acceptance, external integrations, concurrent load, process-kill recovery, production cloud Auth/RLS, official model metrics, organizer evaluator, all 65 stress scenarios, clean installation on another machine. A test blocks socket.create_connection during the exercised intake/restart path; this is not full network isolation.

Third-pass checks add redaction/original preservation, real XLSX readback/formula prevention, PDF generation/glyph rejection, mocked provider request formats and offline guards, sanitized provider errors, Drive/Sheets replay lookup, Supabase conflict handling, and truncated WAV rejection. See latest test-output.txt for the actual updated count. Separate RLS output is in rls-test-output.txt; PGlite uses auth stand-ins and is not hosted Supabase acceptance. Browser export requests returned HTTP 200 and updated settings rendered; the local service remains running and unlocked.

See SECURITY.md, CLOUD_CONTRACT.md and LOCAL_WORKFLOWS.md for known limitations. No model, official classification score, live cloud integration or full completion is claimed.

