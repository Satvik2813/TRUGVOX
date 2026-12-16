# Local operations

Launch using scripts/start.ps1; use the generated operator.token from your private data directory. The running server is loopback only. All locally authorized operators can view HR records; this is not multiuser role-scoped deployment.

Dashboard views: Overview, Review queue, Incidents, Store analytics, Regional report, Data import, Processing jobs and Settings. Incident creation is available from a complaint evidence viewer. Status changes proceed sequentially; resolved/dismissed incidents can reopen into INVESTIGATING. Every change requires a note. Human review is independent of pending analysis/transcription.

Regional reports use receipt time in UTC. Severity and routing distributions derive only from human reviews. Original evidence is quoted exactly. Reports do not invent official issue categories or AI recommendations. Print / Save PDF uses the browser; no standalone PDF generation is claimed.

CSV columns: text,store_id,region,channel and optional language. UTF-8, at most 1,000 rows and 2 MiB. Every row is validated before intake. Writes are per-row transactions; a crash can leave a partial import, and replaying the identical file safely resumes with the same IDs. Changed files get new keys. This deliberately does not assume matching text means the same complaint.

Backup (contains private complaint evidence; protect the archive):

```powershell
.\.venv\Scripts\python scripts/backup.py backup C:\Users\satvi\.trugvox C:\Users\satvi\trugvox-backup.zip
.\.venv\Scripts\python scripts/backup.py restore C:\Users\satvi\trugvox-backup.zip C:\Users\satvi\.trugvox-restored
```

Backup excludes operator credentials; a restored application generates a new token. Existing destinations are rejected. To use restored data, stop the server, set TRUGVOX_DATA to the new directory and start again. Keep archives outside Git. Backups currently buffer media in memory; large archives need a streaming implementation. Treat archives as trusted local backups; importing arbitrary third-party database archives is not supported.

The durable queue module is an independently tested primitive, not an active cloud worker. At-least-once retries require provider-side idempotency before integration. Queue errors store a generic diagnostic so provider secrets do not enter the queue. No external connections occur during local workflows.
