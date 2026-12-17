"""Local import of the organizer feedback format without cloud delivery."""
import csv
import hashlib
import io
import json
import re
import uuid
from datetime import datetime

from fastapi import Depends, File, HTTPException, UploadFile

from backend.access import principal
from backend.portals import CHANNELS, IST

COLUMNS = {'feedback_id', 'channel', 'created_at', 'store_id', 'rating', 'text'}
CHANNEL_BY_SOURCE = {official: internal for internal, official in CHANNELS.items()}
FEEDBACK_ID = re.compile(r'[A-Za-z0-9_-]{1,100}', re.ASCII)
IMPORT_LIMIT = 20 * 1024 * 1024


def parse_feedback(raw, stores):
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
    if not reader.fieldnames or len(reader.fieldnames) != len(COLUMNS) or set(reader.fieldnames) != COLUMNS:
        raise ValueError('Expected feedback_id, channel, created_at, store_id, rating and text columns')
    records = {}
    for row in reader:
        try:
            if None in row or None in row.values():
                raise ValueError('Wrong number of columns')
            fid = row['feedback_id']
            if not FEEDBACK_ID.fullmatch(fid) or fid in records:
                raise ValueError('Invalid or repeated feedback ID')
            channel = CHANNEL_BY_SOURCE.get(row['channel'])
            if channel is None:
                raise ValueError('Unknown organizer channel')
            created = datetime.strptime(row['created_at'], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=IST).timestamp()
            store = row['store_id'] or None
            if store is not None and store not in stores:
                raise ValueError('Store ID is absent from the configured store master')
            rating = row['rating'] or None
            if rating is not None and (rating not in {'1','2','3','4','5'} or channel not in ('online','in_app')):
                raise ValueError('Rating must be empty or a valid customer rating')
            if not row['text'].strip() or len(row['text']) > 20000:
                raise ValueError('Feedback text is empty or too long')
            payload = {
                'text': row['text'], 'channel': channel, 'store_id': store,
                'region': stores[store]['region'] if store else None, 'rating': int(rating) if rating else None,
                'intake_source': 'organizer_csv', 'source_feedback_id': fid, 'sensitive_hr': False,
            }
            records[fid] = (created, json.dumps(payload, ensure_ascii=False, sort_keys=True))
            if len(records) > 50000:
                raise ValueError('Import supports at most 50,000 rows')
        except ValueError as exc:
            raise ValueError(f'CSV line {reader.line_num}: {exc}') from exc
    if not records:
        raise ValueError('No feedback rows found')
    return records


def register_organizer_import(app, db, auth, event, stores, mode):
    with db() as connection:
        connection.executescript("""
            CREATE TRIGGER IF NOT EXISTS organizer_offline_outbox
            BEFORE INSERT ON outbox
            WHEN (SELECT json_extract(payload,'$.intake_source') FROM complaints WHERE id=NEW.complaint_id)='organizer_csv'
            BEGIN
              SELECT RAISE(IGNORE);
            END;
        """)

    @app.post('/api/v1/import/organizer', dependencies=[Depends(auth)], status_code=201)
    async def import_organizer(file: UploadFile = File(...)):
        user = principal.get()
        if user.role != 'admin' or user.stores or user.regions or not user.hr_access:
            raise HTTPException(403, 'A full-scope local administrator is required')
        if mode != 'offline':
            raise HTTPException(409, 'Organizer feedback import requires offline mode')
        if not stores:
            raise HTTPException(409, 'Configure the official store master before importing')
        raw = await file.read(IMPORT_LIMIT + 1)
        if len(raw) > IMPORT_LIMIT:
            raise HTTPException(413, 'Organizer CSV limit is 20 MiB')
        try:
            records = parse_feedback(raw, stores)
        except (UnicodeError, ValueError, csv.Error) as exc:
            raise HTTPException(422, str(exc)) from exc
        digest = hashlib.sha256(raw).hexdigest()
        inserted = 0
        with db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            existing = {row['idempotency']: (row['created'], row['payload']) for row in connection.execute(
                "SELECT idempotency,created,payload FROM complaints WHERE idempotency GLOB 'organizer:*'")}
            for fid, (created, payload) in records.items():
                key = 'organizer:' + fid
                if key in existing:
                    if existing[key] != (created, payload):
                        raise HTTPException(409, 'An organizer feedback ID already has different evidence')
                    continue
                cid = str(uuid.uuid4())
                connection.execute("""INSERT INTO complaints(id,idempotency,payload,status,created)
                    VALUES(?,?,?,'ANALYSIS_PENDING',?)""", (cid, key, payload, created))
                event(connection, cid, 'ORGANIZER_IMPORTED', {'source_feedback_id':fid, 'file_sha256':digest})
                inserted += 1
        return {'rows':len(records), 'inserted':inserted, 'existing':len(records)-inserted, 'sha256':digest}
