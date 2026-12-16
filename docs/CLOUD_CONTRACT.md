# Prepared cloud contract

Migration created with Supabase CLI: supabase/migrations/20261216171718_trugvox_foundation.sql. No project was selected, changed, upgraded or deployed. Docker Desktop's Linux daemon is not running, so full local Supabase stack tests were unavailable. The migration was executed in PGlite, an embedded PostgreSQL runtime, using auth.users and auth.uid test stand-ins.

Implemented cloud foundation: organizations, privileged-provisioned memberships with organization/region/store scope, roles, separate HR access, complaints with immutable evidence and scope, versioned compare-and-swap sync RPC, append-only application audit events and RLS. Memberships are self-readable but cannot be provisioned or edited by authenticated application users. Privileged administrative provisioning is deliberately outside the client API. User-editable JWT metadata is not used for authorization. The SQL uses security-invoker functions; callers retain RLS constraints. Human reviews are preserved during sync; the sync RPC does not accept review corrections.

Run:

```powershell
npm ci --prefix tools
node tools/test-rls.mjs
```

Verified: migration syntax/execution, allowed-store visibility, wrong-store exclusion, cross-organization exclusion, HR restriction, anonymous denial, inability to edit membership, stale version rejection, direct/RPC evidence mutation rejection, and audit creation. Hosted Supabase behavior, API exposure, Realtime, session revocation and cloud authentication remain unverified. This is the initial cloud schema, not the complete product data model; dedicated profiles, region/store directories, model/prediction tables, incidents and reporting tables remain pending.

Adapters in backend/transports.py accept an injected httpx.Client and an explicit enabled flag. Defaults forbid any request. Provider errors exclude response bodies and credentials. Google writes RAW values to a separately configured/inspected tab, and records event IDs. The Drive multipart implementation is capped at 5 MiB; larger media needs resumable upload. Sheets lookup-then-append is replay resistant for a single serialized worker, but not atomic across workers. Drive lookup/upload has the same race limitation. The application must not enable these adapters until provider idempotency, OAuth refresh, worker serialization and crash/reconciliation tests are complete. Groq requests original-language transcription only. Free quota/credentials are still required before live use; no paid usage is authorized.

Documentation consulted:
- https://supabase.com/changelog.md
- https://supabase.com/docs/guides/database/postgres/row-level-security
- https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/append
- https://developers.google.com/workspace/drive/api/guides/manage-uploads
- https://console.groq.com/docs/speech-to-text
