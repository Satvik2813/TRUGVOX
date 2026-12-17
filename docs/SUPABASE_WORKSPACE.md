# Supabase workspace and Realtime

Apply the two migrations in order to an authorized Supabase environment. The workspace migration introduces profiles, region and store directories, departments, model version metadata, scoped predictions, incidents and history, evidence references, human reviews, processing jobs, sync history and regional reports. The migration backfills directory entries for existing complaints. Provision new stores and regions through the trusted database administration path before syncing their complaints. Store IDs are keyed together with organization and region.

The existing complaint compare-and-swap RPC remains the complaint sync entry point. The review RPC, `trugvox_review_complaint`, accepts the complaint UUID, expected version and review object. It uses the caller's RLS permissions and appends review history as part of the complaint update. Database triggers record audit and sync entries.

Set `TRUGVOX_REALTIME_ENABLED=1` alongside the existing Supabase delivery configuration to enable the server subscription. Only the designated activity table is subscribed to. Its insert events carry scope, resource type and timing. The server uses the configured user session and obtains an RLS-filtered snapshot on connect and after new activity. Heartbeats detect closed connections, failures use capped reconnect backoff, and refreshed access tokens establish a new subscription. The panel shows up to 20 recent entries accessible to the local user, drawn from a bounded cloud snapshot. Data appears after the heartbeat batch and the dashboard's next status check. The panel clears its cached activity during a disconnect and reloads recent entries after reconnect. It is an activity view, with local evidence and cloud reconciliation handled by their existing workflows.

Run the local SQL harness with `node tools/test-rls.mjs` and the application suite with `python -m pytest -q --basetemp=.test-tmp-24`. PGlite provides PostgreSQL and test Auth identities for both migrations. The loopback WebSocket tests exercise subscription, heartbeat, reconnect, event readback and local scope filtering with mocked PostgREST. Docker Desktop's engine was unavailable on this machine. The CLI migration list and advisors could not connect to the local stack, so full Supabase stack behavior still needs acceptance testing. [Supabase Postgres Changes](https://supabase.com/docs/guides/realtime/postgres-changes) and [Realtime protocol](https://supabase.com/docs/guides/realtime/protocol).

## Local workspace writes

Apply all four migrations in order. Provision the destination organization, stores, regions, department codes matching the local department labels, and approved model versions. The existing authenticated Supabase delivery account must have reviewer or administrator membership for the records it sends. Google-only delivery does not send the normalized workspace records.

Incident creation and lifecycle updates queue a snapshot with the incident history in the same local transaction. Startup also queues the latest snapshot for existing incidents. Incident and prediction writes wait for a successful Supabase complaint delivery. Per-incident ordering prevents a later revision from skipping a failed or conflicting earlier one. The database records idempotent event receipts and checks the previous incident revision. Normalized conflicts are visible in Processing jobs.

The prediction endpoint runs the explicitly injected verified engine and validates its issue ID against the supplied organizer taxonomy. Both sides verify evidence offsets and quotes against original complaint text. Hosted prediction delivery requires a corresponding cloud model version. The test engine and taxonomy are fixtures and the default runtime has no verified artifacts configured.

Use **Regional report → Queue cloud summary** with an explicit UTC date range. Publishing requires regional access without a store restriction. The outbox carries the complaint, review, and incident counts, without evidence quotes or generated document files. Summaries produced with HR access are restricted to HR-authorized cloud readers. Repeating publication with the same scope, dates and counts returns the same queued record.

The local tests cover snapshot version ordering and restart, missing parents, repeat publication, permission checks, and isolated incident conflicts. The PostgreSQL harness covers the actual RPC, receipt replay, history, stale revision rejection, evidence validation and aggregate-only report writes.

## Incident reconciliation

In **Processing jobs**, a scoped local administrator can open **Reconcile incident** and compare the local state with the current Supabase state and recent cloud history. The cloud incident must match the local organization, complaint, store and region. Restricted history requires HR access. Enter a justification and select a resolution.

- **Keep cloud version** retires queued local edits through the reviewed version. Local records and their histories stay available. A later local lifecycle change uses the reviewed cloud revision as its starting point.
- **Queue local state** retires the reviewed queued edits and sends the latest local state and department with a new resolution entry. Supabase retains its prior history entries and title. Detailed local history remains in the local incident and archived queue snapshots.

Changing either side before confirmation invalidates the review. Changing the cloud revision before delivery raises another conflict. The RPC requires a scoped Supabase administrator for reconciliation and subsequent writes to a reconciled incident. Reviewers can continue the normal delivery path for incidents without a reconciliation decision. If the matching cloud incident is unavailable, repair its cloud access or identity before reopening the conflict. The default offline runtime keeps the dashboard and local records available.
