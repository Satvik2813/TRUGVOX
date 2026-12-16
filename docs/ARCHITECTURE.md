# Architecture

FastAPI modular monolith serves a self-contained HTML/CSS/JavaScript interface. No CDN assets, fonts, JavaScript packages or cloud resources are needed at runtime. SQLite uses WAL, foreign keys and transactional writes. Media is stored as UUID-named files outside Git, with SHA-256 recorded in SQLite. Text always remains original. Human reviews are separate records, carry a version, and append audit history and an outbox event atomically.

The local service binds only to 127.0.0.1. A generated bearer token grants full local operator access. This deliberately limited mode is not cloud RBAC. No CORS is enabled. Frontend uses textContent for evidence. CSV exports neutralize formula prefixes. The API does not execute complaint text or deserialize model files.

`backend/intelligence.py` defines schema, exact evidence checks and taxonomy membership checks. No verified production engine is installed. Health explicitly reports unavailable inference. Production models must be integrated through this contract, with revision, license, checksums and independent evaluation recorded before enabling inference.

Target cloud flow remains Supabase + Google Drive/Sheets + online Groq transcription. These integrations are pending. Outbox stores each complaint version; a future worker must compare remote versions, preserve human corrections, use idempotent delivery, lease jobs, cap retries and surface conflicts. It must not treat queue insertion as successful synchronization.

Competition execution is isolated under competition/. Organizer taxonomy, evaluator and exact command specification are required before implementing submission output. No official format is guessed.
