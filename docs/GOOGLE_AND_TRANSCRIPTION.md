# Google delivery and online transcription

The local worker was tested using mocked HTTP. The configured private workbook and folder have verified headers and owner-only permissions. Runtime defaults to offline. Live feedback delivery and Groq transcription await runtime credentials.

## Google pipeline

The existing durable outbox can run Google delivery alone, Supabase alone, or Google before Supabase. Required process environment values for Google:

- TRUGVOX_MODE=online
- TRUGVOX_SYNC_ENABLED=1
- TRUGVOX_GOOGLE_DELIVERY_ENABLED=1
- GOOGLE_ACCESS_TOKEN
- GOOGLE_DRIVE_FOLDER_ID
- GOOGLE_SPREADSHEET_ID

Do not put token values in Git or chat. Missing required Google configuration disables the delivery worker rather than silently skipping the requested Google stage. Supply Supabase settings documented in DELIVERY_AND_ACCESS.md to enable the final cloud stage too. A Google-only receipt is not recorded as a Supabase remote version.

Before delivery, the worker checks the Drive folder and spreadsheet for link-wide access. Each event checkpoints Drive media upload and Sheets delivery independently in SQLite. A cloud retry does not repeat a completed Google stage. Google receives the original evidence and explicit transcript/review metadata; no AI prediction is invented or published.

Sheets uses a dedicated TRUGVOX_Events tab. Metadata is inspected before creation; an existing tab must contain the exact app header or delivery stops with a conflict. This initial schema stores event ID, complaint UUID, local version, record kind and structured JSON. Transcript events have their own kind. No tab called Sheet1 is assumed or overwritten. A new tab's first row is initialized only after creation.

Rows are reserved durably per event, then written as RAW values. Retrying a lost write response reads the same row; exact matches succeed without another write. Existing or edited mismatched content causes a conflict. Large JSON cells fail visibly rather than truncating original evidence. This tab is an app-owned transport log, not an interactive human-review sheet. It requires a single coordinated application writer; Sheets does not provide atomic compare-and-swap against simultaneous human edits or independent installations. Separate installations must use separate dedicated tabs or a future shared allocator. A crash between tab creation and header initialization leaves a safe header conflict requiring inspection; it does not authorize overwriting an arbitrary existing tab.

Drive IDs for call audio and staff images are generated and persisted before upload. Validated predictions are written to TRUGVOX_Results with classification and source metadata after a parent Supabase receipt. The results rows omit raw complaint text and evidence quotes. Resumable session URLs, provider offsets and completion state survive restarts. Uploads use 1 MiB chunks; provider Range is queried after an interruption. A lost completion response is recovered by the same file ID, not a second upload. File parent, SHA-256 metadata and provider MD5 checksum must match before a reference is published. Local original bytes are checksum-checked first. Files are never deleted by delivery. Session URLs are sensitive and stored only in the private local database; they are not returned by dashboard APIs. Backups now include integration checkpoint tables and must remain private.

## Transcription worker

Required explicit opt-in:

- TRUGVOX_TRANSCRIPTION_ENABLED=1
- GROQ_FREE_QUOTA_CONFIRMED=1
- GROQ_API_KEY

No local speech recognition is attempted. No paid quota or billing is enabled. The quota flag is an operator assertion, not an automatic provider balance check; do not enable it without verified free quota.

Jobs are generated for attached recordings. The worker verifies original audio integrity, calls only Groq's whisper-large-v3 transcription endpoint, and validates the returned transcript/segments. Results preserve provider language and timestamps separately from original complaint text. A successful transaction stores the transcript, advances the local complaint version, appends an audit record and queues an outbox event. Existing human review, original audio and complaint text are preserved. When a verified local model is configured, an audio-only record becomes eligible for analysis against the saved transcript.

Known rate-limit refusals retry with capped backoff. A timeout, interrupted in-flight request or uncertain provider response enters REVIEW_REQUIRED. Groq does not supply a durable request idempotency guarantee here, so the worker does not blindly repeat an unknown potentially processed request. An administrator must explicitly confirm that the provider outcome was checked and provide a justification before retrying. Malformed output and integrity failures stop visibly. Provider bodies and secrets do not enter job errors.

The server starts and stops enabled workers through its lifespan; failures in one engine do not block the other. Start the application first, then use a one-cycle diagnostic if desired:

```powershell
.\.venv\Scripts\python scripts/worker.py --once
.\.venv\Scripts\python scripts/worker.py --kind transcription --once
```

Both report DISABLED in the unconfigured workspace. OAuth/token refresh, full provider permission verification, simultaneous remote editing reconciliation and hosted end-to-end acceptance remain pending. Live provider tests require credentials and confirmed free quota; mocked tests are not reported as live integration success.

## Intake pages

- /intake/online — Online reviews
- /intake/in-app — In-app feedback
- /intake/staff — Staff notes
- /intake/call-centre — Call centre, including optional original WAV

Each page has its own heading, channel-specific guidance and fixed channel selection. Store/region/HR permissions are enforced by the backend. Unsaved text drafts stay in browser memory while switching channels. Audio selection must be checked before submission. Call recordings are attached after the complaint is stored; attachment failure does not erase the complaint. Transcripts are available in the evidence viewer, including provider language and timestamped segments.

Provider references checked during implementation:
https://developers.google.com/workspace/drive/api/guides/manage-uploads
https://developers.google.com/workspace/drive/api/reference/rest/v3/files/generateIds
https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/update
https://console.groq.com/docs/speech-to-text
