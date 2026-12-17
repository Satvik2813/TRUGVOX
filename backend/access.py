"""Per-request local principals and scoped read views; no caller-supplied roles."""
import json
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal
from fastapi import HTTPException

Department = Literal['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital']


@dataclass(frozen=True)
class Principal:
    id: str
    role: str
    regions: tuple = ()
    stores: tuple = ()
    hr_access: bool = False
    intake_portal: str | None = None
    department: Department | None = None

principal = ContextVar('local_principal', default=None)

def allowed(payload, review=None):
    p = principal.get()
    if p is None:  # trusted non-request maintenance / initialization
        return True
    body = json.loads(payload) if isinstance(payload, str) else payload
    r = json.loads(review) if isinstance(review, str) else review
    hr = body.get('sensitive_hr', False) or (r or {}).get('department') == 'HR'
    return (not p.regions or body['region'] in p.regions) and (not p.stores or body['store_id'] in p.stores) and (not hr or p.hr_access)

def require_intake(body):
    if not allowed(body.model_dump()):
        raise HTTPException(403, 'Complaint is outside your authorized store/region or HR scope')

def require_hr(department):
    p = principal.get()
    if department == 'HR' and p and not p.hr_access:
        raise HTTPException(403, 'HR permission required')

def require_record(c, cid):
    if not c.execute('SELECT 1 FROM visible_complaints WHERE id=?', (cid,)).fetchone():
        raise HTTPException(404, 'Complaint not found')

def scope_connection(c, *, offline=True):
    c.create_function('scope_offline', 0, lambda: int(offline))
    c.create_function('scope_allows', 2, lambda payload, review: int(allowed(payload, review)))
    c.create_function('scope_hr', 0, lambda: int(principal.get() is None or principal.get().hr_access))
    c.executescript('''
      CREATE TEMP VIEW visible_complaints AS SELECT * FROM main.complaints c
      WHERE scope_allows(c.payload,c.review)=1
      AND (scope_offline()=1 OR json_extract(c.payload,'$.intake_source') IS NOT 'organizer_csv')
      AND (scope_hr()=1 OR (NOT EXISTS(
        SELECT 1 FROM main.prediction_hr_restrictions h WHERE h.complaint_id=c.id) AND NOT EXISTS(
        SELECT 1 FROM main.incidents i WHERE i.complaint_id=c.id AND (i.department='HR' OR EXISTS (
          SELECT 1 FROM main.incident_events e WHERE e.incident_id=i.id AND e.department='HR')))));
      CREATE TEMP VIEW visible_incidents AS SELECT * FROM main.incidents
        WHERE complaint_id IN (SELECT id FROM visible_complaints);
      CREATE TEMP VIEW visible_jobs AS SELECT rowid AS rowid,* FROM main.jobs
        WHERE complaint_id IN (SELECT id FROM visible_complaints);
      CREATE TEMP VIEW visible_outbox AS SELECT rowid AS rowid,* FROM main.outbox
        WHERE complaint_id IN (SELECT id FROM visible_complaints);
    ''')
