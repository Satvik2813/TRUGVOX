"""Review potential cross-channel duplicates without mutating original evidence."""
import json
import time as clock
import unicodedata
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.access import principal
from backend.portals import IST

MATCH_WINDOW = 3 * 86400
SEARCH_LIMIT = 4000


def normalized(text):
    # Case and whitespace differences do not change the candidate evidence.
    return ' '.join(unicodedata.normalize('NFC', text).casefold().split())


NEAR_THRESHOLD = 0.6


def match(payload):
    text = normalized(payload['text'])
    if len(text) < 24 or len(text.split()) < 5 or not payload.get('store_id') or not payload.get('region'):
        return None
    return (payload['region'], payload['store_id'], text)


def shingles(text):
    words = [w.strip('.,!?;:"\'()') for w in text.split()]
    words = [w for w in words if w]
    return set(words) | {a + ' ' + b for a, b in zip(words, words[1:])}


def similarity(left, right):
    """Jaccard similarity of word and word-pair sets; 1.0 for identical normalized text."""
    if left == right:
        return 1.0
    a, b = shingles(left), shingles(right)
    return len(a & b) / len(a | b) if a and b else 0.0


class Decision(BaseModel):
    first: str = Field(min_length=1, max_length=100)
    second: str = Field(min_length=1, max_length=100)
    state: Literal['LINKED', 'DISMISSED']
    version: int = Field(ge=0)
    note: str = Field(min_length=1, max_length=2000)


def register_duplicates(app, db, auth):
    with db() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS duplicate_decisions (
                first TEXT NOT NULL REFERENCES complaints(id),
                second TEXT NOT NULL REFERENCES complaints(id),
                state TEXT NOT NULL CHECK(state IN ('LINKED','DISMISSED')),
                version INTEGER NOT NULL CHECK(version>0),
                note TEXT NOT NULL,
                PRIMARY KEY(first,second), CHECK(first<second)
            );
            CREATE TABLE IF NOT EXISTS duplicate_decision_history (
                first TEXT NOT NULL,
                second TEXT NOT NULL,
                version INTEGER NOT NULL,
                state TEXT NOT NULL,
                note TEXT NOT NULL,
                actor TEXT NOT NULL,
                created REAL NOT NULL,
                PRIMARY KEY(first,second,version),
                FOREIGN KEY(first,second) REFERENCES duplicate_decisions(first,second)
            );
        """)

    @app.get('/api/v1/duplicates', dependencies=[Depends(auth)])
    def candidates(until: date | None = None, days: int = Query(default=30, ge=1, le=90)):
        if until is None:
            from backend.emerging import WEEK, latest_data_week, week_of
            with db() as connection:
                until = datetime.now(IST).date()
                last = latest_data_week(connection, week_of(datetime.now(timezone.utc).timestamp()))
                recent = connection.execute('SELECT count(*) FROM complaints WHERE created>=?',
                                            ((datetime.now(IST) - timedelta(days=days)).timestamp(),)).fetchone()[0]
                # A few fresh test reports on top of an imported history: open on the latest week of real data.
                if last is not None and recent < 50:
                    until = last + WEEK - timedelta(days=1)
        if not date(2000,1,1) <= until < date.max:
            raise HTTPException(422, 'Choose a valid last date')
        end = datetime.combine(until + timedelta(days=1), time.min, IST).timestamp()
        start = end - days * 86400
        with db() as connection:
            connection.execute('BEGIN')
            records = connection.execute("""SELECT id,created,payload FROM visible_complaints
                WHERE created>=? AND created<? ORDER BY created DESC,id LIMIT ?""",
                (start, end, SEARCH_LIMIT+1)).fetchall()
            decisions = {(row['first'],row['second']):row for row in connection.execute("""
                SELECT d.* FROM duplicate_decisions d
                JOIN visible_complaints a ON a.id=d.first
                JOIN visible_complaints b ON b.id=d.second
                WHERE a.created>=? AND a.created<? AND b.created>=? AND b.created<?""", (start,end,start,end))}
        groups = defaultdict(lambda: defaultdict(list))  # (region, store) -> channel -> members
        pairs = []
        truncated = len(records) > SEARCH_LIMIT
        for row in records[:SEARCH_LIMIT]:
            payload = json.loads(row['payload'])
            key = match(payload)
            if key is None:
                continue
            member = {'id':row['id'], 'created':row['created'], 'channel':payload['channel']}
            location = key[:2]
            for channel, entries in groups[location].items():
                if channel == member['channel']:
                    continue
                for other in entries:
                    if other['created'] - row['created'] > MATCH_WINDOW:
                        break
                    score = similarity(key[2], other['text'])
                    if score < NEAR_THRESHOLD:
                        continue
                    pair = decisions.get(tuple(sorted((member['id'],other['id']))))
                    if len(pairs) == 100:
                        return {'pairs': pairs, 'truncated': True}
                    pairs.append({'first':member, 'second':{k: v for k, v in other.items() if k != 'text'},
                                  'region':key[0], 'store_id':key[1], 'similarity':round(score, 3),
                                  'match':'exact' if score == 1.0 else 'near',
                                  'state':pair['state'] if pair else 'PENDING', 'version':pair['version'] if pair else 0,
                                  'note':pair['note'] if pair else None})
            groups[location][member['channel']].append({**member, 'text': key[2]})
        return {'pairs':pairs, 'truncated':truncated}

    @app.post('/api/v1/duplicates/decision', dependencies=[Depends(auth)])
    def decide(body: Decision):
        first, second = sorted((body.first,body.second))
        if first == second or not body.note.strip():
            raise HTTPException(422, 'Select two different complaints and enter a note')
        with db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            rows = connection.execute("SELECT id,created,payload FROM visible_complaints WHERE id IN (?,?) ORDER BY id",
                                      (first,second)).fetchall()
            if len(rows) != 2:
                raise HTTPException(404, 'Duplicate candidate unavailable in your scope')
            a, b = rows
            left, right = json.loads(a['payload']), json.loads(b['payload'])
            key, other_key = match(left), match(right)
            if (key is None or other_key is None or key[:2] != other_key[:2]
                    or similarity(key[2], other_key[2]) < NEAR_THRESHOLD or left['channel'] == right['channel']
                    or abs(a['created']-b['created']) > MATCH_WINDOW):
                raise HTTPException(422, 'These records do not meet the matching criteria')
            saved = connection.execute('SELECT version FROM duplicate_decisions WHERE first=? AND second=?',
                                       (first,second)).fetchone()
            if body.version != (saved['version'] if saved else 0):
                raise HTTPException(409, 'Duplicate decision changed. Reload candidates.')
            version = body.version+1
            connection.execute("""INSERT INTO duplicate_decisions VALUES(?,?,?,?,?)
                ON CONFLICT(first,second) DO UPDATE SET state=excluded.state,version=excluded.version,note=excluded.note""",
                (first,second,body.state,version,body.note.strip()))
            connection.execute('INSERT INTO duplicate_decision_history VALUES(?,?,?,?,?,?,?)',
                               (first,second,version,body.state,body.note.strip(),principal.get().id,clock.time()))
        return {'state':body.state,'version':version}
