# TRUGVOX

Offline-first retail evidence workspace. **Foundation implemented; full product and competition acceptance are incomplete.**

Requires Windows, Python 3.13, and a browser. Use Node.js to build the intake forms from source. Initial dependency installation requires internet. The default offline mode makes no external API calls and serves the built forms locally.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.lock
npm --prefix web ci
npm --prefix web run build
.\scripts\start.ps1
```

Open http://127.0.0.1:8000. Read the generated operator token from `$HOME\.trugvox\operator.token` and enter it in the login form. Data, audio and token default to `$HOME\.trugvox`, outside the repository. Set `TRUGVOX_DATA` or `TRUGVOX_TOKEN` in the process environment to override. `.env` files are not automatically loaded. Protect this directory with OS account permissions. Local reviewer, viewer, staff, agent and department accounts can be provisioned with explicit scopes.

Implemented: text capture, SQLite transactions, durable pending outbox, idempotency, dashboard with calculated totals, original evidence viewer, audited human review, optimistic concurrency, WAV preservation with checksum, and CSV export. API docs: http://127.0.0.1:8000/docs.

The Data import panel supports the official RT-05 feedback CSV in offline mode. Configure the official store master before using that importer. Organizer evidence stays local across mode changes. The Duplicate reports view supports audited review of exact cross-channel matches.

Offline inference uses an opt-in, checksum-pinned local checkpoint and the official taxonomy. Online mode can use NVIDIA Kimi K3.1 Pro or a free OpenRouter model against the same taxonomy. Cloud analysis requires an explicit provider selection. Groq handles online transcription only. See [competition and checkpoint setup](competition/README.md) and [runtime settings](docs/GOOGLE_AND_TRANSCRIPTION.md).

```powershell
.\.venv\Scripts\python -m pytest -q --basetemp=.test-tmp
```

See [project state](docs/PROJECT_STATE.md), [acceptance report](docs/ACCEPTANCE_REPORT.md), and [architecture](docs/ARCHITECTURE.md). No public deployment or remote push has been performed.


The current frontend adapts the owner's RetailPulse sidebar/dashboard patterns to TRUGVOX. See [UI reference analysis](docs/UI_REFERENCE_ANALYSIS.md). Local roles and Supabase outbox delivery configuration are described in [delivery and access](docs/DELIVERY_AND_ACCESS.md). The delivery worker defaults to disabled and requires explicit online configuration; Google Drive/Sheets delivery and a separate Groq transcription worker are now connected, with independent explicit opt-in. See [Google and transcription](docs/GOOGLE_AND_TRANSCRIPTION.md).


[Online reviews](http://127.0.0.1:8000/intake/online) has its own page. [Internal feedback](http://127.0.0.1:8000/intake/internal) has separate tabs for In-app reviews, Staff notes, and Audio transcripts. Recordings and transcripts remain distinct evidence.


## Frontend build

The intake portals, Department Portal and admin dashboard are React. Build them once with `npm ci` and `npm run build` in `web/`; FastAPI serves `web/dist/*.js`. Without a build, `/` falls back to the previous dashboard, also available at `/legacy`.

## Online mode

Use the private `~/.trugvox/online.env` file for runtime settings. Choose `TRUGVOX_ONLINE_ANALYSIS=nvidia` with `NVIDIA_API_KEY` and `NVIDIA_FREE_QUOTA_CONFIRMED=1`, or choose `TRUGVOX_ONLINE_ANALYSIS=openrouter` with `OPENROUTER_API_KEY` and an `OPENROUTER_MODEL` ID ending in `:free`. Keep all runtime keys outside Git. Run `scripts/start-online.ps1` for online mode. See [NVIDIA model endpoint](https://build.nvidia.com/moonshotai/kimi-k3_1-pro) and [OpenRouter free models](https://openrouter.ai/collections/free-models/).

## Desktop launcher

TRUGVOX runs as local software, not a deployed website. Double-click `TRUGVOX.cmd` (or the TRUGVOX desktop shortcut). It opens a mode chooser at http://127.0.0.1:8765: choose **Offline** (SQLite, local files, local model, no cloud calls) or **Online** (Supabase, Google Drive/Sheets, Groq, NVIDIA Kimi). The dashboard then opens at http://127.0.0.1:8000. Use **Switch mode** in the dashboard to return to the chooser; closing the launcher window stops TRUGVOX.
