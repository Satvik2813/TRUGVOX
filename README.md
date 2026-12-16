# TRUGVOX

Offline-first retail evidence workspace. **Foundation implemented; full product and competition acceptance are incomplete.**

Requires Windows, Python 3.13, and a browser. Initial dependency installation requires internet; the current application makes no external API calls.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.lock
.\scripts\start.ps1
```

Open http://127.0.0.1:8000. Read the generated operator token from `$HOME\.trugvox\operator.token` and enter it in the login form. Data, audio and token default to `$HOME\.trugvox`, outside the repository. Set `TRUGVOX_DATA` or `TRUGVOX_TOKEN` in the process environment to override. `.env` files are not automatically loaded. Protect this directory with OS account permissions. Local mode is a single trusted operator workspace, not multiuser authentication.

Implemented: text capture, SQLite transactions, durable pending outbox, idempotency, dashboard with calculated totals, original evidence viewer, audited human review, optimistic concurrency, WAV preservation with checksum, and CSV export. API docs: http://127.0.0.1:8000/docs.

AI predictions are unavailable until verified artifacts and official taxonomy are supplied. No model or rule classifier is substituted. Audio remains TRANSCRIPTION_PENDING. Outbox persists events but has no configured cloud delivery worker.

```powershell
.\.venv\Scripts\python -m pytest -q --basetemp=.test-tmp
```

See [project state](docs/PROJECT_STATE.md), [acceptance report](docs/ACCEPTANCE_REPORT.md), and [architecture](docs/ARCHITECTURE.md). No public deployment or remote push has been performed.


The current frontend adapts the owner's RetailPulse sidebar/dashboard patterns to TRUGVOX. See [UI reference analysis](docs/UI_REFERENCE_ANALYSIS.md). Local roles and Supabase outbox delivery configuration are described in [delivery and access](docs/DELIVERY_AND_ACCESS.md). The delivery worker defaults to disabled and requires explicit online configuration; Google Drive/Sheets delivery and a separate Groq transcription worker are now connected, with independent explicit opt-in. See [Google and transcription](docs/GOOGLE_AND_TRANSCRIPTION.md).


Dedicated feedback pages: [Online reviews](http://127.0.0.1:8000/intake/online), [In-app feedback](http://127.0.0.1:8000/intake/in-app), [Staff notes](http://127.0.0.1:8000/intake/staff), and [Call centre](http://127.0.0.1:8000/intake/call-centre). Recordings and transcripts remain distinct evidence.
