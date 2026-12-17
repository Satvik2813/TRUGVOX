# Project state — 2026-12-16

## DONE

- Verified empty workspace and remote (`git ls-remote` returned no refs); initialized infrastructure branch and origin.
- Installed local virtual environment, pinned direct dependencies and captured full requirements.lock.
- Implemented local intake, review, evidence display, persistence, WAV preservation, CSV export and calculated dashboard counts.
- Inspected connected Drive folder: one native spreadsheet, TRUGVOX spreadsheet. Metadata has one tab, Sheet1, 1000 x 26. Cell contents and write permission remain unverified. No cloud data was modified.
- Inspected connected Supabase projects: IntelligentFoodSystem, VITALIS, VERONICA-RESEARCH (inactive), VERONICA (active). No TRUGVOX target identified.

## IN PROGRESS

- M1/M2 foundation and offline slice. The automated local inference worker is fixture-tested. Production inference awaits a verified checkpoint and official taxonomy.

## BLOCKED

- Official organizer package: dataset, taxonomy, annotation policy, unmodified evaluate.py, detector command, stress-test matrix. Official page could not be retrieved through web tool.
- Historical research archives, frozen v4 and manifests, reviewer split information and deployable checkpoints: not supplied in workspace or referenced Drive folder.
- Supabase: identify authorized target project; runtime URL/key, Auth setup and migration permission required.
- Google runtime: OAuth/service-account configuration and verified editor access required. Chat connector access is not a runtime credential for the application.
- Groq: secure runtime key and confirmed free quota required; no API calls made.
- Human-reviewed multilingual gold dataset and approved evaluation assets required before validating language/safety claims.

## Implemented in the second development pass

- Local incident lifecycle with accountable department, sequential transitions, dismissal/reopening, required justifications, version conflicts and audit history.
- Paginated text/store/region search and pending-review / human-reviewed critical queues.
- Store, region, channel, declared-language, reviewed-severity and department analytics.
- Regional evidence reports with UTC receipt-date filters and browser print / Save PDF.
- CSV import with whole-file validation and identical-file replay prevention.
- Authenticated audio retrieval with checksum verification.
- Blocked processing jobs generated transactionally with SQLite triggers.
- Tested durable queue primitive with leases, recovery, bounded backoff and explicit conflicts; not yet connected to providers/outbox.
- SQLite/media backup and checksum-verified restore to a new directory.
- Trusted-host/origin checks, security headers and failed-auth throttling.
- Local service launched at 127.0.0.1:8000; browser login, review queue and store analytics checked. Left unlocked, with no seeded production data.

## Pending implementation

Live provider permissions, token refresh and reconciliation acceptance tests. Hosted Supabase Auth, Realtime and normalized write acceptance. Verified model acquisition and training, production model and official taxonomy wiring, detector calibration and official evaluator acceptance, taxonomy editing, official weekly issue briefs, remaining frontend views, and competition packaging.

## Emerging-issue detection

- **Emerging issues** screens completed UTC weeks using visible, validated complaint classifications, measured footfall when available, and feedback volume as a fallback. It compares each store and issue against up to eight prior weeks and labels patterns across visible peers and regions.
- Each flag has at least two distinct supporting complaint records from its own store, issue and week. Flags are ranked and capped at three per requested week. Flags support human review and do not create incidents automatically.
- Fixtures cover sparse spikes, higher footfall, insufficient classification history, peer comparisons, the weekly cap, scope isolation and cutoff handling. Thresholds and evidence eligibility are provisional until the organizer package and approved evaluation data are available. See [detector behavior](EMERGING_ISSUES.md).

## Automated local inference

- The application starts the analysis worker when trusted launch code supplies both the verified local engine and official taxonomy through `create_app`. The default launcher has neither. Without both, complaints stay queued and the worker stays disabled.
- The worker analyzes original complaint text, validates the issue ID and evidence offsets, then atomically stores the prediction, audit entry, delivery event and completed job status. The manual prediction endpoint uses the same job and returns the saved result when available.
- SQLite leases recover interrupted work. Transient engine failures retry up to five attempts with backoff. Temporary model unavailability blocks with a delayed recheck, and invalid taxonomy or evidence sends the result to review without publication.
- Prediction results appear as separate evidence in the dashboard. The worker preserves human reviews, transcripts and complaint versions. Fixture runs exercise the application lifespan and persistence, without cloud AI or production model artifacts.

## Administrator incident reconciliation

- Processing jobs exposes both versions of a conflicting incident to scoped administrators. Administrators can keep the cloud version or queue the latest local state with a written justification.
- Resolution supersedes the reviewed queued edits, records the decision in the local audit trail, and pins the next cloud write to an explicit revision. Publishing appends a resolution event alongside existing cloud history. Later edits to either side can trigger a fresh review.
- Verified with mocked Supabase HTTP and the actual migration in embedded PostgreSQL. Hosted acceptance still requires an authorized project. [Incident reconciliation setup](SUPABASE_WORKSPACE.md#incident-reconciliation).

## Supabase writes from local workflows

- Incident creation and updates queue versioned history in the local transaction. Startup queues snapshots of existing incidents. Incident and prediction delivery waits for the parent complaint's Supabase receipt.
- A verified local engine and organizer taxonomy can be injected into the application to run the prediction endpoint. It checks evidence against original text before saving and queuing the result. The default runtime awaits verified model and taxonomy artifacts.
- Regional Reports can queue a joint UTC-date summary for the entire authorized region. Only aggregate counts are delivered. Processing Jobs shows the three workspace record types and their delivery state.
- The Supabase write RPC authorizes each event, checks versions and evidence, and commits a receipt with the write. Tests cover local persistence through mocked HTTP and run the actual migration and RPC in embedded PostgreSQL. [Workspace write setup](SUPABASE_WORKSPACE.md#local-workspace-writes).

## Supabase workspace model and Realtime

- The second migration extends the complaint sync schema with profiles, region and store directories, departments, model versions, predictions, incidents and their histories, evidence references, reviews, processing jobs, sync records, and reports. It backfills existing complaint locations and adds scoped RLS and a version-checked review RPC.
- Supabase Realtime publishes an activity table containing scope and resource metadata. An opt-in server connection subscribes, checks heartbeats, reconnects, and retrieves recent activity through RLS. The dashboard displays this activity in a separate panel.
- Both migrations ran in embedded PostgreSQL. Realtime was exercised against a loopback WebSocket server with mocked PostgREST. Docker Desktop's engine was unavailable for the full local Supabase stack. See [Supabase workspace and Realtime](SUPABASE_WORKSPACE.md).

## Conflict reconciliation and session refresh

- Scoped administrators can compare queued and remote versions, keep the cloud version, or retry against the reviewed revision. Cloud and local version changes invalidate stale decisions. Provider conflicts support an audited retry after repair.
- Google OAuth and Supabase session refresh run through the existing delivery opt-in. Refreshed sessions and rotated refresh tokens survive restart in a separate private database. Credential values stay out of complaint backups, dashboard responses and worker diagnostics.
- Setup and resolution behavior are documented in [Cloud sessions and conflicts](CLOUD_SESSIONS_AND_CONFLICTS.md). Hosted acceptance depends on authorized provider credentials.

## Implemented in the fourth development pass

- Local admin/reviewer/viewer identities with hashed tokens, store/region scopes, explicit HR permission, immediate revocation and actor audits. Accounts are provisioned through the OS-protected CLI, not a self-service role endpoint.
- Scoped read views cover complaints, counts, search, CSV/XLSX/PDF exports, audio/privacy, incidents, job queues and delivery events. Mutation scope is checked before writes; imports authorize the entire file before inserting rows.
- Durable Supabase outbox worker with immutable transactional snapshots, serialized leases, per-complaint ordering, capped retries, exhausted-failure retries with administrator justification, and safe conflict holds. Lost successful responses reconcile by exact event readback. Legacy unsnapshotted old events are explicitly superseded.
- Worker starts through the server lifespan only when sync is explicitly enabled and all required settings exist; default remains disabled/offline. Prepared Google and Groq adapters remain unconnected.
- Dashboard shows signed-in role/scopes, read-only controls, worker event state and administrator retry controls. See DELIVERY_AND_ACCESS.md for configuration and limitations.

## Implemented in the third development pass

- Real XLSX and standalone PDF export endpoints and dashboard download controls. XLSX stores strings as text (no formulas); both exports default to pattern-redacted copies. Originals remain intact. PDF embeds Vera and rejects unsupported glyphs rather than silently losing them; XLSX preserves Unicode.
- Conservative email/Indian mobile/formatted Aadhaar redaction preview, with explicit limitations. This is not complete PII detection.
- WAV parser validation checks channels/rate and complete nonempty PCM frames; rejects truncated recordings.
- Disabled-by-default HTTP adapters for Google Sheets RAW append/replay lookup, Drive multipart upload/replay lookup, Groq original-language transcription, and Supabase compare-and-swap RPC. All verified using mocked HTTP; not wired to a live provider worker.
- Supabase CLI-generated initial migration: organization memberships, scoped complaint RLS, HR access, immutable evidence, version conflict RPC and audit. Executed/tested in PGlite with auth stubs. Hosted Supabase and full stack validation remain pending; Docker daemon was unavailable. See CLOUD_CONTRACT.md.
- Dashboard remains running on 127.0.0.1:8000. Browser verified unlocked view, export controls and updated settings; both export requests returned HTTP 200. No real provider API calls or cloud writes.

Qwen/Qwen3.8-27B has a public model page located by search. License, architecture, exact revision, integrity and hardware suitability are not yet audited. No weights downloaded and no alternative silently selected.


## RetailPulse UI/UX adaptation

- Inspected the owner-provided RetailPulse-AI-Engine frontend and screenshots at dfa26db9034bff8ae651630e87136f23fc59f391; reference repository unchanged.
- Applied fixed sidebar, breadcrumb/status strips, charcoal/blue theme, compact metrics, signal activity, investigations, channel coverage, transparency panels and responsive icon rail.
- Added scope-aware overview filters and actual-data aggregation; separated intake into New feedback with explicit HR confidentiality selector.
- Preserved local review, incidents, imports, reports, roles, delivery visibility and exports. Themes work without external assets.
- Desktop/mobile and dark/light views checked in the browser. Reference findings and implementation mapping: UI_REFERENCE_ANALYSIS.md. No imported demo counts or model outputs.


## Google delivery, transcription and channel pages

- Connected Google-first outbox delivery with per-stage persistent checkpoints, dedicated Sheets event tab/header validation, reserved RAW rows and replay readback. Mismatched rows stop with conflicts; no unrelated existing content is overwritten intentionally.
- Stable Drive-generated IDs and resumable 1 MiB uploads preserve session/progress across restart. Local SHA-256 and provider MD5 verify original bytes before publishing references.
- Separate online-only transcription worker validates transcripts and timed segments, preserves original text/audio and human corrections, audits completion and queues new versions. Rate limits retry; unknown outcomes pause for explicit administrator review to avoid blind repeat requests.
- Google and transcription are disabled without independent explicit configuration. No real provider requests were made; mocked HTTP recovery tests pass. See GOOGLE_AND_TRANSCRIPTION.md for limits, single-writer assumptions and access requirements.
- Added separate redesigned Online reviews, In-app feedback, Staff notes and Call centre pages with direct URLs, channel guidance, HR scoping and optional call audio. Evidence viewer displays original-language transcripts/segments.
