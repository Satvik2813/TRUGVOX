import React, {useCallback, useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';

const DEPARTMENTS = ['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital'];
const STATES = {OPEN: 'Open', ACKNOWLEDGED: 'Acknowledged', IN_PROGRESS: 'In progress', RESOLVED: 'Resolved'};
const ROUTES = {incident: 'Assigned incident', human_review: 'Human review', model: 'Model suggestion'};
const CHANNELS = {online: 'Online review', in_app: 'In-app feedback', staff: 'Staff note', call_centre: 'Call Centre'};
const PAGE = 30;
const EXT = {'image/jpeg': 'jpg', 'image/png': 'png', 'audio/wav': 'wav'};

function CaseDetail({id, department, request, canUpdate, onSaved, onClose, report}) {
  const scope = department ? '?department=' + encodeURIComponent(department) : '';
  const [row, setRow] = useState(null);
  const [next, setNext] = useState('');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const title = useRef(null);

  const load = useCallback(async () => {
    const data = await (await request('department/complaints/' + id + scope)).json();
    setRow(data);
    setNext(data.next_states[0] || '');
  }, [id, scope, request]);

  useEffect(() => { setRow(null); load().catch(report); }, [load, report]);
  useEffect(() => { if (row) title.current?.focus(); }, [row?.version, id]);

  if (!row) return <section className="department-case"><p>Loading complaint…</p></section>;

  async function download(kind) {
    try {
      const blob = await (await request('department/complaints/' + id + '/media/' + kind + scope)).blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'original-evidence.' + (EXT[blob.type] || 'bin');
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { report(error); }
  }

  async function save(event) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    try {
      await request('department/complaints/' + id + '/followup', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({state: next, note, route: row.route, version: row.version}),
      });
      setNote('');
      await onSaved();
      await load();
    } catch (error) { report(error); } finally { setSaving(false); }
  }

  return <section className="department-case">
    <h3 tabIndex={-1} ref={title}>Complaint {id}</h3>
    <p>{[row.department, ROUTES[row.routing_source], STATES[row.state]].join(' · ')}</p>
    {row.issues?.length > 0 && <p>Issues for {row.department}: {row.issues.join(', ')}</p>}
    <h4>Original evidence</h4>
    <p className="department-original">{row.text || 'Original evidence is the call recording.'}</p>
    {row.transcript && <><h4>Generated call transcript</h4><p className="department-original">{row.transcript}</p></>}
    {(row.audio || row.image) && <div className="department-media">
      {row.audio && <button type="button" onClick={() => download('audio')}>Download original WAV</button>}
      {row.image && <button type="button" onClick={() => download('image')}>Download original image</button>}
    </div>}
    {row.history.length > 0 && <><h4>Follow-up history</h4><ul>
      {row.history.map((h, i) => <li key={i}>
        {new Date(h.created * 1000).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata'})} · {h.actor} · {STATES[h.state]} · {h.note}
      </li>)}
    </ul></>}
    {canUpdate && row.next_states.length > 0 && <form onSubmit={save}>
      <label>Move to
        <select value={next} onChange={e => setNext(e.target.value)}>
          {row.next_states.map(s => <option key={s} value={s}>{STATES[s]}</option>)}
        </select>
      </label>
      <label>Follow-up note
        <textarea required maxLength={2000} value={note} onChange={e => setNote(e.target.value)} />
      </label>
      <button disabled={saving}>Save follow-up</button>
    </form>}
    <button type="button" onClick={onClose}>Close complaint</button>
  </section>;
}

export function DepartmentQueue({request, initial}) {
  const [queue, setQueue] = useState(initial);
  const [department, setDepartment] = useState(initial.department || '');
  const [state, setState] = useState('');
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState(null);
  const [status, setStatus] = useState('');
  const generation = useRef(0);
  const first = useRef(true);
  const report = useCallback(error => setStatus(error.message), []);

  const refresh = useCallback(async () => {
    const current = ++generation.current;
    const params = new URLSearchParams({offset, limit: PAGE});
    if (department) params.set('department', department);
    if (state) params.set('state', state);
    const data = await (await request('department/queue?' + params)).json();
    if (current === generation.current) setQueue(data);
  }, [request, department, state, offset]);

  useEffect(() => {
    if (first.current) { first.current = false; return; }
    refresh().catch(report);
  }, [refresh, report]);

  const choices = initial.department ? [[initial.department, initial.department]]
    : [['', 'All permitted departments'], ...DEPARTMENTS.filter(d => d !== 'HR' || initial.hr_access).map(d => [d, d])];

  return <div className="department-workspace">
    <div className="department-filters">
      <label>Department
        <select value={department} disabled={Boolean(initial.department)}
          onChange={e => { setDepartment(e.target.value); setOffset(0); setOpen(null); }}>
          {choices.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
        </select>
      </label>
      <label>Follow-up status
        <select value={state} onChange={e => { setState(e.target.value); setOffset(0); setOpen(null); }}>
          <option value="">All statuses</option>
          {Object.entries(STATES).map(([v, t]) => <option key={v} value={v}>{t}</option>)}
        </select>
      </label>
    </div>
    <p role="status">{status || `${queue.total} assigned complaint${queue.total === 1 ? '' : 's'}`}</p>
    {open && <CaseDetail key={open.id + open.department} id={open.id} department={open.department} request={request} canUpdate={initial.can_update} report={report}
      onSaved={async () => { await refresh(); setStatus('Follow-up saved and audited.'); }} onClose={() => setOpen(null)} />}
    <div className="department-list">
      {queue.items.map(row => <article key={row.id + row.department}>
        <div>
          <h3>{[CHANNELS[row.channel] || row.channel, row.store_id || 'Unknown store'].join(' · ')}</h3>
          <p>{[row.department, row.issues?.join(', '), row.region, row.severity, STATES[row.state], ROUTES[row.routing_source]].filter(Boolean).join(' · ')}</p>
        </div>
        <button type="button" onClick={() => { setStatus(''); setOpen({id: row.id, department: row.department}); }}>Open complaint</button>
      </article>)}
      {!queue.items.length && <p>No complaints match these filters.</p>}
      <div className="department-pagination">
        <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous page</button>
        <button type="button" disabled={offset + PAGE >= queue.total} onClick={() => setOffset(offset + PAGE)}>Next page</button>
      </div>
    </div>
  </div>;
}

// Embedded in the admin dashboard with its own authenticated request function.
window.renderDepartmentPortal = async (mount, request) => {
  const initial = await (await request('department/queue')).json();
  createRoot(mount).render(<DepartmentQueue request={request} initial={initial} />);
};

function StandalonePortal() {
  const [health, setHealth] = useState(null);
  const [session, setSession] = useState(null);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const token = useRef('');

  useEffect(() => {
    fetch('/api/v1/health').then(r => { if (!r.ok) throw new Error('Portal availability could not be checked.'); return r.json(); })
      .then(setHealth).catch(error => setStatus(error.message));
  }, []);

  const request = useCallback(async (path, options = {}) => {
    const response = await fetch('/api/v1/' + path, {...options, headers: {...options.headers, Authorization: 'Bearer ' + token.current}});
    if (!response.ok) throw new Error((await response.json()).detail || 'Unable to load the department queue.');
    return response;
  }, []);

  const hosted = health?.portal_auth === 'SUPABASE';

  async function login(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    setBusy(true);
    try {
      const secret = form.elements.secret.value;
      form.elements.secret.value = '';
      if (hosted) {
        const response = await fetch('/api/v1/portal-login', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({portal: 'department', email: form.elements.email.value.trim(), password: secret})});
        if (!response.ok) throw new Error('Sign-in failed. Check your account or try again shortly.');
        token.current = (await response.json()).access_token;
      } else {
        token.current = secret.trim();
      }
      const initial = await (await request('department/queue')).json();
      setSession(initial);
      setStatus('');
    } catch (error) {
      token.current = '';
      setStatus(error.message);
    } finally { setBusy(false); }
  }

  return <>
    <header className="portal-header">
      <a className="portal-brand" href="/"><img src="/brand/wordmark.png" alt="TRUGVOX" width="748" height="154" /><span>Saffron Retail Group</span></a>
      <nav aria-label="Workspace"><a href="/">Admin dashboard <span aria-hidden="true">↗</span></a></nav>
    </header>
    <main id="department-page" className="department-page">
      <div className="department-masthead">
        <div><p className="brand-kicker">Complaint follow-up</p><h1>Department Portal</h1>
          <p>Review assigned complaints and record their progress.</p></div>
        <img src="/brand/icon.png" alt="" width="310" height="320" />
      </div>
      {!session ? <form method="post" onSubmit={login}>
        {hosted && <label>Account email<input type="email" name="email" autoComplete="username" required /></label>}
        <label>{hosted ? 'Supabase account password' : 'Department access token'}
          <input name="secret" type="password" required autoComplete={hosted ? 'current-password' : 'off'} />
        </label>
        <button type="submit" disabled={busy || !health}>Open queue</button>
      </form> : <button type="button" onClick={() => { token.current = ''; setSession(null); }}>Lock portal</button>}
      <p role="status">{status}</p>
      {session && <DepartmentQueue request={request} initial={session} />}
    </main>
  </>;
}

const standalone = document.getElementById('department-root');
if (standalone) createRoot(standalone).render(<StandalonePortal />);
