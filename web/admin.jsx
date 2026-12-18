// TRUGVOX admin dashboard (React). Evidence is always rendered as text, never markup.
import React, {createContext, useCallback, useContext, useEffect, useMemo, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {DepartmentQueue} from './department.jsx';

const DEPARTMENTS = ['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital'];
const SEVERITIES = ['low', 'medium', 'high', 'critical'];
const REGIONS = ['North', 'South', 'East', 'West', 'Central'];
const CHANNEL_LABEL = {online: 'Online review', in_app: 'In-app feedback', staff: 'Staff note', call_centre: 'Call centre'};
const OFFICIAL = {online: 'online_review', in_app: 'in_app', staff: 'staff_shift_note', call_centre: 'call_centre_ticket'};
const OFFICIAL_LABEL = {online_review: 'Online reviews', in_app: 'In-app feedback', staff_shift_note: 'Staff notes', call_centre_ticket: 'Call centre'};
const IST = {timeZone: 'Asia/Kolkata'};
const when = v => v ? new Date(typeof v === 'number' ? v * 1000 : v).toLocaleString('en-IN', IST) : '—';
const statusLabel = r => r.review ? 'Human reviewed' : r.analyzed ? 'Analyzed' : r.status;
const pct = v => v == null ? '—' : (100 * v).toFixed(1) + '%';

const PAGES = {
  'Overview': ['SAFFRON RETAIL GROUP', 'Operations overview', 'Track feedback, review priority cases, and follow up on store issues.'],
  'Channel dashboards': ['FEEDBACK CHANNELS', 'Channel dashboards', 'Volume, ratings and recent records for each of the four official channels.'],
  'Cloud results': ['ONLINE MODE', 'Cloud results', 'Processed results read back from Supabase under row-level security.'],
  'Online reviews': ['FEEDBACK INTAKE', 'Online reviews', 'Preserve the customer’s original review and turn it into a traceable operational report.'],
  'Internal feedback': ['FEEDBACK INTAKE', 'Internal feedback', 'In-app comments, staff shift notes and call-centre transcripts with their original wording.'],
  'Store directory': ['STORE NETWORK', 'Store directory', 'Official store metadata and footfall.'],
  'Department Portal': ['COMPLAINT FOLLOW-UP', 'Department Portal', 'Review assigned evidence and record department actions.'],
  'Review queue': ['HUMAN OVERSIGHT', 'Evidence deserves a closer look.', 'Confirm meaning, review severity, and preserve an accountable decision trail.'],
  'Severity & escalations': ['OPERATIONS', 'Severity & escalations', 'Actionable high and critical cases, ordered for human review.'],
  'Emerging issues': ['WEEKLY SIGNALS', 'Emerging issues', 'Compare store activity with historical rates and review the supporting complaints.'],
  'Evidence Centre': ['OPERATIONS', 'Evidence Centre', 'Original images, call recordings, transcripts and model evidence quotes.'],
  'Incidents': ['INVESTIGATIONS', 'From signal to resolution.', 'Track accountable ownership and documented action, with original evidence attached.'],
  'Duplicate reports': ['EVIDENCE REVIEW', 'Duplicate reports', 'Compare matching or similar reports from different channels at the same store.'],
  'Language analytics': ['INTELLIGENCE', 'Language analytics', 'Declared languages, model-reported languages and writing scripts.'],
  'Trend analysis': ['INTELLIGENCE', 'Trend analysis', 'Weekly volume by channel and classified issue, with regional top-five issues.'],
  'Store analytics': ['STORE NETWORK', 'Understand the local picture.', 'Observed feedback across stores, regions, channels and reviewed outcomes.'],
  'Regional report': ['REGIONAL INTELLIGENCE', 'Give every region the evidence.', 'Generate receipt-time briefs from actual local records.'],
  'RT-05 Demo': ['RT-05 · OFFLINE MODEL 1', 'Voice-of-Store, live.', 'Every RT-05 requirement, run by Model 1 on this laptop. Click and show.'],
  'Evaluation Centre': ['RT-05 COMPETITION', 'Evaluation Centre', 'Official scorer output, runtime and weekly regional briefs.'],
  'Model Benchmarks': ['RT-05 COMPETITION', 'Model Benchmarks', 'Official evaluator results for every measured model run.'],
  'Official Submission Export': ['RT-05 COMPETITION', 'Official Submission Export', 'Package checks and downloads for teamID_R5.zip.'],
  'Organization': ['ADMINISTRATION', 'Saffron Retail Group', 'Our customer: stores, regions, departments, channels and escalation policy.'],
  'Users & permissions': ['ADMINISTRATION', 'Users & permissions', 'Local accounts, roles, scopes and portal bindings.'],
  'Audit logs': ['ADMINISTRATION', 'Audit logs', 'Recorded events for every visible feedback record.'],
  'Data import': ['DATA INTAKE', 'Bring your feedback together.', 'Validate and import structured complaints without losing original evidence.'],
  'Processing jobs': ['PROCESSING & DELIVERY', 'Every stage, visible.', 'Analysis, transcription and delivery, without confusing receipt with completion.'],
  'Settings': ['WORKSPACE CONFIGURATION', 'A workspace you can trust.', 'Execution mode, access boundaries and integration readiness.'],
};
const GROUPS = [
  ['OVERVIEW', [['Overview', '▥'], ['Channel dashboards', '◫'], ['Cloud results', '☁']]],
  ['FEEDBACK CHANNELS', [['Online reviews', '✎'], ['Internal feedback', '＋']]],
  ['OPERATIONS', [['Store directory', '⌂'], ['Department Portal', '⚑'], ['Review queue', '☑'], ['Severity & escalations', '⚠'],
    ['Emerging issues', '↯'], ['Evidence Centre', '⌕'], ['Incidents', '▱'], ['Duplicate reports', '⧉']]],
  ['INTELLIGENCE', [['Language analytics', '文'], ['Trend analysis', '↗'], ['Store analytics', '▦'], ['Regional report', '▤']]],
  ['COMPETITION', [['RT-05 Demo', '▶'], ['Evaluation Centre', '★'], ['Model Benchmarks', '≋'], ['Official Submission Export', '⇩']]],
  ['ADMINISTRATION', [['Organization', '⌂'], ['Users & permissions', '◉'], ['Audit logs', '☰'], ['Data import', '⇧'], ['Processing jobs', '◷'], ['Settings', '⚙']]],
];
const ADMIN_ONLY = new Set(['RT-05 Demo', 'Department Portal', 'Evaluation Centre', 'Model Benchmarks', 'Official Submission Export', 'Users & permissions', 'Audit logs']);

const App = createContext(null);
const useApp = () => useContext(App);

// ---------- shared building blocks ----------
function Table({headers, rows, empty = 'No records in your scope yet.'}) {
  return <table className="insight-table"><thead><tr>{headers.map(h => <th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.length ? rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell ?? '—'}</td>)}</tr>)
      : <tr><td colSpan={headers.length}>{empty}</td></tr>}</tbody></table>;
}
function Card({label, value, detail, risk}) {
  return <div className={'card' + (risk ? ' risk' : '')}><small>{label}</small><div className="value">{String(value ?? '—')}</div>
    {detail && <div className="metric-detail">{detail}</div>}</div>;
}
function Bars({counts}) {
  const entries = Object.entries(counts || {});
  const max = Math.max(1, ...entries.map(e => e[1]));
  return <Table headers={['Value', 'Count', '']} rows={entries.sort((a, b) => b[1] - a[1]).map(([k, v]) =>
    [k, String(v), <div className="bar"><span style={{width: (100 * v / max) + '%'}} /></div>])} empty="No records available" />;
}
function Act({children, onClick, className, disabled}) {
  const {tell} = useApp();
  const [busy, setBusy] = useState(false);
  return <button type="button" className={className} disabled={disabled || busy} onClick={async () => {
    setBusy(true);
    try { await onClick(); } catch (error) { tell(error.message); } finally { setBusy(false); }
  }}>{children}</button>;
}
function useLoad(path, deps = []) {
  const {api, tell} = useApp();
  const [state, setState] = useState({data: null, error: null});
  const generation = useRef(0);
  const reload = useCallback(async () => {
    const current = ++generation.current;
    try {
      const data = await (await api(path)).json();
      if (current === generation.current) setState({data, error: null});
    } catch (error) {
      if (current === generation.current) { setState({data: null, error}); tell(error.message); }
    }
  }, [api, path, tell]);
  useEffect(() => { reload(); }, [reload, ...deps]);
  return {...state, reload};
}
function Loading({state, children}) {
  if (state.error) return <p className="empty">{state.error.message}</p>;
  if (!state.data) return <p className="empty">Loading…</p>;
  return children(state.data);
}

// ---------- evidence viewer ----------
function EvidenceDialog({id, onClose}) {
  const {api, tell, identity, download, show, reloadWorkspace} = useApp();
  const [row, setRow] = useState(null);
  const [privacy, setPrivacy] = useState(null);
  const [incident, setIncident] = useState(null);
  const [audioUrl, setAudioUrl] = useState(null);
  const dialog = useRef(null);
  const audioFile = useRef(null);
  const readOnly = identity.role === 'viewer';

  const load = useCallback(async () => setRow(await (await api('complaints/' + id)).json()), [api, id]);
  useEffect(() => { setPrivacy(null); setIncident(null); setAudioUrl(null); load().catch(e => tell(e.message)); }, [load, tell]);
  useEffect(() => { if (row && !dialog.current.open) dialog.current.showModal(); }, [row]);
  useEffect(() => () => { if (audioUrl) URL.revokeObjectURL(audioUrl); }, [audioUrl]);

  if (!row) return <dialog ref={dialog} className="evidence-dialog" />;
  const p = row.payload, m = row.metadata, prediction = row.prediction;
  const meta = [p.source_feedback_id || row.id, 'Version ' + row.version, p.intake_source === 'organizer_csv' ? 'Organizer import' : '',
    when(row.created) + ' IST', p.store_id || (p.store_selection === 'online-only' ? 'Online only' : 'Unknown store'),
    p.rating ? p.rating + '/5' : ''].filter(Boolean).join(' · ');

  async function review(target) {
    const f = new FormData(target);
    await api('complaints/' + id + '/review', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({
      version: row.version, note: f.get('note'), severity: f.get('severity'), actionable: f.get('actionable') === 'true', department: f.get('department')})});
    await load(); await reloadWorkspace(); tell('Human review saved and audited.');
  }
  async function createIncident(target) {
    const f = new FormData(target);
    if (!f.get('title').trim() || !f.get('note').trim()) throw Error('Add an incident title and justification');
    await api('incidents', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({complaint_id: id, title: f.get('title'), department: f.get('department'), note: f.get('note')})});
    tell('Incident created with original evidence linked'); onClose(); show('Incidents');
  }
  const submit = handler => event => { event.preventDefault(); handler(event.currentTarget).catch(error => tell(error.message)); };

  return <dialog ref={dialog} className="evidence-dialog" onClose={onClose} onCancel={onClose}>
    <button type="button" onClick={() => { dialog.current.close(); }}>Close</button>
    <h2>Evidence and review</h2>
    <pre>{(p.analysis_source === 'transcript' ? 'Original evidence: call recording' : p.text) + '\n\n' + meta}</pre>
    {m && <details className="metadata-box"><summary>Record metadata</summary><dl>
      {[['Feedback ID', m.feedback_id], ['Channel', m.channel_id], ['Received (IST)', m.created_at_ist], ['Week starting', m.week_start_ist + ' · ' + m.day_of_week],
        ['Mode', m.execution_mode], ['Source', m.intake_source],
        ['Store', m.store.store_id ? [m.store.store_id, m.store.name, m.store.city, m.store.format, m.store.size_sqft && m.store.size_sqft + ' sq ft'].filter(Boolean).join(' · ') : 'Not identified (' + m.store.selection + ')'],
        ['Region', m.reporting_region || m.store.region || '—'], ['Rating', m.rating ?? 'Not applicable'], ['Declared language', m.declared_language || 'Not declared'], ['Estimated language', m.estimated_language ? m.estimated_language.variety + ' (estimate ' + Math.round(m.estimated_language.confidence * 100) + '%)' : '—'],
        ['Script', m.text.scripts.map(s => s.script + ' ' + Math.round(s.share * 100) + '%').join(', ') || '—'],
        ['Length', m.text.words + ' words · ' + m.text.characters + ' characters'],
        ['Evidence', m.evidence.map(e => e.kind + ' ' + e.sha256.slice(0, 12)).join(', ') || 'Text only'],
        ['Record version', m.record_version + ' · ' + m.processing_status]].map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd>{String(v)}</dd></React.Fragment>)}
    </dl><small>{m.note}</small></details>}
    {row.transcript && <section className="transcript-evidence"><h3>Audio transcript · original language</h3>
      <small>{row.transcript.language || 'Language not supplied'}</small><p>{row.transcript.text}</p>
      {row.transcript.segments?.length > 0 && <details><summary>Timestamped segments</summary><pre>{JSON.stringify(row.transcript.segments, null, 2)}</pre></details>}
    </section>}
    {row.staff_image && <Act onClick={() => download('complaints/' + id + '/image', 'staff-evidence.' + (row.staff_image.mime === 'image/png' ? 'png' : 'jpg'))}>Download staff image evidence</Act>}
    {prediction && <section><h3>{({nvidia: 'NVIDIA Kimi prediction', openrouter: 'OpenRouter prediction'})[prediction.provider] || 'Local prediction'}{prediction.routing && <small> · {({local_confident: 'local model confident', cloud_low_confidence: 'sent to cloud: local model unsure', cloud_serious: 'sent to cloud: serious case', local_cloud_unavailable: 'cloud unavailable, local result kept', cloud_only: 'cloud model'})[prediction.routing] || prediction.routing}</small>}</h3>
      <p>{[prediction.issue_type_id, prediction.issue_name, prediction.severity, prediction.policy_floor && 'Policy floor ' + prediction.policy_floor,
        prediction.owner_department, prediction.detected_language, prediction.actionable ? 'Actionable' : 'Not actionable', prediction.model_version].filter(Boolean).join(' / ')}</p>
      {prediction.evidence_source === 'generated_transcript' && <p>Evidence offsets refer to the generated call transcript.</p>}
      <ul>{prediction.evidence.map((s, i) => <li key={i}>{s.quote}</li>)}</ul>
      {prediction.normalized_english && <p><small>English: </small>{prediction.normalized_english}</p>}
      {prediction.recommended_action && <p><small>Recommended action: </small>{prediction.recommended_action}</p>}
      {prediction.additional_issues?.length > 0 && <><h4>Other problems in this feedback</h4>
        <Table headers={['Issue', 'Severity', 'Department', 'Routed', 'Evidence']} rows={prediction.additional_issues.map(e =>
          [[e.issue_type_id, e.issue_name].filter(Boolean).join(' '), e.severity, e.owner_department || '-', e.actionable ? 'Yes' : 'No', e.evidence.quote])} /></>}
    </section>}
    <div className="tools">
      <Act onClick={async () => setPrivacy(await (await api('complaints/' + id + '/privacy')).json())}>Preview PII redaction</Act>
      <button type="button" disabled={readOnly} onClick={() => setIncident(incident ? null : {})}>Create incident from this evidence</button>
    </div>
    {privacy && <section><h3>Redacted preview</h3><pre>{privacy.text + '\n\n' + privacy.limitation}</pre></section>}
    {incident && <form onSubmit={submit(createIncident)}>
      <input name="title" placeholder="Incident title" aria-label="Incident title" />
      <select name="department" aria-label="Incident department">{DEPARTMENTS.map(d => <option key={d} disabled={d === 'HR' && !identity.hr_access}>{d}</option>)}</select>
      <textarea name="note" placeholder="Why this evidence warrants an incident" aria-label="Incident justification" />
      <button className="primary">Create accountable incident</button>
    </form>}
    <form onSubmit={submit(review)} key={row.version}>
      <label>Severity<select name="severity" defaultValue={row.review?.severity || 'low'} disabled={readOnly}>{SEVERITIES.map(s => <option key={s}>{s}</option>)}</select></label>
      <label>Department<select name="department" defaultValue={row.review?.department || 'Store Ops'} disabled={readOnly}>
        {DEPARTMENTS.map(d => <option key={d} disabled={d === 'HR' && !identity.hr_access}>{d}</option>)}</select></label>
      <label>Actionable<select name="actionable" defaultValue={String(row.review?.actionable ?? true)} disabled={readOnly}><option value="true">Yes</option><option value="false">No</option></select></label>
      <label>Review justification<textarea name="note" required defaultValue={row.review?.note || ''} disabled={readOnly} /></label>
      <button className="primary" disabled={readOnly}>Save audited review</button>
    </form>
    <h3>Preserve audio</h3>
    <input ref={audioFile} type="file" accept="audio/wav" disabled={readOnly} aria-label="WAV recording" />
    <div className="tools">
      <Act disabled={readOnly} onClick={async () => {
        if (!audioFile.current.files[0]) throw Error('Select a WAV recording');
        const body = new FormData(); body.append('file', audioFile.current.files[0]);
        await api('complaints/' + id + '/audio', {method: 'POST', body}); await load(); tell('Original audio preserved; transcription pending.');
      }}>Attach WAV</Act>
      {row.media && <Act onClick={async () => setAudioUrl(URL.createObjectURL(await (await api('complaints/' + id + '/media')).blob()))}>Play preserved audio</Act>}
    </div>
    {audioUrl && <audio controls autoPlay src={audioUrl} />}
    <h3>Audit history</h3>
    <pre>{JSON.stringify(row.history, null, 2)}</pre>
  </dialog>;
}

// ---------- overview ----------
function SignalChart({activity}) {
  if (!activity.length) return <div className="signal-chart"><div className="chart-empty"><span>⌁</span><div>Your first signal starts here.</div><small>Activity appears after feedback is received.</small></div></div>;
  const points = activity.slice(-30), max = Math.max(...points.map(p => p.count), 1);
  const coords = points.map((p, i) => [points.length === 1 ? 330 : 30 + i * 595 / (points.length - 1), 150 - p.count / max * 140]);
  return <div className="signal-chart"><svg viewBox="0 0 640 190" role="img" aria-label="Received feedback counts by UTC receipt date">
    {[0, 1, 2, 3, 4].map(i => <g key={i}><line x1="30" y1={10 + i * 35} x2="625" y2={10 + i * 35} stroke="var(--line)" strokeDasharray="3 4" />
      <text x="0" y={14 + i * 35} fill="var(--muted)" fontSize="9">{Math.round(max * (1 - i / 4))}</text></g>)}
    <polyline points={coords.map(c => c.join(',')).join(' ')} fill="none" stroke="var(--blue)" strokeWidth="2" />
    {coords.map((c, i) => <circle key={i} cx={c[0]} cy={c[1]} r="3" fill="var(--blue)"><title>{points[i].date + ': ' + points[i].count + ' reports'}</title></circle>)}
    {[...new Set([0, points.length - 1])].map(i => <text key={i} x={coords[i][0]} y="178" fill="var(--muted)" fontSize="9" textAnchor={i === 0 ? 'start' : 'end'}>{points[i].date.slice(5)}</text>)}
  </svg></div>;
}
function CloudActivity() {
  const {api} = useApp();
  const [state, setState] = useState(null);
  useEffect(() => {
    let live = true;
    const tick = () => api('cloud/activity').then(r => r.json()).then(s => live && setState(s)).catch(() => live && setState(null));
    tick(); const timer = setInterval(tick, 5000);
    return () => { live = false; clearInterval(timer); };
  }, [api]);
  if (!state) return null;
  const status = {offline: 'Cloud Realtime is off', connecting: 'Connecting to Supabase', connected: 'Connected to Supabase', reconnecting: 'Reconnecting to Supabase'};
  return <section aria-label="Cloud activity"><h2>Cloud activity</h2><p>{status[state.status] || 'Cloud status unavailable'}</p>
    {state.activity.length > 0 && <Table headers={['Activity', 'Received']} rows={state.activity.map(a => [a.resource.replaceAll('_', ' '), when(a.created_at)])} />}
    {!state.activity.length && state.status === 'connected' && <p>No recent cloud activity in your scope.</p>}</section>;
}
function Overview() {
  const {api, open, show, tell, download, workspaceVersion, reloadWorkspace} = useApp();
  const [region, setRegion] = useState('');
  const [store, setStore] = useState('');
  const overview = useLoad('overview?' + new URLSearchParams({region, store}), [workspaceVersion]);
  const feed = useLoad('complaints', [workspaceVersion]);
  const r = overview.data;
  async function report(ext) { await download('reports/complaints.' + ext, 'trugvox-complaints.' + ext); tell('Downloaded ' + ext.toUpperCase() + ' report' + (ext === 'csv' ? '.' : ' with pattern redaction enabled. Review it before sharing.')); }
  return <>
    <section className="overview-filters">
      <label>Region<select aria-label="Overview region" value={region} onChange={e => { setRegion(e.target.value); setStore(''); }}>
        <option value="">All permitted regions</option>{(r?.filters.regions || []).map(v => <option key={v}>{v}</option>)}</select></label>
      <label>Store<select aria-label="Overview store" value={store} onChange={e => setStore(e.target.value)}>
        <option value="">All permitted stores</option>{(r?.filters.stores || []).map(v => <option key={v}>{v}</option>)}</select></label>
      <span>Receipt-time data · UTC</span>
    </section>
    {r && <>
      <div className="grid">
        <Card label="Feedback signals" value={r.total} detail="Received reports in selected scope" />
        <Card label="Open investigations" value={r.open_incidents} detail="Awaiting accountable response" />
        <Card label="High / critical reviews" value={r.reviewed_high_critical} detail="Human-reviewed severity only" risk />
        <Card label="Stores with feedback" value={r.stores} detail="Observed in selected scope" />
      </div>
      <nav className="toolbar">
        <Act onClick={reloadWorkspace}>Refresh feed</Act><Act onClick={() => report('csv')}>Export CSV</Act>
        <Act onClick={() => report('xlsx')}>Export XLSX</Act><Act onClick={() => report('pdf')}>Export PDF</Act>
        <Act onClick={async () => { const s = await (await api('sync')).json(); tell(s.reason + ' · ' + s.outbox.length + ' recent events queued'); }}>Synchronization</Act>
      </nav>
      <div className="overview-row">
        <section className="chart-panel"><div className="panel-head"><div><h2>Signal activity</h2><p>Feedback received over time · original local records</p></div><span className="tiny-badge">● Observed</span></div>
          <SignalChart activity={r.activity} />
          <div className="chart-footer"><span>● Received feedback</span><span>{new Date().toISOString().slice(0, 10)} · UTC</span></div></section>
        <section className="review-callout"><span className="callout-icon">♧</span><h2>{'Evidence first.\nHuman oversight.'}</h2>
          <p>Review original complaints, confirm operational meaning, and assign an accountable owner.</p>
          <button type="button" className="text-action" onClick={() => show('Review queue')}>Open review queue ↗</button>
          <div className="callout-foot">Model results are suggestions; severity decisions stay with human reviewers.</div></section>
      </div>
      <section className="overview-investigations"><div className="panel-head"><div><h2>Open investigations</h2><p>Reported issues linked to original evidence</p></div>
        <button type="button" className="text-action" onClick={() => show('Incidents')}>View all →</button></div>
        {r.incidents.length ? <Table headers={['Investigation', 'Owner', 'Status', '']} rows={r.incidents.map(i => [i.title, i.department, i.state,
          <button type="button" onClick={() => show('Incidents', {incident: i.id})}>Investigate ↗</button>])} />
          : <div className="empty-investigations">No open investigations. Create one from a complaint’s evidence viewer.</div>}</section>
      <div className="overview-row equal">
        <section><div className="panel-head"><div><h2>Channel coverage</h2><p>Four feedback channels, one evidence trail</p></div></div>
          <div className="channel-grid">{Object.entries(CHANNEL_LABEL).map(([k, label]) => <div key={k}>
            <div className="channel-label"><span>{label}</span><span>{r.channels[k] || 0}</span></div>
            <div className="channel-track"><span style={{width: (r.total ? (r.channels[k] || 0) / r.total * 100 : 0) + '%'}} /></div></div>)}</div></section>
        <section><div className="panel-head"><div><h2>Inference transparency</h2><p>Results and uncertainty stay visible</p></div></div>
          {[['Validated model predictions', r.classified], ['Human-reviewed records', r.reviewed], ['Awaiting human review', r.total - r.reviewed], ['Local evidence storage', 'Available']]
            .map(([k, v]) => <div className="fact-row" key={k}><span>{k}</span><span>{v}</span></div>)}</section>
      </div>
      <CloudActivity />
    </>}
    <section><h2>Live complaint feed</h2><small>Latest 500 records across your authorized stores · independent of overview filters</small>
      <Loading state={feed}>{rows => rows.length ? rows.map(row => <article key={row.id}>
        <small>{[row.payload.store_id || 'Unresolved store', CHANNEL_LABEL[row.payload.channel] || row.payload.channel, statusLabel(row)].join(' · ')}</small>
        <p>{row.payload.text || 'Call recording'}</p><button type="button" onClick={() => open(row.id)}>View evidence / Review</button></article>)
        : <p>No complaints yet. Capture the first record to begin.</p>}</Loading></section>
  </>;
}

// ---------- intake ----------
const INTAKE = {
  online: {label: 'Original customer review', hint: 'Paste the review exactly as received, in its original language.', tips: ['Keep the original wording and spelling.', 'Select the store the review refers to.', 'Separate quoted feedback from interpretation.']},
  in_app: {label: 'Original in-app comment', hint: 'Enter the original comment, including the described step or experience.', tips: ['Preserve the original in-app comment.', 'Retain the described app interaction.', 'Avoid unnecessary customer identifiers.']},
  staff: {label: 'Original staff shift note', hint: 'Record the staff observation: what happened, where and when.', tips: ['Distinguish observations from assumptions.', 'Preserve timing and location details.', 'Mark confidential HR evidence before submitting.']},
  call_centre: {label: 'Original call transcript', hint: 'Paste the call transcript in the original language.', tips: ['Keep the original language of the call.', 'Attach an authorized WAV recording if available (online mode).', 'Review the resulting transcript against the original audio.']},
};
function Intake({initialChannel}) {
  const {api, tell, identity, health, reloadWorkspace} = useApp();
  const [channel, setChannel] = useState(initialChannel);
  const [busy, setBusy] = useState(false);
  const [storeId, setStoreId] = useState('');
  const stores = useLoad('store-directory');
  const last = useRef({});
  const form = useRef(null);
  useEffect(() => setChannel(initialChannel), [initialChannel]);
  const config = INTAKE[channel];
  const readOnly = identity.role === 'viewer';
  const audio = channel === 'call_centre' && health?.mode === 'online';
  const directory = stores.data || [];
  const region = directory.find(s => s.id === storeId)?.region;

  async function submit(event) {
    event.preventDefault();
    if (busy || readOnly) return;
    setBusy(true);
    try {
      const f = new FormData(form.current);
      const file = f.get('file');
      const hasFile = file && file.size;
      const fields = {store_id: f.get('store_id'), region: region || f.get('region'), language: f.get('language') || null,
        sensitive_hr: f.get('sensitive_hr') === 'true', text: f.get('text')};
      if (!fields.store_id || !fields.region) throw Error('Choose a store and region');
      const fingerprint = JSON.stringify([channel, fields, hasFile && [file.name, file.size, file.lastModified]]);
      if (last.current.fingerprint !== fingerprint) last.current = {fingerprint, key: crypto.randomUUID()};
      const headers = {'Idempotency-Key': last.current.key};
      if (channel === 'call_centre') {
        const body = new FormData();
        for (const [k, v] of Object.entries(fields)) if (v !== null) body.set(k, String(v));
        if (audio && hasFile) body.set('file', file);
        await api('call-centre', {method: 'POST', headers, body});
        tell(hasFile ? 'Call saved. Transcription queued.' : 'Original call transcript saved.');
      } else {
        const saved = await (await api('complaints', {method: 'POST', headers: {...headers, 'Content-Type': 'application/json'},
          body: JSON.stringify({...fields, channel})})).json();
        if (channel === 'staff' && hasFile) {
          const body = new FormData(); body.append('file', file);
          try { await api('complaints/' + saved.id + '/image', {method: 'POST', body}); }
          catch (error) { throw Error('Feedback saved. image upload failed: ' + error.message + '. Retry the unchanged form.'); }
        }
        tell('Complaint stored. Analysis runs when a verified model is configured.');
      }
      last.current = {};
      form.current.reset(); setStoreId('');
      await reloadWorkspace();
    } catch (error) { tell(error.message); } finally { setBusy(false); }
  }

  return <div className="channel-layout">
    <section id="intake-view">
      <nav className="internal-intake-tabs" aria-label="Feedback channel">
        {Object.keys(INTAKE).map(c => <a key={c} href="#" aria-current={c === channel ? 'page' : undefined}
          onClick={e => { e.preventDefault(); setChannel(c); last.current = {}; }}>{CHANNEL_LABEL[c]}</a>)}
      </nav>
      <h2>{CHANNEL_LABEL[channel]}</h2>
      <p>Preserve the original wording. Every report is stored locally before review or analysis.</p>
      <form ref={form} onSubmit={submit} key={channel}>
        {directory.length ? <label>Store<select name="store_id" required value={storeId} onChange={e => setStoreId(e.target.value)}>
          <option value="">Choose a store</option>{directory.map(s => <option key={s.id} value={s.id}>{s.id} · {s.name} · {s.region}</option>)}</select></label>
          : <><label>Store ID<input name="store_id" required maxLength={100} /></label><label>Region<input name="region" required maxLength={100} /></label></>}
        {region && <p><small>Region: {region}</small></p>}
        <label>Language, if known<input name="language" maxLength={100} /></label>
        <label>Confidential HR evidence<select name="sensitive_hr" defaultValue="false">
          <option value="false">Standard operational feedback</option><option value="true" disabled={!identity.hr_access}>Restricted HR feedback</option></select></label>
        <label>{config.label}<textarea name="text" required={!audio} maxLength={20000} placeholder={config.hint} /></label>
        {channel === 'staff' && <label className="audio-intake">Staff image evidence (optional JPEG or PNG)<input type="file" name="file" accept="image/jpeg,image/png" /></label>}
        {audio && <label className="audio-intake">Original call recording (optional WAV)<input type="file" name="file" accept="audio/wav,.wav" />
          <small>Original audio is retained and sent to Groq for transcription in online mode.</small></label>}
        <button className="primary" disabled={busy || readOnly}>Preserve complaint</button>
      </form>
    </section>
    <aside className="channel-aside"><section><h2>Submission guidance</h2><ul>{config.tips.map(t => <li key={t}>{t}</li>)}</ul></section>
      <section><h2>Public portals</h2><nav className="customer-portal-links" aria-label="Customer submission portals">
        {[['Online review portal', '/feedback/online'], ['In-app feedback portal', '/feedback/in-app'], ['Staff Notes portal', '/feedback/staff'], ['Call Centre portal', '/feedback/call-centre']]
          .map(([l, h]) => <a key={h} href={h} target="_blank" rel="noreferrer">{l}</a>)}</nav></section></aside>
  </div>;
}

// ---------- operations ----------
function StoreDirectory() {
  const state = useLoad('store-directory');
  return <Loading state={state}>{stores => stores.length ? <Table headers={['ID', 'Store', 'City', 'State', 'Region', 'Format', 'Area (sq ft)', 'Weekly footfall', 'Opening date']}
    rows={stores.map(s => [s.id, s.name, s.city, s.state, s.region, s.format, s.size_sqft, s.avg_weekly_footfall, s.opened_date])} />
    : <p className="empty">No official store directory is configured.</p>}</Loading>;
}
function DepartmentPortalView() {
  const {api} = useApp();
  const state = useLoad('department/queue');
  return <Loading state={state}>{initial => <DepartmentQueue request={api} initial={initial} />}</Loading>;
}
function ReviewQueue() {
  const {api, open, tell} = useApp();
  const [q, setQ] = useState(''); const [mode, setMode] = useState('pending'); const [channel, setChannel] = useState('');
  const [offset, setOffset] = useState(0); const [result, setResult] = useState(null);
  const run = useCallback(async (at = offset) => setResult(await (await api('search?' + new URLSearchParams({q, review: mode, channel, offset: at, limit: 50}))).json()), [api, q, mode, channel, offset]);
  useEffect(() => { run().catch(e => tell(e.message)); }, [mode, channel, offset]); // eslint-disable-line
  return <>
    <div className="tools">
      <input placeholder="Search original text" aria-label="Search original text" value={q} onChange={e => setQ(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { setOffset(0); run(0).catch(x => tell(x.message)); } }} />
      <select aria-label="Review filter" value={mode} onChange={e => { setMode(e.target.value); setOffset(0); }}>
        <option value="pending">Awaiting review</option><option value="critical">Critical, human reviewed</option><option value="">All complaints</option></select>
      <select aria-label="Feedback channel" value={channel} onChange={e => { setChannel(e.target.value); setOffset(0); }}>
        <option value="">All channels</option>{Object.entries(CHANNEL_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      <Act onClick={() => { setOffset(0); return run(0); }}>Search</Act>
    </div>
    {result && <>
      <p>{result.total} matching records · showing {result.items.length} from {offset + 1}</p>
      {result.items.map(row => <article key={row.id}><small>{(row.payload.store_id || 'Unresolved store') + ' · ' + statusLabel(row)}</small><p>{row.payload.text}</p>
        <button type="button" onClick={() => open(row.id)}>Review original evidence</button></article>)}
      <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous</button>
      <button type="button" disabled={offset + 50 >= result.total} onClick={() => setOffset(offset + 50)}>Next</button>
    </>}
  </>;
}
function SeverityView() {
  const {open} = useApp();
  const state = useLoad('insights');
  return <Loading state={state}>{d => <>
    <div className="insight-grid">{d.escalation.map(r => <Card key={r.severity} label={r.severity.toUpperCase() + ' · ' + r.policy} value={r.actionable} detail="Actionable records" />)}</div>
    <h3>High and critical queue</h3>
    <Table headers={['Severity', 'Policy', 'Source', 'Issue', 'Department', 'Store', 'Region', 'Received', '']} rows={d.escalation_queue.map(r => [
      <strong className={'sev-' + r.severity}>{r.severity}</strong>, r.policy, r.source, r.issue_type_id, r.department, r.store_id || 'Unresolved', r.region, when(r.created_at),
      <button type="button" onClick={() => open(r.id)}>Open</button>])} />
    <div className="insight-grid"><section><h3>Model suggestions</h3><Bars counts={d.severity.model} /></section><section><h3>Human reviews</h3><Bars counts={d.severity.review} /></section></div>
    <small>{d.policy_note} Severity = max(policy floor, impact). Human review takes precedence over model suggestions.</small>
  </>}</Loading>;
}
function EmergingIssues() {
  const {api, open, identity, tell} = useApp();
  const [week, setWeek] = useState('');
  const [report, setReport] = useState(null);
  const [status, setStatus] = useState('Checking weekly signals…');
  const run = useCallback(async (w) => {
    setStatus('Checking weekly signals…');
    try {
      const r = await (await api('emerging-issues' + (w ? '?' + new URLSearchParams({week: w}) : ''))).json();
      setReport(r); setWeek(r.week);
      setStatus(r.eligible_stores + ' stores with baseline coverage · ' + r.flags.length + ' shown of ' + r.candidate_count + ' signals');
    } catch (error) { setReport(null); setStatus(error.message); }
  }, [api]);
  useEffect(() => { run(''); }, [run]);
  const patterns = {multi_region: 'Multiple visible regions', regional: 'Shared regional rise', store: 'Store-level signal', limited_peers: 'Limited peer coverage'};
  const foot = useRef({});
  return <>
    <p>Provisional weekly screening. Each signal links at least two original complaints for review.</p>
    <div className="tools"><input type="date" aria-label="Week starting Monday UTC" value={week} onChange={e => setWeek(e.target.value)} /><Act onClick={() => run(week)}>Check week</Act></div>
    <p role="status">{status}</p>
    {report && !report.flags.length && <p>{report.eligible_stores ? 'No issue met the local screening threshold this week.' : 'No stores have enough visible weekly history for comparison.'}</p>}
    {report?.flags.map((f, i) => <article key={i}>
      <h3>{f.issue_type_id} · {f.store_id} / {f.region}</h3>
      <p>{f.observed} observed · {f.expected.toFixed(2)} expected from {f.baseline_weeks} weeks · {f.basis === 'footfall' ? 'Footfall' : 'Feedback-volume proxy'}</p>
      <p>{patterns[f.pattern]} · {f.rising_peers} of {f.peer_stores} comparable regional peers also rose</p>
      {f.evidence.map(e => <React.Fragment key={e.complaint_id}><blockquote>{e.quote}</blockquote>
        <button type="button" onClick={() => open(e.complaint_id)}>Open supporting complaint</button></React.Fragment>)}
    </article>)}
    {identity.role === 'admin' && <details><summary>Record measured store footfall</summary>
      {[['region', 'Region', 'text'], ['store_id', 'Store ID', 'text'], ['visits', 'Measured visits', 'number'], ['available_at', 'Source availability time in UTC', 'datetime-local']]
        .map(([k, l, t]) => <label key={k}>{l}<input type={t} onChange={e => { foot.current[k] = e.target.value; }} /></label>)}
      <Act onClick={async () => {
        const v = foot.current;
        if (!week || ['region', 'store_id', 'visits', 'available_at'].some(k => !String(v[k] || '').trim())) throw Error('Complete all footfall fields.');
        await api('emerging-issues/footfall', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({
          week, region: v.region.trim(), store_id: v.store_id.trim(), visits: Number(v.visits), available_at: v.available_at + 'Z'})});
        tell('Footfall saved.'); await run(week);
      }}>Save footfall for selected week</Act></details>}
  </>;
}
function EvidenceCentre() {
  const {open} = useApp();
  const [kind, setKind] = useState('');
  const state = useLoad('evidence-centre' + (kind ? '?kind=' + kind : ''));
  return <>
    <select aria-label="Evidence type" value={kind} onChange={e => setKind(e.target.value)}>
      {[['', 'All evidence'], ['image', 'Staff images'], ['audio', 'Call recordings'], ['transcript', 'Transcripts'], ['quote', 'Model evidence quotes']].map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>
    <Loading state={state}>{d => <Table headers={['Received', 'Channel', 'Store', 'Image', 'Audio', 'Transcript', 'Evidence quote', 'Issue', '']} rows={d.items.map(i => [
      when(i.created), CHANNEL_LABEL[i.channel] || i.channel, i.store_id || 'Unresolved', i.image ? i.image.mime + ' ' + i.image.sha256.slice(0, 10) : '—',
      i.audio_sha256 ? 'WAV ' + i.audio_sha256.slice(0, 10) : '—', i.transcript ? i.transcript.slice(0, 80) : '—', i.quote ? '“' + i.quote.slice(0, 80) + '”' : '—',
      i.issue_type_id ? i.issue_type_id + ' · ' + i.severity : '—', <button type="button" onClick={() => open(i.id)}>Open</button>])} />}</Loading>
    <small>Originals are immutable; checksums identify the stored bytes. Feedback is unverified.</small>
  </>;
}
const INCIDENT_STATES = ['DETECTED', 'ASSIGNED', 'ACKNOWLEDGED', 'INVESTIGATING', 'ACTION_TAKEN', 'VERIFIED', 'RESOLVED', 'DISMISSED'];
function Incidents({focus}) {
  const {api, tell} = useApp();
  const [selected, setSelected] = useState(focus || null);
  const list = useLoad('incidents', [selected]);
  const [detail, setDetail] = useState(null);
  const loadDetail = useCallback(async () => setDetail(selected ? await (await api('incidents/' + selected)).json() : null), [api, selected]);
  useEffect(() => { loadDetail().catch(e => tell(e.message)); }, [loadDetail, tell]);
  if (selected && detail) return <IncidentDetail key={detail.version} r={detail} back={() => setSelected(null)} reload={loadDetail} />;
  return <>
    <p className="empty">Incidents are created by a human from original evidence.</p>
    <Loading state={list}>{rows => rows.length ? <Table headers={['Incident', 'Department', 'State', '']} rows={rows.map(r => [r.title, r.department, r.state,
      <button type="button" onClick={() => setSelected(r.id)}>Manage</button>])} /> : <p className="empty">No incidents yet. Open a complaint and choose Create incident.</p>}</Loading>
  </>;
}
function IncidentDetail({r, back, reload}) {
  const {api, open, tell, identity} = useApp();
  const nextState = INCIDENT_STATES[Math.min(INCIDENT_STATES.indexOf(r.state) + 1, INCIDENT_STATES.length - 2)] || r.state;
  const [state, setState] = useState(['RESOLVED', 'DISMISSED'].includes(r.state) ? 'INVESTIGATING' : nextState); const [dept, setDept] = useState(r.department); const [note, setNote] = useState('');
  return <>
    <h2>{r.title}</h2>
    <div className="tools"><button type="button" onClick={back}>← All incidents</button><button type="button" onClick={() => open(r.complaint_id)}>View supporting complaint</button></div>
    <p>Current state: {r.state} · version {r.version}</p>
    <label>Next state<select value={state} onChange={e => setState(e.target.value)}>{INCIDENT_STATES.map(s => <option key={s}>{s}</option>)}</select></label>
    <label>Accountable department<select value={dept} onChange={e => setDept(e.target.value)}>{DEPARTMENTS.map(d => <option key={d} disabled={d === 'HR' && !identity.hr_access}>{d}</option>)}</select></label>
    <textarea placeholder="Required justification for status or ownership change" aria-label="Change justification" value={note} onChange={e => setNote(e.target.value)} />
    <Act disabled={identity.role === 'viewer'} onClick={async () => {
      if (!note.trim()) throw Error('Add a justification');
      await api('incidents/' + r.id, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({version: r.version, state, department: dept, note})});
      tell('Incident change audited'); setNote(''); await reload();
    }}>Save incident change</Act>
    <h3>History</h3><Table headers={['State', 'Department', 'Justification']} rows={r.history.map(e => [e.state, e.department, e.note])} />
  </>;
}

function Duplicates() {
  const {api, tell} = useApp();
  const [until, setUntil] = useState(''); const [days, setDays] = useState('30');
  const [data, setData] = useState(null);
  const refresh = useCallback(async () => {
    const params = new URLSearchParams({days}); if (until) params.set('until', until);
    setData(await (await api('duplicates?' + params)).json());
  }, [api, days, until]);
  useEffect(() => { refresh().catch(e => tell(e.message)); }, [days]); // eslint-disable-line
  return <>
    <div className="tools"><input type="date" aria-label="Last date to compare" value={until} onChange={e => setUntil(e.target.value)} />
      <select aria-label="Comparison period" value={days} onChange={e => setDays(e.target.value)}>{['30', '60', '90'].map(d => <option key={d} value={d}>{d} days</option>)}</select>
      <Act onClick={refresh}>Compare reports</Act></div>
    {data && !data.pairs.length && <p>No cross-channel matches in this period.</p>}
    {data?.truncated && <p>Results are limited. Choose a shorter comparison period.</p>}
    {data?.pairs.map(pair => <DuplicatePair key={pair.first.id + pair.second.id + pair.version} pair={pair} refresh={refresh} />)}
  </>;
}

function DuplicatePair({pair, refresh}) {
  const {api, open, tell, identity} = useApp();
  const [note, setNote] = useState('');
  const decide = async state => {
    if (!note.trim()) throw Error('Enter a decision note.');
    await api('duplicates/decision', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({first: pair.first.id, second: pair.second.id, state, version: pair.version, note})});
    tell('Duplicate review saved.'); await refresh();
  };
  return <article><h3>{pair.store_id} · {pair.region}</h3>
    <p>{({PENDING: 'Needs review', LINKED: 'Linked by reviewer', DISMISSED: 'Dismissed by reviewer'})[pair.state]}
      {pair.match && ' · ' + (pair.match === 'exact' ? 'Identical text' : 'Similar text ' + Math.round(pair.similarity * 100) + '%')}</p>
    {[pair.first, pair.second].map(m => <button type="button" key={m.id} onClick={() => open(m.id)}>{CHANNEL_LABEL[m.channel] + ' · ' + new Date(m.created * 1000).toLocaleDateString('en-IN', IST)}</button>)}
    {pair.note && <p>{pair.note}</p>}
    {identity.role !== 'viewer' && <><textarea aria-label="Duplicate review note" placeholder="Explain the decision" maxLength={2000} value={note} onChange={e => setNote(e.target.value)} />
      <Act onClick={() => decide('LINKED')}>Link reports</Act><Act onClick={() => decide('DISMISSED')}>Dismiss match</Act></>}
  </article>;
}

// ---------- intelligence ----------
function ChannelDashboards() {
  const {open} = useApp();
  const insights = useLoad('insights');
  const records = useLoad('complaints');
  const [filter, setFilter] = useState('');
  return <Loading state={insights}>{d => <>
    <div className="insight-grid">{Object.entries(OFFICIAL_LABEL).map(([id, label]) => {
      const s = d.channels[id] || {count: 0, avg_rating: null, rated: 0};
      return <Card key={id} label={label} value={s.count} detail={s.avg_rating == null ? 'No ratings recorded' : 'Average rating ' + s.avg_rating + ' from ' + s.rated} />;
    })}</div>
    <select aria-label="Channel" value={filter} onChange={e => setFilter(e.target.value)}><option value="">All channels</option>
      {Object.entries(OFFICIAL_LABEL).map(([id, l]) => <option key={id} value={id}>{l}</option>)}</select>
    <Loading state={records}>{rows => <Table headers={['Received', 'Channel', 'Store', 'Rating', 'Status', 'Feedback', '']} rows={rows
      .filter(r => !filter || OFFICIAL[r.payload.channel] === filter).slice(0, 100).map(r => [when(r.created), CHANNEL_LABEL[r.payload.channel] || r.payload.channel,
        r.payload.store_id || r.payload.store_selection || 'Unresolved', r.payload.rating ?? '—', statusLabel(r), (r.payload.text || 'Call recording').slice(0, 90),
        <button type="button" onClick={() => open(r.id)}>Open evidence</button>])} />}</Loading>
    <small>Feedback is unverified customer and staff input. Most recent 100 shown.</small>
  </>}</Loading>;
}
function CloudResults() {
  const state = useLoad('cloud/results');
  return <Loading state={state}>{d => <>
    <p>{d.status} · {d.detail}</p>
    <Table headers={['Received', 'Channel', 'Store', 'Region', 'Issue', 'Severity', 'Actionable', 'Model', 'Evidence']} rows={d.rows.map(r => [when(r.created_at),
      CHANNEL_LABEL[r.channel] || r.channel, r.store_id || 'Unresolved', r.region, r.issue_type_id, r.severity, r.actionable ? 'Yes' : 'No', r.model_version, (r.evidence?.[0]?.quote || '').slice(0, 80)])} />
    <small>Offline mode never contacts Supabase. Rows are limited by Supabase RLS and then by your local scope.</small>
  </>}</Loading>;
}
function LanguageView() {
  const state = useLoad('insights');
  return <Loading state={state}>{d => <>
    <div className="insight-grid">{[['Estimated language variety (offline)', d.languages.estimated], ['Reported by model', d.languages.detected], ['Declared by submitter', d.languages.declared]]
      .map(([t, c]) => <section key={t}><h3>{t}</h3><Bars counts={c} /></section>)}</div>
    <small>The offline estimate uses common words of English, Hinglish, transliterated Tamil and Marathi; it is a heuristic, not a trained classifier. Online, Kimi also reports a language per record.</small>
  </>}</Loading>;
}
function TrendView() {
  const state = useLoad('insights');
  const arrow = {up: '↑', down: '↓', flat: '→'};
  const keys = Object.keys(OFFICIAL_LABEL);
  return <Loading state={state}>{d => <>
    <h3>Weekly volume (IST weeks starting Monday)</h3>
    <Table headers={['Week', ...keys.map(k => OFFICIAL_LABEL[k]), 'Top classified issues']} rows={d.trend.map(w => [w.week_start, ...keys.map(k => String(w.channels[k] || 0)),
      Object.entries(w.issues).slice(0, 3).map(([k, v]) => k + ' ×' + v).join(', ') || 'Not classified'])} />
    <h3>Weekly top-five issues by region</h3>
    {!Object.keys(d.regional_top_five).length && <p>No classified feedback yet. Top-five issues appear after verified analysis; counts are never estimated.</p>}
    {Object.entries(d.regional_top_five).map(([region, b]) => <React.Fragment key={region}><h4>{region} · week of {b.week_start}</h4>
      <Table headers={['Issue', 'Cases', 'Previous week', 'Trend']} rows={b.issues.map(i => [i.issue_type_id, String(i.cases), String(i.previous), arrow[i.trend]])} /></React.Fragment>)}
  </>}</Loading>;
}
function StoreAnalytics() {
  const state = useLoad('operations/analytics');
  return <Loading state={state}>{r => <>
    <p className="empty">{r.basis}</p>
    {[['stores', 'Complaints by store'], ['regions', 'Complaints by region'], ['channels', 'Channels'], ['languages', 'Declared language'], ['severity', 'Reviewed severity'],
      ['departments', 'Reviewed department'], ['weeks', 'Weekly intake'], ['incident_states', 'Incident lifecycle']].map(([k, t]) => <React.Fragment key={k}><h3>{t}</h3><Bars counts={r[k]} /></React.Fragment>)}
  </>}</Loading>;
}
function RegionalReport() {
  const {api, tell, identity} = useApp();
  const analytics = useLoad('operations/analytics');
  const [region, setRegion] = useState(''); const [from, setFrom] = useState(''); const [to, setTo] = useState('');
  const [report, setReport] = useState(null);
  const regions = Object.keys(analytics.data?.regions || {});
  useEffect(() => { if (!region && regions.length) setRegion(regions[0]); }, [regions.join()]); // eslint-disable-line
  const generate = useCallback(async () => setReport(await (await api('reports/regional?' + new URLSearchParams({region, from_date: from, to_date: to}))).json()), [api, region, from, to]);
  useEffect(() => { if (region) generate().catch(e => tell(e.message)); }, [region]); // eslint-disable-line
  if (analytics.data && !regions.length) return <p className="empty">No regional records available. Reports are generated from actual local intake.</p>;
  return <>
    <div className="tools">
      <label>Region<select value={region} onChange={e => setRegion(e.target.value)}>{regions.map(r => <option key={r}>{r}</option>)}</select></label>
      <label>From UTC<input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
      <label>Through UTC<input type="date" value={to} onChange={e => setTo(e.target.value)} /></label>
      <Act onClick={generate}>Generate</Act><button type="button" onClick={() => window.print()}>Print / Save PDF</button>
      {identity.role !== 'viewer' && !identity.stores.length && <Act onClick={async () => {
        if (!from || !to) throw Error('Select the first and last UTC dates');
        const r = await (await api('reports/regional/publications', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({region, period_start: from, period_end: to})})).json();
        tell('Regional summary queued with ' + r.summary.total + ' complaints. View delivery status in Processing jobs.');
      }}>Queue cloud summary</Act>}
    </div>
    {report && <>
      <h3>{region} · evidence brief</h3>
      <p>{report.total} complaints · {report.reviewed} human reviewed · {report.incidents} linked incidents</p>
      <p>Receipt time determines this report period. Model-ranked weekly briefs are in the Evaluation Centre.</p>
      {report.evidence.map(row => <article key={row.id}><small>{row.store} · {row.id}</small><p>{row.text}</p>
        <small>{row.severity ? 'Human reviewed: ' + row.severity + ' · ' + row.department : 'Awaiting review'}</small></article>)}
      {report.total > report.evidence.length && <p>Showing the latest {report.evidence.length} evidence records.</p>}
    </>}
  </>;
}

// ---------- RT-05 demo (offline Model 1) ----------
// Every example below was tested on Model 1; results are produced live by the model, never shown from a script.
const DEMO_EXAMPLES = [
  {title: 'Allergen, Hinglish', channel: 'online', store: 'ST-NWRDO', rating: 1, expect: 'IT18 · critical · Merchandising',
    text: 'Saffron Choice biscuit packet pe no peanuts likha tha, Kothrud store se liya, beti ko khaate hi allergic reaction hua, face swell ho gaya, hospital le gaye. Label galat hai'},
  {title: 'Expired product, English', channel: 'online', store: 'ST-DK8JZ', rating: 1, expect: 'IT16 · critical · Store Ops',
    text: 'The paneer I bought yesterday at Velachery was 4 days past expiry and my son had a stomach ache after eating it.'},
  {title: 'Freezer, Tamil', channel: 'online', store: 'ST-DK8JZ', rating: 2, expect: 'IT10 · high · Store Ops',
    text: 'Velachery store la freezer work aagala, ice cream ellam urugiduchu, curd kooda pulichiduchu'},
  {title: 'Checkout queue, Marathi', channel: 'online', store: 'ST-NWRDO', rating: 2, expect: 'IT01 · low · Store Ops',
    text: 'Kothrud store madhe billing la khup mothi rang hoti, 40 minute ubha rahilo, fakt ek counter chalu hota'},
  {title: 'Payment failed, Hinglish (no store needed)', channel: 'in_app', store: 'online-only', rating: 1, expect: 'IT27 · medium · Digital',
    text: 'UPI se 840 rupees kat gaye par order fail ho gaya, refund bhi nahi aaya do din se'},
  {title: 'Price mismatch, Hinglish', channel: 'online', store: 'ST-RQ90E', rating: 2, expect: 'IT19 · low · Merchandising',
    text: 'Powai store mein atta ka shelf price aur bill price alag hai, 299 vs 349'},
  {title: 'Praise (not escalated)', channel: 'online', store: 'ST-EKO62', rating: 5, expect: 'NI01 · not actionable',
    text: 'Staff at Saffron Express Dadar was very helpful today, found everything quickly. Thank you!'},
  {title: 'Four problems, three departments', channel: 'online', store: 'ST-BLYKN', rating: 1, expect: 'HR + Supply Chain + Store Ops',
    text: 'POTATOES KULLIPOINAI, MILK PALGIPOINAI, AC WORK CHESTHALE , security guard was very rude to my mother'},
];
const DEMO_RESULTS = [
  ['Classification (0.5 issue macro-F1 + 0.25 severity + 0.25 actionable)', '0.954'],
  ['Issue type macro-F1', '0.944'], ['Severity weighted-F1', '0.958'], ['Actionable F1', '0.971'],
  ['Lead score (public IT17 incident, flagged 1 week before the naive detector)', '0.50'],
  ['Primary score = 0.6 × classification + 0.4 × lead', '0.772'], ['Organisers\u2019 baseline primary score', '0.481'],
  ['Escalated as actionable that are truly actionable (1,779 records)', '97.0%'],
  ['Escalated as high or critical that are truly actionable (420 records)', '97.9%'],
  ['Flags per week (limit 3)', '2.5 public · 3.0 hidden'],
];
const ESCALATION_RULE = [
  ['critical', 'Harm or imminent danger: injury, illness, hospital visit, allergic reaction, assault', 'Owning department + regional manager, same day'],
  ['high', 'Safety, allergens, food safety, hygiene, staff misconduct (policy floor)', 'Owning department within 24 hours'],
  ['medium', 'Repeated or costly; failed payments (money held)', 'Department queue + weekly brief'],
  ['low', 'Minor, one-off', 'Weekly regional brief'],
];

function DemoExample({example}) {
  const {api, open} = useApp();
  const [state, setState] = useState(null);
  async function send() {
    setState({busy: 'Sending…'});
    const r = await fetch('/api/v1/customer/' + example.channel, {method: 'POST',
      headers: {'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID()},
      body: JSON.stringify({store: example.store, rating: example.rating, text: example.text})});
    if (!r.ok) throw Error('Submission failed (HTTP ' + r.status + ')');
    const {feedback_id: id} = await r.json();
    setState({busy: 'Model 1 is reading it…', id});
    for (let i = 0; i < 40; i++) {
      const record = await (await api('complaints/' + id)).json();
      if (record.prediction) return setState({id, p: record.prediction});
      await new Promise(done => setTimeout(done, 1500));
    }
    setState({id, error: 'Still analysing; open it from the Overview feed in a moment.'});
  }
  const p = state?.p;
  return <article className="demo-example">
    <h4>{example.title}</h4>
    <small>{CHANNEL_LABEL[example.channel]} · {example.store}{example.rating ? ' · ' + example.rating + '★' : ''}</small>
    <p>“{example.text}”</p>
    <div className="tools"><Act onClick={send} disabled={!!state?.busy}>{state?.busy || (p ? 'Send again' : 'Send to Model 1')}</Act>
      {state?.id && !state.busy && <button type="button" onClick={() => open(state.id)}>Open evidence</button>}</div>
    {state?.error && <p className="empty">{state.error}</p>}
    {p && <Table headers={['Issue', 'Severity', 'Department', 'Actionable', 'Evidence']} rows={[
      [p.issue_type_id + ' ' + (p.issue_name || ''), p.severity, p.owner_department || 'None', p.actionable ? 'Yes' : 'No',
        (p.evidence || []).map(e => e.quote).join(' … ')],
      ...(p.additional_issues || []).map(e => [e.issue_type_id + ' ' + (e.issue_name || ''), e.severity, e.owner_department,
        e.actionable ? 'Yes' : 'No', e.evidence?.quote])]} />}
  </article>;
}

function BriefText({text}) {
  return <div className="demo-brief">{text.split('\n').filter(Boolean).map((line, i) => {
    const clean = line.replace(/\*\*/g, '');
    if (line.startsWith('# ')) return <h4 key={i}>{clean.slice(2)}</h4>;
    if (/^\s+- /.test(line)) return <blockquote key={i}>{clean.replace(/^\s+- /, '')}</blockquote>;
    return <p key={i} className={/^\d+\. /.test(line) ? 'demo-brief-item' : undefined}>{clean}</p>;
  })}</div>;
}

function RT05Demo() {
  const {api, health} = useApp();
  const ready = health?.mode === 'offline' && String(health?.analysis_model || '').startsWith('model1');
  const [weeks, setWeeks] = useState([]);
  const [detectWeek, setDetectWeek] = useState('2026-05-11');
  const [briefWeek, setBriefWeek] = useState('2026-08-10');
  const [flags, setFlags] = useState(null);
  const [brief, setBrief] = useState(null);
  const [region, setRegion] = useState('South');
  useEffect(() => { if (ready) api('model1/weeks').then(r => r.json()).then(d => setWeeks(d.weeks)).catch(() => {}); }, [ready, api]);
  const post = async (path, body) => (await api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})).json();
  if (!ready) return <section className="panel"><h2>Offline · Model 1 is not running</h2>
    <p>This page runs Model 1 itself. Use <strong>Switch mode</strong> (top right) and open <strong>Offline · Model 1 (ZENITH rules)</strong>.</p></section>;
  const weekSelect = (value, set) => <select value={value} onChange={e => set(e.target.value)} aria-label="Week">
    {(weeks.length ? weeks : [value]).map(w => <option key={w}>{w}</option>)}</select>;
  return <>
    <section className="panel"><h2>1 · Read, classify and route any message</h2>
      <p>Click <strong>Send to Model 1</strong>. The message goes in through the customer portal, Model 1 labels it offline,
        and you see the issue type, severity, owning department and actionable flag, with the customer’s own words as evidence.</p>
      <div className="demo-grid">{DEMO_EXAMPLES.map(e => <DemoExample key={e.title} example={e} />)}</div></section>

    <section className="panel"><h2>2 · Severity and escalation rule</h2>
      <p>Severity = the higher of the taxonomy’s policy floor and the impact in the text. It is never lowered below the floor.
        Actionable = a real issue, specific, and routable (store known, or an order, app, payment, refund or loyalty issue).</p>
      <Table headers={['Severity', 'When', 'Goes to']} rows={ESCALATION_RULE} />
      <p>An emerging-issue flag goes to the regional manager with its evidence.</p></section>

    <section className="panel"><h2>3 · Emerging-issue detector (the official command)</h2>
      <p>Runs <code>python FULL_CODE/detect.py --feedback … --as-of WEEK --out …</code>, the exact command the jury runs.
        It only uses feedback up to that week’s Sunday, and each flag cites at least two records from that store and week.</p>
      <div className="tools">{weekSelect(detectWeek, setDetectWeek)}
        <Act className="primary" onClick={async () => { setFlags(null); setFlags(await post('model1/detect', {as_of: detectWeek})); }}>Run detector for this week</Act></div>
      {flags && <>
        <p>{flags.flags.length} flag{flags.flags.length === 1 ? '' : 's'} for the week of {flags.as_of} · ran in {flags.seconds} s on this laptop (limit 600 s) · no internet</p>
        {flags.flags.map(f => <article key={f.store_id + f.issue_type_id} className="demo-flag">
          <h4>{f.issue_type_id} at {f.store_name || f.store_id} ({f.store_id}) · confidence {Number(f.confidence).toFixed(2)}</h4>
          <small>{f.evidence_count} evidence records this week</small>
          {f.evidence.map(e => <blockquote key={e.feedback_id}>“{e.text}” <small>({OFFICIAL_LABEL[e.channel] || e.channel} · {e.feedback_id})</small></blockquote>)}
        </article>)}
        {detectWeek === '2026-05-11' && <p>The public worked example is IT17 at Saffron Market Kankarbagh (ST-D69EG): the naive detector first catches it in the week of 2026-05-18, so this flag is one week earlier.</p>}
      </>}</section>

    <section className="panel"><h2>4 · Weekly regional brief</h2>
      <p>Top 5 issues per region with owner, severity, trend arrow versus last week, affected stores and evidence quotes.</p>
      <div className="tools">{weekSelect(briefWeek, setBriefWeek)}
        <Act className="primary" onClick={async () => { setBrief(null); setBrief(await post('model1/brief', {as_of: briefWeek})); }}>Generate briefs</Act></div>
      {brief && <>
        <div className="tools">{Object.keys(brief.regions).map(r => <button type="button" key={r} aria-pressed={r === region}
          className={r === region ? 'primary' : undefined} onClick={() => setRegion(r)}>{r}</button>)}</div>
        {brief.regions[region] && <BriefText text={brief.regions[region]} />}
      </>}</section>

    <section className="panel"><h2>5 · Score and precision statement</h2>
      <p>Measured with the official <code>evaluate.py</code> formulas on the public labelled weeks, with labels predicted
        out-of-fold (5-fold), so Model 1 never scores records it trained on. Source: Model 1 README.</p>
      <Table headers={['Measure', 'Result']} rows={DEMO_RESULTS} /></section>
  </>;
}

// ---------- competition ----------
function EvaluationCentre() {
  const {api, download} = useApp();
  const state = useLoad('evaluation');
  const [week, setWeek] = useState(''); const [region, setRegion] = useState('North');
  const [calc, setCalc] = useState([0, 0, 0, 0]);
  const valid = calc.every(v => v >= 0 && v <= 100);
  const classification = .5 * calc[0] + .25 * calc[1] + .25 * calc[2];
  return <>
    <Loading state={state}>{report => report.status !== 'measured' ? <p className="empty">The official evaluator has no result configured for this workspace.</p> : (() => {
      const d = report.metrics;
      const rows = [['Primary score', d.primary_score], ['Classification', d.classification_score], ['Issue macro-F1', d.issue_type_macro_f1], ['Severity weighted-F1', d.severity_weighted_f1],
        ['Actionable F1', d.actionable_f1], ['Lead score', d.lead_score], ['Average flags per week', d.avg_flags_per_week], ['Flood factor', d.flood_factor], ['Flag precision', d.flag_precision],
        ['Valid evidence flags', d.n_flags_valid], ['Rejected evidence flags', d.n_flags_rejected], ['Sample week runtime (seconds)', report.seconds],
        ...(report.weekly_runtime?.weeks ? [['Slowest week runtime, all ' + report.weekly_runtime.weeks + ' weeks (seconds, limit 600)', report.weekly_runtime.max_seconds], ['Mean week runtime (seconds)', report.weekly_runtime.mean_seconds]] : []),
        ['Actionable precision', d.precision_statement?.escalated_truly_actionable], ['High / critical actionable precision', d.precision_statement?.escalated_high_or_critical_truly_actionable]]
        .filter(([, v]) => v != null).map(([k, v]) => [k, String(v)]);
      return <><p>{report.split}</p><Table headers={['Metric', 'Value']} rows={rows} />
        {d.incidents?.length > 0 && <Table headers={['Incident', 'Lead weeks', 'Score']} rows={d.incidents.map(i => [i.incident_id, String(i.lead_weeks), String(i.incident_score)])} />}</>;
    })()}</Loading>
    <div className="tools">{[['predictions', 'Predictions CSV', 'R5_predictions.csv'], ['flags', 'Emerging flags CSV', 'R5_emerging_flags.csv'], ['command', 'Detector command', 'detector_cmd.txt'],
      ['score', 'Evaluator JSON', 'score.json'], ['zip', 'Submission ZIP', 'TRUGVOX_R5.zip']].map(([k, l, n]) => <Act key={k} onClick={() => download('evaluation/download/' + k, n)}>{l}</Act>)}</div>
    <h3>Weekly regional briefs</h3>
    <div className="tools"><input type="date" aria-label="Brief week start" value={week} onChange={e => setWeek(e.target.value)} />
      <select aria-label="Brief region" value={region} onChange={e => setRegion(e.target.value)}>{REGIONS.map(r => <option key={r}>{r}</option>)}</select>
      <Act onClick={() => { if (!week) throw Error('Select a Monday from the organizer calendar.'); return download('evaluation/brief?' + new URLSearchParams({week, region}), 'regional-brief-' + week + '-' + region + '.html'); }}>Download regional brief</Act></div>
    <h3>Hypothetical score calculator</h3>
    <div className="tools">{['Issue macro-F1', 'Severity weighted-F1', 'Actionable F1', 'Final lead score'].map((l, i) => <label key={l}>{l} (%)
      <input type="number" min="0" max="100" step="0.01" value={calc[i]} onChange={e => setCalc(calc.map((v, j) => j === i ? Number(e.target.value) : v))} /></label>)}</div>
    <p>{valid ? 'Classification ' + classification.toFixed(2) + '% · Primary score ' + (.6 * classification + .4 * calc[3]).toFixed(2) + '%' : 'Enter percentages from 0 to 100.'}</p>
    <small>Hypothetical calculation, not a measured result. Primary = 0.6 × classification + 0.4 × lead score.</small>
  </>;
}
function Benchmarks() {
  const state = useLoad('benchmarks');
  const m = ['issue_type_macro_f1', 'severity_weighted_f1', 'actionable_f1', 'classification_score'];
  return <Loading state={state}>{d => d.status !== 'measured' ? <p className="empty">No measured benchmark runs are available.</p> : <>
    <Table headers={['Run', 'Issue macro-F1', 'Severity wF1', 'Actionable F1', 'Classification', 'Lead score', 'Primary', 'Scored']} rows={d.runs.map(r => [r.title,
      ...m.map(k => pct(r.metrics[k])), r.primary_comparable ? pct(r.metrics.lead_score) : 'n/a', r.primary_comparable ? pct(r.metrics.primary_score) : 'n/a', String(r.n_scored)])} />
    {d.runs.map(r => <p key={r.id}>{r.title}: {r.note}. Source: {r.source}.</p>)}
    <small>{d.note}</small>
  </>}</Loading>;
}
function SubmissionExport() {
  const {download} = useApp();
  const state = useLoad('submission/manifest');
  return <Loading state={state}>{d => d.status !== 'available' ? <p className="empty">No submission package has been generated.</p> : <>
    <h3 className={d.ready ? '' : 'sev-critical'}>{d.ready ? 'Package passes all checks' : 'Package needs attention'}</h3>
    <p>{d.file} · {(d.bytes / 1024).toFixed(0)} KB · {d.entries} files</p>
    <Table headers={['Check', 'Result', 'Detail']} rows={d.checks.map(c => [c.check, c.ok ? 'Pass' : 'Fail', c.detail == null ? '' : Array.isArray(c.detail) ? c.detail.join(', ') : String(c.detail)])} />
    <div className="tools">{[['zip', 'Submission ZIP', d.file], ['predictions', 'R5_predictions.csv', 'R5_predictions.csv'], ['flags', 'R5_emerging_flags.csv', 'R5_emerging_flags.csv'], ['command', 'detector_cmd.txt', 'detector_cmd.txt']]
      .map(([k, l, n]) => <Act key={k} onClick={() => download('evaluation/download/' + k, n)}>Download {l}</Act>)}</div>
    <details><summary>Package contents</summary><pre>{d.tree.join('\n')}</pre></details>
  </>}</Loading>;
}

// ---------- administration ----------
function Users() {
  const state = useLoad('users');
  return <Loading state={state}>{users => <>
    <Table headers={['Account', 'Role', 'Status', 'Department', 'Portal', 'Regions', 'Stores', 'HR', 'Hosted sign-in']} rows={users.map(u => [u.id, u.role, u.active ? 'Active' : 'Revoked',
      u.department, u.intake_portal, u.regions.join(', ') || 'All', u.stores.length ? u.stores.length + ' stores' : 'All', u.hr_access ? 'Yes' : 'No', u.hosted_identity ? 'Bound' : '—'])} />
    <small>Roles and scopes are changed only through scripts/users.py on this machine. Token values are never displayed.</small>
  </>}</Loading>;
}
function AuditLogs() {
  const {open} = useApp();
  const [event, setEvent] = useState('');
  const [events, setEvents] = useState([]);
  const state = useLoad('audit-log?limit=300' + (event ? '&event=' + encodeURIComponent(event) : ''));
  useEffect(() => { if (state.data && !events.length) setEvents(state.data.events); }, [state.data]); // eslint-disable-line
  return <>
    <select aria-label="Event type" value={event} onChange={e => setEvent(e.target.value)}><option value="">All events</option>{events.map(e => <option key={e}>{e}</option>)}</select>
    <Loading state={state}>{d => <Table headers={['Time (IST)', 'Event', 'Record', 'Actor', 'Detail']} rows={d.entries.map(e => [when(e.created_at), e.event,
      <button type="button" onClick={() => open(e.complaint_id)}>{e.complaint_id.slice(0, 8)}</button>, e.detail.actor || '—',
      JSON.stringify(Object.fromEntries(Object.entries(e.detail).filter(([k]) => k !== 'actor'))).slice(0, 140)])} />}</Loading>
  </>;
}
function DataImport() {
  const {api, tell, reloadWorkspace} = useApp();
  const [format, setFormat] = useState('csv');
  const file = useRef(null);
  return <>
    <select aria-label="CSV format" value={format} onChange={e => setFormat(e.target.value)}><option value="csv">Workspace CSV</option><option value="organizer">Official RT-05 feedback.csv</option></select>
    <p>{format === 'organizer' ? 'Offline administrator import. Preserves official feedback IDs, IST timestamps, and missing store IDs or ratings. Maximum 50,000 rows / 20 MiB.'
      : 'Upload UTF-8 CSV with text, store_id, region, channel and optional language. Channels: online, in_app, staff, call_centre. Maximum 1,000 rows / 2 MiB.'}</p>
    <input ref={file} type="file" accept=".csv,text/csv" aria-label="CSV to import" />
    <Act onClick={async () => {
      if (!file.current.files[0]) throw Error('Choose a CSV');
      const body = new FormData(); body.append('file', file.current.files[0]);
      const r = await (await api('import/' + format, {method: 'POST', body})).json();
      tell(r.inserted === undefined ? r.rows + ' rows accepted. File SHA-256: ' + r.sha256 : r.inserted + ' imported · ' + r.existing + ' already present. File SHA-256: ' + r.sha256);
      await reloadWorkspace();
    }}>Validate and import</Act>
  </>;
}
function Justified({label, onSubmit, children, checkbox}) {
  const [note, setNote] = useState(''); const [checked, setChecked] = useState(false);
  return <div className="notice">{children}
    <textarea aria-label={label} placeholder={label} value={note} onChange={e => setNote(e.target.value)} />
    {checkbox && <label><input type="checkbox" checked={checked} onChange={e => setChecked(e.target.checked)} /> {checkbox}</label>}
    {onSubmit(note, checked)}</div>;
}
function ProcessingJobs() {
  const {api, tell, identity} = useApp();
  const [version, setVersion] = useState(0);
  const jobs = useLoad('jobs', [version]); const sync = useLoad('sync', [version]); const delivery = useLoad('delivery', [version]); const workspace = useLoad('delivery/workspace', [version]);
  const [panelState, setPanel] = useState(null);
  const refresh = () => { setPanel(null); setVersion(v => v + 1); };
  const post = (path, body) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const admin = identity.role === 'admin';
  async function openConflict(id) { setPanel({kind: 'delivery', id, data: await (await api('delivery/' + id + '/conflict')).json()}); }
  async function openIncident(id) { setPanel({kind: 'incident', id, data: await (await api('delivery/workspace/' + id + '/conflict')).json()}); }
  return <>
    <p className="empty">Analysis requires a verified model and the official taxonomy. Transcription and delivery have separate provider settings.</p>
    <Loading state={jobs}>{rows => <Table headers={['Job', 'State', 'Reason']} rows={rows.map(r => [r.kind, r.status, r.error || ''])} />}</Loading>
    <h3>Synchronization outbox</h3>
    <Loading state={sync}>{s => <><p>{s.reason}</p><Table headers={['Complaint', 'Version', 'State']} rows={s.outbox.map(r => [r.complaint_id, String(r.version), r.status])} /></>}</Loading>
    <h3>Delivery worker</h3>
    <Loading state={delivery}>{d => <><p>{d.reason}</p>
      <Table headers={['Version', 'State', 'Attempts', 'Next retry', '']} rows={d.events.map(r => [String(r.version), r.status, String(r.attempts),
        r.status === 'PENDING' && r.next_attempt ? when(r.next_attempt) : '—',
        r.status === 'FAILED' && admin ? <button type="button" onClick={() => setPanel({kind: 'retry', id: r.id})}>Retry failed delivery</button>
          : r.status === 'CONFLICT' && admin ? <Act onClick={() => openConflict(r.id)}>Review conflict</Act> : r.status === 'CONFLICT' ? 'Held for reconciliation' : ''])} />
      <h3>Transcription worker</h3>
      <p>{d.transcription_enabled ? 'Online transcription configured; original recordings and transcripts remain independently reviewable.' : 'Offline / not configured. Original recordings are preserved; no speech API is called.'}</p></>}</Loading>
    <Loading state={jobs}>{rows => rows.filter(j => j.kind === 'TRANSCRIPTION' && ['FAILED', 'REVIEW_REQUIRED'].includes(j.status)).map(job =>
      <section key={job.id}><p>{job.status} · {job.error}</p>{admin && <Justified label="Required justification after checking provider outcome"
        checkbox="I checked the provider outcome before authorizing a new request" onSubmit={(note, checked) => <Act onClick={async () => {
          await post('transcription/' + job.id + '/retry', {note, provider_checked: checked}); tell('Transcription retry authorized.'); refresh();
        }}>Authorize transcription retry</Act>} />}</section>)}</Loading>
    <h3>Supabase workspace writes</h3>
    <Loading state={workspace}>{w => <><p>{w.enabled ? 'Incidents, predictions and report summaries are queued for Supabase.' : 'Supabase delivery is offline. Workspace changes are saved in the local queue.'}</p>
      <Table headers={['Record', 'State', 'Attempts', 'Details', 'Action']} rows={w.events.map(i => [i.kind, i.state, String(i.attempts), i.error || '',
        i.kind === 'incident' && i.state === 'CONFLICT' && admin ? <Act onClick={() => openIncident(i.id)}>Reconcile incident</Act>
          : ['prediction', 'report'].includes(i.kind) && ['CONFLICT', 'FAILED'].includes(i.state) && admin
            ? <button type="button" onClick={() => setPanel({kind: 'workspace-retry', id: i.id})}>Retry after fixing cause</button> : ''])} /></>}</Loading>
    {panelState?.kind === 'workspace-retry' && <Justified label="Required justification: what was fixed" onSubmit={note => <Act onClick={async () => {
      if (!note.trim()) throw Error('Add a justification');
      await post('delivery/workspace/' + panelState.id + '/retry', {note}); tell('Delivery queued for retry.'); refresh();
    }}>Confirm retry</Act>} />}
    {panelState?.kind === 'retry' && <Justified label="Required retry justification" onSubmit={note => <Act onClick={async () => {
      if (!note.trim()) throw Error('Add a retry justification');
      await post('delivery/' + panelState.id + '/retry', {note}); tell('Retry queued; delivery runs only when online sync is configured'); refresh();
    }}>Confirm retry</Act>} />}
    {panelState?.kind === 'delivery' && (() => {
      const c = panelState.data, path = 'delivery/' + panelState.id + '/conflict';
      const resolve = async (decision, note) => {
        if (!note.trim()) throw Error('Add a resolution justification');
        const r = await (await post(path, {action: decision, note, decision_id: c.decision_id, local_head: c.local_head, remote_version: c.remote?.version})).json();
        tell(r.status === 'SUPERSEDED' ? 'Cloud version kept. Local evidence is available.' : 'Delivery queued for retry.'); refresh();
      };
      return <section className="delivery-conflict"><h3>Delivery conflict</h3>
        {c.kind === 'supabase_version' ? <Justified label="Resolution justification" onSubmit={note => <>
          <Act onClick={() => resolve('keep_cloud', note)}>Keep cloud version</Act>
          {c.can_retry_local && <Act onClick={() => resolve('retry_local', note)}>Retry against reviewed cloud version</Act>}</>}>
          <details><summary>Queued local version {c.local_version}</summary><pre>{JSON.stringify(c.local, null, 2)}</pre></details>
          <details><summary>Current cloud version {c.remote.version}</summary><pre>{JSON.stringify(c.remote, null, 2)}</pre></details>
          <p>Keeping the cloud version retires the queued versions through local version {c.local_head}. Local evidence stays available.</p>
        </Justified> : <Justified label="Resolution justification" onSubmit={note => <Act onClick={() => resolve('retry_provider', note)}>Retry after provider repair</Act>}>
          <p>Check and correct the provider destination or record before retrying. Delivery checks for conflicts again.</p></Justified>}
      </section>;
    })()}
    {panelState?.kind === 'incident' && (() => {
      const r = panelState.data, path = 'delivery/workspace/' + panelState.id + '/conflict';
      const decide = async (choice, note) => {
        if (!note.trim()) throw Error('Enter a justification.');
        await post(path, {action: choice, review_token: r.review_token, note});
        tell(choice === 'keep_cloud' ? 'Cloud version kept. Local incident history is preserved.' : 'Reviewed local state queued for Supabase.'); refresh();
      };
      return <section className="incident-write-conflict"><h3>Reconcile incident</h3>
        <Justified label="Incident resolution justification" onSubmit={note => <>
          <Act onClick={() => decide('keep_cloud', note)}>Keep cloud version</Act><Act onClick={() => decide('publish_local', note)}>Queue local state</Act>
          <Act onClick={() => openIncident(panelState.id)}>Reload versions</Act></>}>
          <details open><summary>Local version {r.local.version}</summary><p>{r.local.title} · {r.local.state} · {r.local.department || 'Unassigned'}</p></details>
          <details open><summary>Supabase version {r.remote.version}</summary><p>{r.remote.title} · {r.remote.state} · {r.remote.department || 'Unassigned'}</p>
            {(r.remote.history || []).map((h, i) => <p key={i}>{h.state} · {h.note}</p>)}</details>
          <p>Keeping the cloud version retires queued local edits. Publishing the local state appends a resolution entry to the cloud history.</p>
        </Justified></section>;
    })()}
  </>;
}
function Settings() {
  const {identity} = useApp();
  const state = useLoad('system/integrations');
  return <Loading state={state}>{i => {
    const status = ready => ready ? 'Configured' : i.mode === 'offline' ? 'Offline' : 'Awaiting configuration';
    return <>
      <h3>Execution mode</h3><p>{i.mode === 'offline' ? 'Offline · SQLite, local evidence and the local model. No cloud requests.' : 'Online · Supabase, Google, Groq transcription and cloud analysis (NVIDIA Kimi or a free OpenRouter model) when configured.'}</p>
      <Table headers={['Service', 'Status']} rows={[[i.analysis_provider, i.analysis_configured ? 'Configured' : i.analysis_reason], ['Groq transcription', status(i.groq_configured)],
        ['Supabase delivery', status(i.supabase_delivery_configured)], ['Google Drive and Sheets', status(i.google_delivery_configured)], ['Realtime', i.realtime_status]]} />
      <h3>Your access</h3><p>{identity.id} · {identity.role} · Regions: {identity.regions.join(', ') || 'all'} · Stores: {identity.stores.join(', ') || 'all'} · HR: {identity.hr_access ? 'authorized' : 'restricted'}</p>
      <h3>Backup and recovery</h3><p>The local backup script captures SQLite and checksum-verified files. Restores use a separate directory.</p>
    </>;
  }}</Loading>;
}


function Organization() {
  const state = useLoad('organization');
  const n = v => Number(v || 0).toLocaleString('en-IN');
  return <Loading state={state}>{o => <>
    <section className="notice"><h2>{o.name}</h2><p>{o.description}</p>
      <small>{o.website} · uses {o.product} · {o.synthetic_notice}</small></section>
    <div className="insight-grid">
      <Card label="Stores" value={o.totals.stores} detail={o.totals.cities + ' cities · ' + o.totals.states + ' states'} />
      <Card label="Regions" value={o.totals.regions} detail="Each with a Regional Manager" />
      <Card label="Weekly footfall" value={n(o.totals.weekly_footfall)} detail="Average visits a week, all stores" />
      <Card label="Issue categories" value={o.totals.issue_types} detail={o.totals.non_issue_types + ' non-issue categories'} />
    </div>
    <h3>Store formats</h3>
    <Table headers={['Format', 'Size', 'Stores']} rows={o.formats.map(f => [f.format, f.size, String(f.stores)])} />
    <h3>Regions</h3>
    <Table headers={['Region', 'Owner', 'Stores', 'Formats', 'Cities', 'Weekly footfall']} rows={o.regions.map(r => [r.region, r.owner, String(r.stores),
      Object.entries(r.formats).map(([k, v]) => k.replace('Saffron ', '') + ' ' + v).join(', '), r.cities.join(', '), n(r.weekly_footfall)])} />
    <h3>Departments and what they own</h3>
    <Table headers={['Department', 'Head', 'Issue types routed here']} rows={o.departments.map(d => [d.department, d.head,
      d.issue_types.map(i => i.id + ' ' + i.name + (i.policy_floor !== 'low' ? ' (≥' + i.policy_floor + ')' : '')).join('; ')])} />
    <h3>Feedback channels</h3>
    <Table headers={['Channel', 'Source']} rows={Object.entries(o.channels).map(([k, v]) => [k, v])} />
    <h3>Escalation policy</h3>
    <Table headers={['Severity', 'Who and when']} rows={o.escalation.map(e => [e.severity, e.rule])} />
  </>}</Loading>;
}

// ---------- shell ----------
const VIEWS = {
  'Overview': Overview, 'Channel dashboards': ChannelDashboards, 'Cloud results': CloudResults,
  'Store directory': StoreDirectory, 'Department Portal': DepartmentPortalView, 'Review queue': ReviewQueue, 'Severity & escalations': SeverityView,
  'Emerging issues': EmergingIssues, 'Evidence Centre': EvidenceCentre, 'Duplicate reports': Duplicates,
  'Language analytics': LanguageView, 'Trend analysis': TrendView, 'Store analytics': StoreAnalytics, 'Regional report': RegionalReport,
  'RT-05 Demo': RT05Demo, 'Evaluation Centre': EvaluationCentre, 'Model Benchmarks': Benchmarks, 'Official Submission Export': SubmissionExport,
  'Organization': Organization, 'Users & permissions': Users, 'Audit logs': AuditLogs, 'Data import': DataImport, 'Processing jobs': ProcessingJobs, 'Settings': Settings,
};
const INTAKE_PATHS = {'/intake/online': ['Online reviews', 'online'], '/intake': ['Internal feedback', 'in_app'], '/intake/in-app': ['Internal feedback', 'in_app'],
  '/intake/internal': ['Internal feedback', 'in_app'], '/intake/staff': ['Internal feedback', 'staff'], '/intake/call-centre': ['Internal feedback', 'call_centre']};
const SLUG = {'in-app': 'in_app', staff: 'staff', audio: 'call_centre'};
function fromLocation() {
  const intake = INTAKE_PATHS[location.pathname];
  if (intake) {
    const slug = new URLSearchParams(location.search).get('channel');
    return {view: intake[0], channel: SLUG[slug] || intake[1]};
  }
  const view = new URLSearchParams(location.search).get('view');
  return {view: PAGES[view] ? view : 'Overview'};
}
function toLocation({view, channel}) {
  if (view === 'Online reviews') return '/intake/online';
  if (view === 'Internal feedback') return '/intake/internal' + (channel && channel !== 'in_app' ? '?channel=' + ({staff: 'staff', call_centre: 'audio'}[channel]) : '');
  return view === 'Overview' ? '/' : '/?view=' + encodeURIComponent(view);
}

function Workspace({token, identity, health, lock}) {
  const [route, setRoute] = useState(() => {
    const r = fromLocation();
    return ADMIN_ONLY.has(r.view) && identity.role !== 'admin' ? {view: 'Overview'} : r;
  });
  const [message, setMessage] = useState('Local workspace unlocked');
  const [evidence, setEvidence] = useState(null);
  const [workspaceVersion, setWorkspaceVersion] = useState(0);
  const [theme, setTheme] = useState(() => { try { return localStorage.getItem('trugvox-theme') || 'light'; } catch { return 'light'; } });
  useEffect(() => { document.body.classList.toggle('light', theme === 'light'); try { localStorage.setItem('trugvox-theme', theme); } catch {} }, [theme]);
  useEffect(() => { document.title = route.view + ' | TRUGVOX'; }, [route.view]);
  useEffect(() => {
    const pop = () => setRoute(fromLocation());
    addEventListener('popstate', pop); return () => removeEventListener('popstate', pop);
  }, []);

  const api = useCallback(async (path, options = {}) => {
    const r = await fetch('/api/v1/' + path, {...options, headers: {Authorization: 'Bearer ' + token, ...options.headers}});
    if (!r.ok) {
      let detail = 'Request failed (HTTP ' + r.status + ')';
      try { const body = await r.json(); detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail); } catch {}
      throw Error(detail);
    }
    return r;
  }, [token]);
  const download = useCallback(async (path, name) => {
    const url = URL.createObjectURL(await (await api(path)).blob());
    const link = document.createElement('a'); link.href = url; link.download = name; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }, [api]);
  const show = useCallback((view, extra = {}) => {
    const next = {view, ...extra};
    setRoute(next);
    const path = toLocation(next);
    if (location.pathname + location.search !== path) history.pushState({view}, '', path);
  }, []);
  const ctx = useMemo(() => ({api, download, identity, health, show, tell: setMessage, open: setEvidence, workspaceVersion,
    reloadWorkspace: async () => setWorkspaceVersion(v => v + 1)}), [api, download, identity, health, show, workspaceVersion]);

  const [eyebrow, heading, description] = PAGES[route.view];
  const View = VIEWS[route.view];
  const online = health?.mode === 'online';
  return <App.Provider value={ctx}>
    <a className="skip" href="#main">Skip to content</a>
    <aside className="app-sidebar" aria-label="Application navigation">
      <a className="app-brand" href="/" onClick={e => { e.preventDefault(); show('Overview'); }}><img className="workspace-wordmark" src="/brand/wordmark.png" alt="TRUGVOX" /><img className="workspace-mark" src="/brand/icon.png" alt="TRUGVOX" /></a>
      <div className="org-box"><span className="org-icon">SR</span><div>Saffron Retail Group<small>{online ? 'Supabase · Google · APIs' : 'Offline-first operations'}</small></div><span className="status-dot" /></div>
      <nav className="ops-tabs">{GROUPS.map(([label, items]) => <React.Fragment key={label}>
        <div className="nav-label nav-group-label">{label}</div>
        {items.filter(([name]) => !ADMIN_ONLY.has(name) || identity.role === 'admin').map(([name, icon]) =>
          <button type="button" key={name} data-icon={icon} title={name} aria-label={name} className={route.view === name ? 'active' : ''}
            aria-current={route.view === name ? 'page' : undefined} onClick={() => show(name)}>{name}</button>)}
      </React.Fragment>)}</nav>
      <div className="sidebar-footer">
        <button type="button" className="sidebar-submit" disabled={identity.role === 'viewer'} onClick={() => show('Internal feedback')}>⇧  Submit a report  ↗</button>
        <div className="sidebar-user"><span className="avatar">{identity.id.slice(0, 2).toUpperCase()}</span><div>{identity.id}<small>{identity.role}</small></div>
          <button type="button" aria-label="Lock workspace" onClick={lock}>↪</button></div>
      </div>
    </aside>
    <header className="app-topbar"><div className="breadcrumb"><span>Workspace</span><span>/</span><strong>{route.view}</strong></div>
      <div className="top-actions"><span className="connection-label"><span className="status-dot" />{online ? 'Online connection' : 'Local connection'}</span>
        {health?.launcher_url && <a className="mode-switch" href={health.launcher_url} title="Choose Online or Offline mode">⇄ Switch mode</a>}
        <button type="button" title="Toggle color theme" aria-label="Toggle color theme" onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}>☼</button></div></header>
    <div className="context-strip"><strong>◇  {online ? 'ONLINE MODE' : 'OFFLINE MODE'}</strong><span>{online ? 'Supabase, Google Drive/Sheets, Groq transcription and NVIDIA analysis' : 'SQLite, local files and the local model · no cloud requests'}</span></div>
    <main id="main" className="workspace-main">
      <div className={route.view === 'Overview' ? 'page-heading workspace-hero' : 'page-heading'}><div><small className="eyebrow">{eyebrow}</small><h1>{heading}</h1><p>{description}</p></div>
        <div className="heading-actions"><button type="button" onClick={() => setWorkspaceVersion(v => v + 1)}>⟳  Refresh</button>
          <button type="button" className="primary" disabled={identity.role === 'viewer'} onClick={() => show('Internal feedback')}>＋  New report</button></div></div>
      <p id="message" role="status" aria-live="polite">{message}</p>
      <p id="access-label"><small>Signed in as {identity.id} · {identity.role} · Regions: {identity.regions.join(', ') || 'all'} · Stores: {identity.stores.join(', ') || 'all'} · HR: {identity.hr_access ? 'authorized' : 'restricted'}</small></p>
      <section className={route.view === 'Overview' ? 'workspace-view overview-view' : 'workspace-view ops-panel'} key={route.view + workspaceVersion}>
        {route.view !== 'Overview' && <h2>{route.view}</h2>}
        {route.view === 'Online reviews' || route.view === 'Internal feedback'
          ? <Intake initialChannel={route.view === 'Online reviews' ? 'online' : route.channel || 'in_app'} />
          : route.view === 'Incidents' ? <Incidents focus={route.incident} /> : <View />}
      </section>
      <footer className="app-footer"><span>TRUGVOX · Saffron Retail Group</span><span>{online ? 'Online workspace' : 'Private local workspace'}</span></footer>
    </main>
    {evidence && <EvidenceDialog key={evidence} id={evidence} onClose={() => setEvidence(null)} />}
  </App.Provider>;
}

function LoginMode() {
  const [health, setHealth] = useState(null);
  useEffect(() => { fetch('/api/v1/health').then(r => r.json()).then(setHealth).catch(() => {}); }, []);
  if (!health) return null;
  return <p>Running in <strong>{health.mode === 'online' ? 'Online' : 'Offline'} mode</strong>
    {health.launcher_url && <> · <a href={health.launcher_url}>Switch mode</a></>}</p>;
}

function Login({onUnlock, message}) {
  const [status, setStatus] = useState(message || '');
  const [busy, setBusy] = useState(false);
  return <main id="main" className="login-page">
    <section className="login-brand" aria-label="TRUGVOX Voice of Store">
      <img src="/brand/wordmark.png" alt="TRUGVOX" width="748" height="154" />
      <div><p className="brand-kicker">Saffron Retail Group</p><h1>Voice of Store</h1>
        <p>Review feedback across four channels and track how teams respond.</p></div>
    </section>
    <section id="login"><h2>Unlock the dashboard</h2><LoginMode /><form onSubmit={async e => {
      e.preventDefault(); if (busy) return; setBusy(true);
      const input = e.currentTarget.elements.token; const token = input.value.trim(); input.value = '';
      try { await onUnlock(token); } catch (error) { setStatus(error.message); } finally { setBusy(false); }
    }}>
      <label>Local operator token<input name="token" type="password" autoComplete="off" placeholder="Read ~/.trugvox/operator.token" required /></label>
      <button className="primary" disabled={busy}>Unlock workspace</button>
    </form>
      <p className="login-help">Use your assigned token to open the views your role can access.</p>
      {status && <p className="login-status" role="status">{status}</p>}
      <nav className="login-links" aria-label="Feedback and department portals">
        <a href="/departments">Department Portal <span aria-hidden="true">↗</span></a>
        <a href="/feedback/online">Online reviews <span aria-hidden="true">↗</span></a>
        <a href="/feedback/in-app">In-app feedback <span aria-hidden="true">↗</span></a>
        <a href="/feedback/staff">Staff Notes <span aria-hidden="true">↗</span></a>
        <a href="/feedback/call-centre">Call Centre <span aria-hidden="true">↗</span></a>
      </nav>
    </section>
  </main>;
}

function Root() {
  const [session, setSession] = useState(null);
  const [message, setMessage] = useState('');
  async function unlock(token) {
    const headers = {Authorization: 'Bearer ' + token};
    const me = await fetch('/api/v1/me', {headers});
    if (!me.ok) throw Error(me.status === 429 ? 'Too many attempts; retry in one minute.' : 'Token not accepted.');
    const identity = await me.json();
    if (identity.role === undefined) throw Error('Token not accepted.');
    const health = await (await fetch('/api/v1/health')).json();
    setSession({token, identity, health});
  }
  if (!session) return <Login onUnlock={unlock} message={message} />;
  return <Workspace {...session} lock={() => { setSession(null); setMessage('Workspace locked'); }} />;
}

createRoot(document.getElementById('admin-root')).render(<Root />);
