# Project state — 2026-12-18

## RT-05 product implementation

- Verified the [detailed organizer brief](https://www.zenith2k26.tech/problem-statements/?id=RT-05) in the browser. Downloaded and integrity-checked its [official pack](https://www.zenith2k26.tech/packs/R5_Voice_of_Store_Engine.zip) outside Git. SHA-256 `39bdaa32c5b3e798798f76adbb3190872c8f3590e75e92f9f9d40fc8e07e8b2b`. The pack contains 39,769 feedback rows, 60 stores, 33 taxonomy rows, 26 calendar weeks and the original evaluator.
- Offline is the default, with SQLite, local evidence storage and no provider calls. Offline analysis runs only through the checksum-pinned local model and verified taxonomy. Online mode can opt in to NVIDIA Kimi K3.1 Pro analysis against the same taxonomy (see below). The online mode can enable Groq transcription, Supabase portal sign-in, and Google/Supabase delivery independently.
- Set `TRUGVOX_STORE_MASTER` and `TRUGVOX_ISSUE_TAXONOMY` to the organizer CSV files outside Git. Online transcription requires `TRUGVOX_TRANSCRIPTION_ENABLED=1`, `GROQ_API_KEY` and `GROQ_FREE_QUOTA_CONFIRMED=1`.
- The public customer pages at `/feedback/online` and `/feedback/in-app` require a rating and an explicit store selection. Unknown and Online-only preserve a null store ID. Receipts show the mapped channel, generated feedback reference and IST timestamp. Staff notes can attach an original scoped JPEG or PNG. The evidence viewer shows store, rating, IST receipt time and prediction provenance.
- Dedicated Staff Notes and Call Centre portals are available at `/feedback/staff` and `/feedback/call-centre`. Scoped local staff and agent tokens are restricted to their submission endpoint. Staff notes accept an optional original image. Call Centre accepts transcript text in either mode and original WAV recordings in online mode.
- Audio-only call intake commits the evidence reference and jobs together. Analysis validates quotes and offsets against the separately stored Groq transcript. Supabase requires the matching transcript-bearing complaint version and original audio checksum before publishing a normalized prediction. The hosted migration also supports unresolved store selections.
- Google delivery checks Drive and workbook permissions before publishing. The local launcher points to the owner-only TRUGVOX delivery folder and workbook, with verified empty Events and Results headers. Drive can receive staff images and call WAV files. Sheets stores separate validated result metadata. Provider calls that transfer feedback or perform transcription were exercised only with fixtures.
- Online Supabase sign-in is opt-in for Staff Notes, Call Centre and Department Portal. Verified identities must be locally bound to an active account with the correct portal and scope. Offline accounts continue to use local tokens. The browser requests an access token without persisting a refresh token.
- Current verification covers the Python suite, the actual Supabase SQL in embedded PostgreSQL, and the hosted column definitions. Live online acceptance still requires Groq, Google and Supabase runtime access, provisioned cloud identities and directories, and an approved operational model. The existing shared frontend is served directly by FastAPI. The React migration and a cloud-primary dashboard remain unfinished.
- Competition baseline generated 39,769 predictions, 66 flags and 130 regional briefs outside Git. The organizer evaluator accepted the submission and reported a 0.710214 primary score against the public training truth, with 27 valid and zero rejected public flags. The scored public records overlap training labels. No hidden or held-out score was measured.
- The standalone detector reproduced the exported July 13 week within 7.905 seconds in the sampled Windows run. It also reproduced the three July 13 flags after replacing store and feedback IDs and shifting dates by three weeks. All weeks have at most three flags. The ZIP and Evaluation Centre are available for local review. Complete CPU/hidden acceptance, and production checkpoint acceptance remain pending.

## Grouped admin navigation, record metadata and insights

- The dashboard sidebar follows the RT-05 grouping: Overview, Feedback Channels, Operations, Intelligence, Competition and Administration. New modules: Channel dashboards, Severity & escalations, Language analytics, Trend analysis (with weekly regional top-five issues), Users & permissions and Audit logs.
- `/api/v1/insights`, `/api/v1/audit-log` and `/api/v1/users` are scope-aware; the last two are admin-only and never return token hashes. Issue counts and top-five tables appear only from stored local predictions; nothing is estimated. Escalation tiers are a TRUGVOX policy, not an organizer deadline.
- Each record detail carries derived metadata: official channel ID, IST and UTC receipt time, IST week start, mode, intake source, store-master details, rating, declared language, Unicode script shares (not language identification), text length and evidence checksums. Metadata is computed on read, so the original payload and idempotent replays are unchanged.
- `scripts/start.ps1` now sets the store master and taxonomy from the checksum-verified organizer pack under `~/.trugvox/organizer`, so the portals list all 60 official stores. The provisional model stays disabled in the main workspace.
- Verified: 89 tests pass; all new views were exercised in the browser against a throwaway workspace with two fixture submissions.

## Offline E2E for Model 1 and Model 2 (2026-12-18)

- `tools/offline_e2e.py` runs 7 records through the four portals (English, Hinglish, Tamil, Kannada, Telugu; staff photo; call transcript) on a fresh offline workspace and checks local analysis, routing, escalations, overview, offline-only cloud pages and that call audio is refused offline. Both models passed all 14 checks.
- Model 1: issue type 6/7 (Kannada "AC not working" read as NI02, outside its RT-05 language scope); every operational record routed; freezer, wet floor and expired-product-with-illness escalated.
- Model 2: issue type 7/7 including Kannada; the Hinglish UPI failure (IT27, no store) was not routed because Model 2 marked it not actionable; its language guess labelled Telugu as Hindi.
- The adapters now apply the RT-05 routing rule shared with online mode: routable when the store is known or the issue is IT23-IT29; high/critical routable issues are always routed.

## Three run modes and final online acceptance (2026-12-18)

- Launcher choices: Offline · Model 1 (ZENITH rules, owner's v5 engine), Offline · Model 2 (all Indian languages, owner's engine, word map only: no Bodhan GGUF installed), and Online (API). The last choice is remembered. Both model folders live unchanged in `~/.trugvox/models` (outside Git), pinned by code-tree SHA-256; Model 2's classifier was retrained locally from its own code (the Drive pickle was not loaded) and pinned. `backend/external_models.py` adapts both to the TRUGVOX prediction contract. Model 1 5-fold classification measured here: 0.9541 (v5; v2 was 0.9466, kept in ~/.trugvox/models/model1-v2-backup). Model 2 needs pandas < 3.
- Online (API): every record goes to NVIDIA Kimi first and to OpenRouter Nemotron (free) when Kimi does not answer; if neither answers the job waits and retries. One key per provider; spare keys are stored privately and not rotated to evade limits.
- Final online E2E (main workspace, 3 TEST records): Hinglish UPI failure → Kimi IT27 medium; staff wet-floor note with photo → Kimi IT08 high; call WAV → Groq transcript → Kimi unavailable → Nemotron IT10 high. Photo and WAV in Drive, all three results in the Sheets Results tab, all three complaints and predictions in Supabase, and the Cloud results page read them back. Supabase first rejected the Nemotron result because its model version was not registered; it was registered (with Model 1 and Model 2) and the delivery retried through the new audited admin retry.
- Known gaps: the Cloud results page shows no channel for cloud rows; Model 2's English translation stage needs the 5 GB Bodhan file.

## Desktop launcher (2026-12-18)

- Owner decision: no public deployment; TRUGVOX runs like desktop software. `TRUGVOX.cmd` (and a desktop shortcut) starts `scripts/launcher.py`, which opens a mode chooser at 127.0.0.1:8765 showing readiness for each mode, then starts the backend on 127.0.0.1:8000 through `start.ps1` (offline) or `start-online.ps1` (online). Online-only variables are stripped from the offline backend environment. The dashboard and its sign-in page show the running mode and a Switch mode link. Verified: offline start (local model, no cloud), switch to online (Kimi, Groq, Supabase, Google), and cross-site POSTs rejected (403).

## Live online acceptance (2026-12-18)

- Owner supplied Groq and NVIDIA keys; stored only in `~/.trugvox/online.env` (owner-only, outside Git). `scripts/start-online.ps1` loads that file and starts online mode with Groq transcription and NVIDIA Kimi analysis; `TRUGVOX_PORT` and `TRUGVOX_DATA` override port and workspace.
- NVIDIA model list for the key returns `moonshotai/kimi-k3.1-pro` (the configured ID). Groq offers `whisper-large-v3`.
- Live engine run on synthetic complaints (no organizer data): expired paneer with illness → IT16 critical; Hinglish UPI failure → IT27 medium, Digital; cashier abuse → IT04 high, HR; praise → NI01 not actionable; freezer → IT10 high, Store Ops. All evidence quotes verbatim. Calls take 15–105 s; NVIDIA trial returns intermittent HTTP 503, which blocks and retries after 60 s.
- Live app run in online mode (throwaway workspace): a synthetic WAV call was transcribed by Groq in about 2 s and analysed by Kimi on the transcript (IT10, evidence source generated_transcript); an in-app review was classified IT20 Merchandising. Both completed through the workers after automatic 503 retries.
- Supabase URL, publishable key, organization ID and hosted portal sign-in are configured. Pending owner step: create Supabase Auth users (owner sets passwords) and a server sign-in session for Supabase delivery.
- Google: created Cloud project `trugvox-delivery` (Drive and Sheets APIs, External OAuth app in testing mode, owner as only test user) and a Desktop OAuth client. `scripts/google_oauth.py` completed consent; client and refresh token are stored only in `~/.trugvox/online.env` and `~/.trugvox/google-client.json`.
- Live Google delivery (throwaway workspace, online mode): a staff note image and a call WAV were uploaded to the private TRUGVOX Drive folder; the TRUGVOX_Events tab received both complaints and the Groq transcript; the TRUGVOX_Results tab received both Kimi K3.1 Pro results with recommended actions. `ResultsSheetWorker` now writes results to Sheets without waiting for Supabase, sharing the WorkspaceSync checkpoint so rows are never duplicated.
- Local accounts for the main workspace (staff-south, agent, five departments, viewer) were provisioned; tokens are only in `~/.trugvox/local-accounts.txt`.
- Supabase: owner created the 9 planned Auth users (owner-set passwords). The `trugvox_planned_members` migration gave each its membership and profile automatically (verified: roles, South scope for staff, HR access for admin/server/hr). The 7 portal and department accounts are bound to their Supabase identities in the main workspace. Online mode reports hosted portal sign-in; wrong passwords are rejected by live Supabase (HTTP 401). Owner ran `scripts/supabase_session.py` (server@trugvox.test). Live acceptance in the main workspace (online mode): a TEST online review was saved locally, delivered to Supabase, analysed by Kimi K3.1 Pro (IT19, low, actionable, verbatim quote), and the prediction was written to Supabase; the Cloud results page read it back under RLS. A successful portal sign-in needs an owner-held password and is left for the owner to confirm at /feedback/staff.

## Completion pass (2026-12-18)

- Supabase TRUGVOX project: loaded 5 regions, 5 departments, 60 official stores and two model versions (`nvidia:moonshotai/kimi-k3.1-pro`, `rt05-sparse-text-51476979c3c1`). No auth users or memberships yet; they need owner-supplied emails and roles.
- **Cloud results** reads processed predictions back from Supabase in online mode, filtered again by the local user's scope; it fails closed without a principal and never runs offline.
- **Evidence Centre**, **Model Benchmarks** and **Official Submission Export** pages added. The launcher now sets `TRUGVOX_COMPETITION_DIR`, so the Evaluation Centre shows results.
- Measured with the official evaluator on the public labels: organizer keyword baseline primary 0.4808 (classification 0.579); TRUGVOX in-sample primary 0.7102 (classification 0.961); TRUGVOX 5-fold held-out classification 0.771 (issue macro-F1 0.674, severity wF1 0.814, actionable F1 0.921). Hidden split unmeasured.
- Submission ZIP rebuilt with `FULL_CODE/detect.py` entry point and the current code (98 files, all package checks pass). Running the extracted package for all 26 weeks took at most 9.91 s per week (mean 6.44 s, limit 600 s) and reproduced all 66 submitted flags exactly, never more than three per week.
- Fresh unseen incident test: a planted six-report refrigeration incident at one store is flagged with only the planted evidence.
- Duplicate review now matches near-duplicate text across channels (word and word-pair Jaccard ≥ 0.6), labelled exact or similar with a score.
- Department Portal migrated to React (`web/department.jsx`), used by both `/departments` and the admin dashboard; browser-verified sign-in, case view and audited follow-up.
- Admin dashboard migrated to React (`web/admin.jsx`, served at `/` when built; the previous dashboard remains at `/legacy`). All 24 views, the evidence viewer (review, incident creation, PII preview, audio, metadata), four-channel intake, processing retries and reconciliation were exercised in the browser against a throwaway workspace. Build with `npm run build` in `web/`.
- Owner-approved offline model: the launcher loads the provisional `rt05-sparse-text-51476979c3c1` checkpoint pinned by SHA-256. A test submission was classified automatically (IT10, high via policy floor, Store Ops, verified evidence offsets). Its realistic accuracy is the 5-fold held-out classification of 0.771.
- Lists now show Human reviewed / Analyzed / intake state instead of the raw intake status.
- Remaining (owner inputs): Groq and NVIDIA runtime keys, Google runtime OAuth for the app, and Supabase sign-in users (emails, roles, scopes) for live online acceptance. Hidden-split scoring is done by the organizers.

## Cloud analysis policy

- Offline mode uses the verified local checkpoint and makes no cloud requests. Online cloud analysis requires an explicit `TRUGVOX_ONLINE_ANALYSIS` selection. The presence of API keys alone does not enable it.
- NVIDIA uses only the published `moonshotai/kimi-k3.1-pro` trial endpoint with explicit free-quota confirmation. OpenRouter accepts concrete `:free` model IDs and requests zero maximum prompt, completion and per-request prices. A selected provider with missing or invalid configuration leaves the analysis worker unavailable. See [NVIDIA Kimi](https://build.nvidia.com/moonshotai/kimi-k3_1-pro) and [OpenRouter price filtering](https://openrouter.ai/docs/guides/routing/provider-selection#max-price).
- Model responses are checked against the organizer taxonomy, severity policy floors and exact source-text evidence offsets before publication. Provider provenance remains on saved predictions. Earlier live tests used NVIDIA Kimi and Groq with synthetic inputs. This configuration pass verified the new guards with mock traffic. It made no live inference requests. The private runtime file currently has no explicit cloud-analysis selection.
- Verified 107 Python tests, all three React bundles, the six local page routes and offline health with the local checkpoint ready. Rebuilt the submission ZIP without changing predictions or flags. Running the extracted detector for the July 13 week reproduced all three flags in 14.44 seconds.

## Offline imports, duplicate review and model configuration

- The Data import panel accepts the official `feedback.csv` offline. A full pack run imported 39,769 rows in a private fixture, preserving 10,999 blank store IDs and 17,212 blank ratings. Original IDs, text and IST timestamps are retained. Replays preserve records, conflicting replays roll back, and organizer records are isolated from online visibility, analysis and delivery.
- Duplicate reports compares normalized exact text across channels from the same recorded store and region within three days. Scoped reviewers can link or dismiss candidates with audited notes and optimistic concurrency. Notes are visible only when both records are in scope. The review keeps both original records.
- The offline worker can load a data-only sparse text checkpoint pinned by `TRUGVOX_LOCAL_CHECKPOINT_SHA256` and the official taxonomy SHA-256. The default dashboard leaves the provisional model disabled for operational data. The separately generated public-label baseline is available for an explicit local evaluation. The competition detector and artifact generation remain independent of application-provider credentials.
- Local demonstration ran with the provisional checkpoint in a separate offline workspace. It classified all four imported organizer samples, one per channel, with Groq, Google and Supabase disabled. The normal workspace kept its existing model selection.
- Settings shows the actual execution mode, whether each provider is configured and the Realtime connection state. Configured provider status is distinct from hosted end-to-end acceptance.

## Department Portal

- The standalone `/departments` portal uses department-specific local reviewer or viewer accounts. The admin dashboard also includes Department Portal for all permitted queues. Existing store, region and HR boundaries apply. Department accounts have no general dashboard, export or intake API access.
- The current non-dismissed incident takes precedence over a human review, then an actionable model suggestion. A non-actionable human review suppresses model suggestions. The queue labels its routing source and orders reported severity before recency.
- Department reviewers and administrators can acknowledge, start, resolve or reopen a follow-up with a recorded note. Updates check both the routing revision and follow-up version. Original evidence, transcripts and media remain separate from the audited follow-up. The workflow is local.
- Tests cover cross-department, store, region and HR isolation, read-only accounts, revocation, stale updates, and routing precedence. See [local account provisioning](DELIVERY_AND_ACCESS.md#department-portal).

## DONE

- Verified empty workspace and remote (`git ls-remote` returned no refs); initialized infrastructure branch and origin.
- Installed local virtual environment, pinned direct dependencies and captured full requirements.lock.
- Implemented local intake, review, evidence display, persistence, WAV preservation, CSV export and calculated dashboard counts.
- Inspected connected Drive folder: one native spreadsheet, TRUGVOX spreadsheet. Metadata has one tab, Sheet1, 1000 x 26. Cell contents and write permission remain unverified. No cloud data was modified.
- Created the TRUGVOX Supabase project in Satvik28 (Mumbai) on 2026-12-17 after the owner approved the organization. Supabase quoted $0 per month. Applied all four migrations and provisioned an empty TRUGVOX workspace organization. See [hosted setup](SUPABASE_WORKSPACE.md#hosted-project).

## IN PROGRESS

- M1/M2 foundation and offline slice. The automated local inference worker is fixture-tested. Production inference awaits a verified checkpoint and official taxonomy.

## BLOCKED

- Official organizer pack is now present outside Git. Verified local checkpoint selection, evaluation integration, and acceptance runs are pending.
- Historical research archives, frozen v4 and manifests, reviewer split information and deployable checkpoints: not supplied in workspace or referenced Drive folder.
- Supabase runtime: provision a Supabase Auth user and scoped membership plus the approved region, store, and department directory. A secure runtime user session is required for hosted delivery and Realtime acceptance.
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

Live provider permissions, token refresh and reconciliation acceptance tests. Hosted Supabase Auth, Realtime WebSocket and end-to-end delivery acceptance. Verified model acquisition and training, production model and official taxonomy wiring, detector calibration and official evaluator acceptance, taxonomy editing, official weekly issue briefs, remaining frontend views, and competition packaging.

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
- Verified with mocked Supabase HTTP and the actual migration in embedded PostgreSQL. The reconciliation migration is deployed. Live reconciliation through the app still requires a scoped Supabase Auth session. [Incident reconciliation setup](SUPABASE_WORKSPACE.md#incident-reconciliation).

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
