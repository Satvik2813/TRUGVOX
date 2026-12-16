# Acceptance report — 2026-12-16

Full product acceptance: **NOT PASSED**. Foundation acceptance only.

Executed on Windows / Python 3.13.15:

```powershell
.\.venv\Scripts\python -m pytest -q --basetemp=.test-tmp-2
.\.venv\Scripts\python -m compileall -q backend
```

Actual test output: [test-output.txt](test-output.txt).

Seven automated tests cover local intake, duplicate prevention, persistence across app recreation, authentication rejection, validation, review auditing and stale-version conflict, pending audio preservation/checksum, CSV injection neutralization, exact evidence/taxonomy validation, and explicit model unavailability. A test blocks socket.create_connection for the exercised intake/restart flow. This is not a complete machine-level airplane-mode test.

The first test run failed before application tests due to inaccessible default Windows pytest temporary storage. Re-running with an explicit workspace basetemp passed. A dependency deprecation warning remains for Starlette's AnyIO BlockingPortal alias.

Not executed: real browser interaction, full network disconnection, concurrent-load/crash recovery, clean installation on a separate machine, multiuser role tests, RLS, live cloud writes, Groq, cloud reconnection/conflicts, official evaluator, model benchmarks or 65-scenario stress matrix. No successful cloud integration or model metric is claimed.

Known limitations: one local full-access operator role; no rate limiter or PII redactor; no cloud worker; no local model; no inference result publication; simple initial WAV signature validation does not establish playable media; audio and SQLite writes are not one filesystem transaction (a crash can leave an orphan audio file); static dashboard served by FastAPI rather than the recommended Next.js stack; only complaint CSV reports are implemented. Protect local storage with Windows account permissions and retain loopback binding. Do not use this foundation as a publicly exposed service.
