# Acceptance report — 2026-12-16

Emerging-issue detection verification passed 69 Python tests and the PostgreSQL migration harness. Fixtures covered two-record signals, footfall normalization, sparse and unclassified history, regional peers, the weekly cap, scoped evidence and the scoring cutoff. The restarted dashboard served the new view and its authenticated endpoint returned an empty results set with the current offline data. Official acceptance awaits organizer files and validated evaluation data.

Automated local inference verification passed 64 Python tests and the PostgreSQL migration harness. Fixtures exercised analysis after application restart, the missing taxonomy gate, invalid taxonomy and evidence, temporary model unavailability, retry backoff, expired lease recovery, and preservation of human reviews and original text. The production launcher remains gated on verified artifacts. The local dashboard health endpoint and updated assets were checked after restart.

Incident reconciliation verification passed 59 Python tests and the four-migration PGlite harness. Tests exercised administrator scope and HR access, both resolution choices, stale versions, later local edits, receipt replay, and intact cloud history. The restarted dashboard returned healthy in offline mode and served the incident reconciliation controls. Supabase HTTP was mocked.

Workspace write verification passed 56 Python tests and the three-migration PGlite harness. The tests covered durable incident history, validated prediction queueing, aggregate report publication, provider receipt replay, scopes and version conflicts. The restarted dashboard served the updated workspace queue panel and returned a healthy offline response. Hosted writes await an authorized Supabase project and credentials.

Latest reconciliation and session refresh check passed 50 tests with one existing dependency warning. The suite exercised stale local and remote versions, compare-and-swap after concurrent cloud edits, cloud review preservation, HR visibility, provider repair, OAuth refresh after a 401, proactive expiry refresh and rotating Supabase refresh tokens across restart. Provider calls were mocked. The restarted local server returned a healthy response and served the updated dashboard script.

Full product acceptance: NOT PASSED. Local operations, exports, privacy and mocked adapters verified with the automated Python suite; initial cloud migration tested separately in embedded PostgreSQL.

Commands:

```powershell
.\.venv\Scripts\python -m pytest -q --basetemp=.test-tmp-19
.\.venv\Scripts\python -m compileall -q backend scripts
node --check web/operations.js
node tools/test-rls.mjs
```

Actual output: [test-output.txt](test-output.txt). Forty-five tests passed, with one Starlette/AnyIO deprecation warning. Coverage includes intake/restart, idempotency, auth and throttling, review conflicts/audits, audio preservation, CSV formula protection, evidence/taxonomy validation, unavailable inference, incident transitions, CSV import/search/analytics/jobs, leased queue recovery/backoff/conflicts, backup/restore, report date validation, host/origin protections and security headers.

Browser checks: logged into the actual loopback app with its local operator token; verified empty dashboard totals, review filter controls and store analytics empty states. No fake records seeded. The live dashboard remains open for user review. Full intake-to-incident browser interaction has not yet been tested; corresponding APIs have automated tests.

Failures encountered and resolved: initial pytest Windows temp-directory permissions (explicit basetemp); Windows backup temporary database handle retained (explicit connection closing). Browser checking revealed a CSS hidden/layout collision; a global hidden attribute rule now enforces panel visibility.

Not verified: machine-level airplane-mode acceptance, external integrations, concurrent load, process-kill recovery, production cloud Auth/RLS, official model metrics, organizer evaluator, all 65 stress scenarios, clean installation on another machine. A test blocks socket.create_connection during the exercised intake/restart path; this is not full network isolation.

Third-pass checks add redaction/original preservation, real XLSX readback/formula prevention, PDF generation/glyph rejection, mocked provider request formats and offline guards, sanitized provider errors, Drive/Sheets replay lookup, Supabase conflict handling, and truncated WAV rejection. See latest test-output.txt for the actual updated count. Separate RLS output is in rls-test-output.txt; PGlite uses auth stand-ins and is not hosted Supabase acceptance. Browser export requests returned HTTP 200 and updated settings rendered; the local service remains running and unlocked.

See SECURITY.md, CLOUD_CONTRACT.md and LOCAL_WORKFLOWS.md for known limitations. No model, official classification score, live cloud integration or full completion is claimed.



Fourth-pass checks cover local store/region/HR access for read endpoints, aggregates, exports and direct IDs; write-role restrictions, revoked-token rejection and actor audits. Delivery checks cover immutable snapshots, ordering, disabled mode, retries, exhausted-failure administration, lease expiry and restart recovery, stale-worker rejection, conflicts and lost-response readback. scripts/worker.py --once reported DISABLED on the actual unconfigured runtime.

UI adaptation: RetailPulse source and saved screenshots inspected; desktop 1440px, mobile 390px and light/dark layouts verified in browser. Added API tests for scope-aware overview filters/counts, empty states and asset routes. Existing API suite and embedded PostgreSQL checks remain passing; see current command output. No populated-record browser E2E or live cloud acceptance claimed. Local service remains running on 127.0.0.1:8000.


Google/transcription pass: 45 Python tests pass. New tests verify dedicated-sheet header conflicts, reserved-row replay after a lost response, human edit protection, multipart-sized/resumable media with partial progress and lost completion recovery, per-stage checkpoints during cloud retry, original evidence/review preservation, timestamped transcript persistence and outbox snapshots, rate-limit retries, uncertain-request holds, guarded administrator retries and direct channel-page routes. All provider behavior is mocked; no live API success is claimed. Node syntax checks and Python compilation pass. Current runtime worker diagnostics report DISABLED.


Browser verification: all four dedicated intake pages displayed their channel-specific headings and fields; call-centre WAV control was present. Refreshing /intake/call-centre and unlocking restored that exact page and URL. Processing jobs displayed separate disabled delivery and transcription state. No console errors observed. No records or provider requests were created by these UI checks. Left Online reviews unlocked for user review.
