# Delivery and local access

The existing operator token remains the bootstrap local administrator, with all stores/regions and HR access. Keep the data directory and token readable only by authorized OS users. Additional identities are provisioned through an OS-authorized CLI; plaintext tokens are shown once and only SHA-256 hashes are stored. Role and scope are loaded from SQLite on every request, so revocation takes effect on the next request. The browser cannot choose or change its role.

```powershell
.\.venv\Scripts\python scripts/users.py create west-reviewer --role reviewer --region West --store S-1
.\.venv\Scripts\python scripts/users.py create west-viewer --role viewer --region West
.\.venv\Scripts\python scripts/users.py revoke west-reviewer
```

Use --data for an alternate private directory. Repeat --store/--region for multiple values. Empty lists mean all stores/regions; nonempty region and store scopes intersect. HR access requires the explicit --hr option. Provisioning has no HTTP endpoint. A viewer can only read; reviewers can intake/review/create/update incidents within scope; administrators can also retry exhausted deliveries within scope. The bootstrap administrator cannot be revoked through this CLI; rotate the protected operator token while the server is stopped if it must be replaced. No accounts were provisioned in the real dashboard by tests.

All application reads use per-connection scoped SQLite views. Feeds, analytics, search, reports, exports, privacy preview, audio, incidents, jobs and delivery events use the same boundary. HR-labeled intake, HR human reviews and HR-assigned incidents restrict the linked complaint. Non-HR reviewers cannot create HR ownership. This is explicit sensitivity labeling, not automatic detection of confidential HR language. Keep sensitive intake labeled; original wording alone cannot guarantee classification. Audit events record the authenticated actor. Filesystem/database access remains a privileged maintenance boundary, not an RLS-protected multi-tenant database service.

## Staff and Call Centre portals

Use `/feedback/staff` or `/feedback/call-centre` with a scoped portal token. Start the dashboard with the organizer store CSV at `TRUGVOX_STORE_MASTER` so each form can populate its store selector.

```powershell
.\.venv\Scripts\python scripts/users.py create west-staff --role reviewer --portal staff --region West
.\.venv\Scripts\python scripts/users.py create west-agent --role reviewer --portal call_centre --region West
```

A portal token can submit only to its assigned portal and receives a feedback reference. Audio-only submission requires online mode. A WAV waits for the configured Groq worker, and the original recording remains separate from the generated transcript. Portal tokens are provisioned locally. Hosted Supabase Auth integration is pending.

## Department Portal

Department users sign in at `http://127.0.0.1:8000/departments`. An administrator can open the same queue from the dashboard navigation. Provision a local reviewer or viewer for one department.

```powershell
.\.venv\Scripts\python scripts/users.py create west-digital --role reviewer --department Digital --region West
.\.venv\Scripts\python scripts/users.py create hr-view --role viewer --department HR --hr
```

Region and store options for department accounts use the same intersecting scopes as other local roles. An HR account requires `--hr`. Viewers can open assigned evidence and follow-up history. Reviewers can also record status changes with a note. The Department Portal reads the current assignment at each request and has no general complaint access.

## Delivery worker

The worker consumes the actual local outbox. Every new event snapshots its complaint/version/review inside the intake/review transaction. The snapshot cannot subsequently be changed. On migration, old events lacking historical snapshots are marked SUPERSEDED; only a current-version event is backfilled. Historical states are not invented.

Delivery uses an atomic lease with a 120-second expiry, one in-flight database event, per-complaint ordering, restart recovery, capped exponential backoff and eight attempts before FAILED. Successful receipts and audit entries commit with the DONE state. Error fields contain generic diagnostics rather than provider bodies or secrets. A CONFLICT holds later events for that complaint; independent complaints continue. Conflicts cannot be blindly retried through the dashboard. Reconciliation remains pending. Exhausted failures can be retried by an authorized administrator with a recorded justification.

The Supabase handler uses the version-check RPC and persists remote versions separately from local versions. It preserves remote human_review. If a response is lost after a successful RPC, it reads back the exact event payload to distinguish a successful replay from a different cloud edit. Receipts are recorded only while the worker still owns an unexpired lease. Provider-level reconciliation is essential for at-least-once delivery.

By default, the worker is DISABLED and makes no network calls. For an explicitly authorized configured runtime, set all of these in the process environment (never Git or chat):

- TRUGVOX_SYNC_ENABLED=1
- SUPABASE_URL (HTTPS)
- SUPABASE_ANON_KEY
- SUPABASE_USER_TOKEN (authenticated user's bearer token, never a service-role key)
- TRUGVOX_ORGANIZATION_ID (UUID)

The initial cloud migration must already be applied and the authenticated user provisioned with the correct organization/scopes. Missing/invalid configuration leaves local operation available with delivery disabled. The server starts/stops the enabled worker through its lifespan. For an explicit one-cycle diagnostic:

```powershell
.\.venv\Scripts\python scripts/worker.py --once
```

The initial Supabase-only pipeline has been extended with checkpointed Google Drive/Sheets delivery and a separate online transcription worker. See GOOGLE_AND_TRANSCRIPTION.md for the current opt-in configuration and recovery behavior. OAuth/session refresh, full online architecture ordering, resumable media, cloud incident/review transport and conflict-resolution UI remain pending. A worker failure never marks model analysis or transcription successful. No external request was executed during this development pass.

Verification: API boundary tests cover wrong-store/region access, HR visibility, aggregate/export/job leakage, direct IDs, read-only writes, reviewer restrictions, immediate revocation and actor audits. Worker tests cover disabled mode, ordered immutable snapshots, backoff, expired-lease recovery, stale-worker rejection, lost-response reconciliation, conflicts, attempt exhaustion and administrator-only retry.
