"""Local department queues, routing provenance and audited follow-ups."""
import hashlib
import json
import time
from typing import Literal

from fastapi import Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.access import Department, principal

NEXT_STATES = {
    'OPEN': ('ACKNOWLEDGED',),
    'ACKNOWLEDGED': ('IN_PROGRESS',),
    'IN_PROGRESS': ('RESOLVED',),
    'RESOLVED': ('IN_PROGRESS',),
}
# One row per (complaint, department). The main route is the incident, the human review or the model's main issue.
# When neither an incident nor a review overrides the model, each other department that owns one of the model's
# additional issues (other distinct problems in the same feedback) gets its own row, route key and follow-up.
ROUTED = """
WITH base AS (
  SELECT c.*, i.id AS incident_id, i.department AS incident_department, i.version AS incident_version,
    p.id AS prediction_id, p.result AS prediction_result
  FROM visible_complaints c
  LEFT JOIN incidents i ON i.id=(
    SELECT item.id FROM incidents item WHERE item.complaint_id=c.id
    ORDER BY item.updated DESC,item.id DESC LIMIT 1
  ) AND i.state<>'DISMISSED'
  LEFT JOIN local_predictions p ON p.id=(
    SELECT item.id FROM local_predictions item WHERE item.complaint_id=c.id
    ORDER BY item.created DESC,item.id DESC LIMIT 1
  )
), main AS (
  SELECT b.id AS route_id,
    CASE WHEN b.incident_id IS NOT NULL THEN b.incident_department
         WHEN b.review IS NOT NULL THEN CASE WHEN json_extract(b.review,'$.actionable')=1
              THEN json_extract(b.review,'$.department') END
         WHEN json_extract(b.prediction_result,'$.actionable')=1 THEN json_extract(b.prediction_result,'$.owner_department')
    END AS department,
    CASE WHEN b.incident_id IS NOT NULL THEN 'incident'
         WHEN b.review IS NOT NULL THEN 'human_review' ELSE 'model' END AS routing_source,
    CASE WHEN b.incident_id IS NOT NULL THEN 'incident:'||b.incident_id
         WHEN b.review IS NOT NULL THEN 'review:'||coalesce(CAST((
           SELECT a.id FROM audit a WHERE a.complaint_id=b.id AND a.event='HUMAN_REVIEW'
           ORDER BY a.id DESC LIMIT 1
         ) AS TEXT),'legacy')
         ELSE 'prediction:'||b.prediction_id END AS route_key,
    b.version||':'||coalesce(b.incident_version,0)||':'||coalesce(b.prediction_id,'') AS route_version,
    coalesce(json_extract(b.review,'$.severity'),json_extract(b.prediction_result,'$.severity')) AS severity,
    CASE WHEN b.incident_id IS NULL THEN coalesce(json_extract(b.review,'$.issue_type_id'),
         json_extract(b.prediction_result,'$.issue_type_id')) END AS issues,
    b.incident_id IS NULL AND b.review IS NULL AS model_routed, b.prediction_result
  FROM base b
), extra AS (
  SELECT m.route_id, json_extract(e.value,'$.owner_department') AS department, m.route_key, m.route_version, m.department AS main_department,
    min(CASE json_extract(e.value,'$.severity') WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END) AS rank,
    group_concat(json_extract(e.value,'$.issue_type_id')) AS issues
  FROM main m, json_each(m.prediction_result,'$.additional_issues') e
  WHERE m.model_routed AND json_extract(e.value,'$.actionable')=1
  GROUP BY m.route_id, json_extract(e.value,'$.owner_department')
), routes AS (
  SELECT route_id, department, routing_source, route_key, route_version, severity, issues FROM main
  UNION ALL
  SELECT route_id, department, 'model', route_key||':'||department, route_version,
    CASE rank WHEN 0 THEN 'critical' WHEN 1 THEN 'high' WHEN 2 THEN 'medium' ELSE 'low' END, issues
  FROM extra WHERE department IS NOT main_department
), candidates AS (
  SELECT b.*, r.department, r.routing_source, r.route_key, r.route_version, r.severity, r.issues
  FROM base b JOIN routes r ON r.route_id=b.id
), routed AS (
  SELECT c.*, coalesce(f.state,'OPEN') AS followup_state, coalesce(f.version,0) AS followup_version
  FROM candidates c
  LEFT JOIN department_followups f ON f.complaint_id=c.id AND f.department=c.department AND f.route_key=c.route_key
  WHERE c.department IN ('Store Ops','HR','Supply Chain','Merchandising','Digital')
    AND (c.department<>'HR' OR scope_hr()=1)
)
"""


class Followup(BaseModel):
    state: Literal['ACKNOWLEDGED', 'IN_PROGRESS', 'RESOLVED']
    note: str = Field(min_length=1, max_length=2000)
    version: int = Field(ge=0)
    route: str = Field(min_length=1, max_length=200)


def portal_user():
    user = principal.get()
    if user is None or (user.role != 'admin' and user.department is None):
        raise HTTPException(403, 'Department or administrator access required')
    return user


def route_token(row):
    return row['route_key'] + ':' + row['route_version']


def summary(row):
    payload = json.loads(row['payload'])
    state = row['followup_state']
    return {
        'id': row['id'], 'department': row['department'], 'routing_source': row['routing_source'],
        'severity': row['severity'], 'created': row['created'], 'state': state,
        'version': row['followup_version'], 'route': route_token(row), 'next_states': NEXT_STATES[state],
        'store_id': payload['store_id'], 'region': payload['region'], 'channel': payload['channel'],
        'issues': row['issues'].split(',') if row['issues'] else [],
    }


def find_complaint(connection, cid, user, department=None, route=None):
    department = user.department or department
    row = connection.execute(
        ROUTED + """SELECT * FROM routed WHERE id=? AND (? IS NULL OR department=?)
          AND (? IS NULL OR route_key||':'||route_version=?) ORDER BY length(route_key),route_key LIMIT 1""",
        (cid, department, department, route, route),
    ).fetchone()
    if row is None:
        raise HTTPException(404, 'Complaint not found in this department')
    return row


def register_departments(app, db, auth, event, data):
    with db() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS department_followups (
                complaint_id TEXT NOT NULL REFERENCES complaints(id),
                department TEXT NOT NULL,
                route_key TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('ACKNOWLEDGED','IN_PROGRESS','RESOLVED')),
                version INTEGER NOT NULL CHECK(version>=1),
                PRIMARY KEY(complaint_id,department,route_key)
            );
            CREATE INDEX IF NOT EXISTS department_audit_route ON audit(complaint_id,event,id DESC);
            CREATE INDEX IF NOT EXISTS department_incident_route ON incidents(complaint_id,updated DESC,id DESC);
        """)

    @app.get('/api/v1/department/queue', dependencies=[Depends(auth)])
    def queue(department: Department | None = None, state: Literal['OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'RESOLVED'] | None = None,
              offset: int = Query(default=0, ge=0), limit: int = Query(default=30, ge=1, le=100)):
        user = portal_user()
        if user.department and department and department != user.department:
            raise HTTPException(403, 'Department is outside your scope')
        department = user.department or department
        condition = ' WHERE (? IS NULL OR department=?) AND (? IS NULL OR followup_state=?)'
        params = (department, department, state, state)
        with db() as connection:
            connection.execute('BEGIN')
            total = connection.execute(ROUTED + 'SELECT count(*) FROM routed' + condition, params).fetchone()[0]
            rows = connection.execute(ROUTED + 'SELECT * FROM routed' + condition + """
                ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                         created DESC,id LIMIT ? OFFSET ?
            """, (*params, limit, offset)).fetchall()
        return {'total': total, 'items': [summary(row) for row in rows], 'department': user.department,
                'hr_access': user.hr_access, 'can_update': user.role != 'viewer'}

    @app.get('/api/v1/department/complaints/{cid}', dependencies=[Depends(auth)])
    def evidence(cid: str, department: Department | None = None):
        user = portal_user()
        with db() as connection:
            connection.execute('BEGIN')
            row = find_complaint(connection, cid, user, department)
            transcript = connection.execute('SELECT result FROM transcripts WHERE complaint_id=?', (cid,)).fetchone()
            image = connection.execute('SELECT 1 FROM staff_images WHERE complaint_id=?', (cid,)).fetchone()
            history = connection.execute("""SELECT detail,created FROM audit
                WHERE complaint_id=? AND event='DEPARTMENT_FOLLOWUP'
                  AND json_extract(detail,'$.department')=?
                  AND json_extract(detail,'$.route_key')=?
                ORDER BY id DESC LIMIT 50""", (cid, row['department'], row['route_key'])).fetchall()
        return {**summary(row), 'text': json.loads(row['payload'])['text'],
                'audio': bool(row['media']), 'image': bool(image),
                'transcript': json.loads(transcript[0])['text'] if transcript else None,
                'history': [{**json.loads(item['detail']), 'created':item['created']} for item in history]}

    @app.get('/api/v1/department/complaints/{cid}/media/{kind}', dependencies=[Depends(auth)])
    def media(cid: str, kind: Literal['audio', 'image'], department: Department | None = None):
        user = portal_user()
        with db() as connection:
            connection.execute('BEGIN')
            row = find_complaint(connection, cid, user, department)
            if kind == 'image':
                image = connection.execute('SELECT content,mime,sha256 FROM staff_images WHERE complaint_id=?', (cid,)).fetchone()
                if image is None:
                    raise HTTPException(404, 'Image evidence not found')
                content, mime, checksum = image
            else:
                if not row['media']:
                    raise HTTPException(404, 'Call recording not found')
                try:
                    content = (data / 'media' / row['media']).read_bytes()
                except FileNotFoundError:
                    raise HTTPException(409, 'Recording evidence is missing') from None
                mime, checksum = 'audio/wav', row['checksum']
            if hashlib.sha256(content).hexdigest() != checksum:
                raise HTTPException(409, 'Evidence checksum mismatch')
        extension = {'audio/wav':'wav', 'image/png':'png', 'image/jpeg':'jpg'}[mime]
        return Response(content, media_type=mime,
                        headers={'Content-Disposition': f'attachment; filename="original-evidence.{extension}"'})

    @app.post('/api/v1/department/complaints/{cid}/followup', dependencies=[Depends(auth)])
    def followup(cid: str, body: Followup):
        user = portal_user()
        if user.role == 'viewer':
            raise HTTPException(403, 'This department account is read-only')
        if not body.note.strip():
            raise HTTPException(422, 'Enter a follow-up note')
        with db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            try:
                row = find_complaint(connection, cid, user, route=body.route)
            except HTTPException:  # the route changed since the page loaded: report it as a conflict below
                row = find_complaint(connection, cid, user)
            if route_token(row) != body.route or row['followup_version'] != body.version:
                raise HTTPException(409, 'Complaint routing or follow-up changed. Reload the case.')
            if body.state not in NEXT_STATES[row['followup_state']]:
                raise HTTPException(409, 'Invalid follow-up transition')
            version = body.version + 1
            connection.execute("""INSERT INTO department_followups VALUES(?,?,?,?,?)
                ON CONFLICT(complaint_id,department,route_key) DO UPDATE
                SET state=excluded.state,version=excluded.version""",
                (cid, row['department'], row['route_key'], body.state, version))
            event(connection, cid, 'DEPARTMENT_FOLLOWUP', {
                'department':row['department'], 'route_key':row['route_key'],
                'state':body.state, 'version':version, 'note':body.note.strip(),
            })
        return {'state':body.state, 'version':version}
