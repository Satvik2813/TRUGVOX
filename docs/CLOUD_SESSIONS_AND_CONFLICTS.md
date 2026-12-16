# Cloud sessions and delivery conflicts

Delivery remains opt-in through the existing worker configuration. For Google refresh, provide `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_REFRESH_TOKEN` from an authorized OAuth grant for the configured Drive and Sheets resources. An optional `GOOGLE_ACCESS_TOKEN` can seed the first request. For Supabase, use `SUPABASE_REFRESH_TOKEN` from the authorized user's session alongside the project URL, publishable key and organization ID. An optional `SUPABASE_USER_TOKEN` seeds the first request. The two existing access-token-only configurations still work. [Google offline access](https://developers.google.com/identity/protocols/oauth2/web-server#offline) and [Supabase session refresh](https://supabase.com/docs/reference/javascript/auth-refreshsession).

The worker refreshes when a known expiry is within 30 seconds, or after an HTTP 401, and retries the rejected request once. SQLite serializes concurrent refreshes in the same data directory and records rotated tokens for subsequent processes. The session store `provider-sessions.db` is separate from complaint backups. Protect the application data directory with the OS account's file permissions. If a grant is revoked or expires, supply a newly authorized session. A crash after the provider rotates a refresh token and before the local commit may also require reauthorization.

In **Processing jobs**, a scoped administrator can open **Review conflict**. For a Supabase version conflict the panel displays the queued event and the current cloud record, including any cloud human review.

- **Keep cloud version** retires queued events through the displayed local version. Local evidence and reviews remain in their existing records. Later changes can synchronize against the observed cloud version.
- **Retry against reviewed cloud version** queues the local snapshot for an atomic version check. The existing cloud human review remains in its separate field. The action is available when the evidence and sensitivity match. A cloud edit after review raises a new conflict.
- **Retry after provider repair** requeues other provider conflicts after the administrator checks the destination. Normal Google row, file and integrity checks still apply.

Every decision requires a justification and records the administrator, event, action and version in the audit history. Local edits made while deciding to keep the cloud version invalidate that decision. Cloud preview requires configured Supabase access, a matching organization, region and store, and HR permission for restricted evidence.

Verification used mocked HTTP with synthetic records and tokens. Hosted provider acceptance awaits authorized credentials.
