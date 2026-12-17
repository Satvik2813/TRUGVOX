// RT-05 admin modules and grouped navigation. All values come from scoped local APIs.
(() => {
const CHANNEL_NAMES = {online_review: 'Online reviews', in_app: 'In-app feedback', staff_shift_note: 'Staff notes', call_centre_ticket: 'Call centre'};
const SEV_ORDER = ['critical', 'high', 'medium', 'low'];
const newViews = {
  'Channel dashboards': ['FEEDBACK CHANNELS', 'Channel dashboards', 'Volume, ratings and recent records for each of the four official channels.', channelDashboards, '◫'],
  'Severity & escalations': ['OPERATIONS', 'Severity & escalations', 'Actionable high and critical cases, ordered for human review.', severityView, '⚠'],
  'Language analytics': ['INTELLIGENCE', 'Language analytics', 'Declared languages, model-reported languages and writing scripts.', languageView, '文'],
  'Trend analysis': ['INTELLIGENCE', 'Trend analysis', 'Weekly volume by channel and classified issue, with regional top-five issues.', trendView, '↗'],
  'Users & permissions': ['ADMINISTRATION', 'Users & permissions', 'Local accounts, roles, scopes and portal bindings. Provision through the protected CLI.', usersView, '◉'],
  'Audit logs': ['ADMINISTRATION', 'Audit logs', 'Recorded events for every visible feedback record.', auditView, '☰'],
  'Cloud results': ['ONLINE MODE', 'Cloud results', 'Processed results read back from Supabase under row-level security.', cloudView, '☁'],
  'Evidence Centre': ['OPERATIONS', 'Evidence Centre', 'Original images, call recordings, transcripts and model evidence quotes.', evidenceView, '⌕'],
  'Model Benchmarks': ['COMPETITION', 'Model Benchmarks', 'Official evaluator results for every measured model run.', benchmarkView, '≋'],
  'Official Submission Export': ['COMPETITION', 'Official Submission Export', 'Package checks and downloads for teamID_R5.zip.', submissionView, '⇩'],
};
for (const [name, [eyebrowText, title, text]] of Object.entries(newViews)) pageCopy[name] = [eyebrowText, title, text];

const groups = [
  ['OVERVIEW', ['Overview', 'Channel dashboards', 'Cloud results']],
  ['FEEDBACK CHANNELS', ['Online reviews', 'Internal feedback']],
  ['OPERATIONS', ['Store directory', 'Department Portal', 'Review queue', 'Severity & escalations', 'Emerging issues', 'Evidence Centre', 'Incidents', 'Duplicate reports']],
  ['INTELLIGENCE', ['Language analytics', 'Trend analysis', 'Store analytics', 'Regional report']],
  ['COMPETITION', ['Evaluation Centre', 'Model Benchmarks', 'Official Submission Export']],
  ['ADMINISTRATION', ['Users & permissions', 'Audit logs', 'Data import', 'Processing jobs', 'Settings']],
];
const byName = new Map();
for (const button of tabs.querySelectorAll('button')) {
  const name = button.dataset.view || button.textContent;
  button.dataset.view = name;
  byName.set(name, button);
}
for (const [name, spec] of Object.entries(newViews)) {
  const button = action(name, () => show(name));
  button.dataset.view = name; button.dataset.icon = spec[4]; button.title = name; button.setAttribute('aria-label', name);
  byName.set(name, button);
}
const leftovers = [...tabs.children].filter(node => node.tagName === 'BUTTON' && !groups.some(([, names]) => names.includes(node.dataset.view)));
tabs.replaceChildren();
for (const [label, names] of groups) {
  const heading = el('div', label); heading.className = 'nav-label nav-group-label'; tabs.append(heading);
  for (const name of names) if (byName.has(name)) tabs.append(byName.get(name));
}
leftovers.forEach(button => tabs.append(button));
document.querySelector('.app-sidebar > .nav-label')?.remove();
const style = el('style', '.nav-group-label{margin:16px 11px 6px}.nav-group-label:first-child{margin-top:0}.insight-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:12px 0}.insight-grid .card{min-height:0}.bar{height:8px;border-radius:4px;background:var(--soft-blue,#24467b);margin-top:6px}.bar>span{display:block;height:100%;border-radius:4px;background:#5b8def}.sev-critical{color:#ff6b6b}.sev-high{color:#ffa94d}.insight-table{width:100%;border-collapse:collapse;font-size:12px}.insight-table th,.insight-table td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}.metadata-box dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;font-size:12px}.metadata-box dt{color:var(--muted)}');
document.head.append(style);

const viewShow = show;
show = async (view, options) => {
  await viewShow(view, options);
  if (newViews[view] && selectedView === view) await newViews[view][3]();
};

function table(headers, rows) {
  const t = el('table'); t.className = 'insight-table';
  const head = el('tr'); headers.forEach(h => head.append(el('th', h))); t.append(head);
  for (const row of rows) { const tr = el('tr'); row.forEach(cell => { const td = el('td'); cell instanceof Node ? td.append(cell) : td.textContent = cell ?? '—'; tr.append(td); }); t.append(tr); }
  if (!rows.length) { const tr = el('tr'), td = el('td', 'No records in your scope yet.'); td.colSpan = headers.length; tr.append(td); t.append(tr); }
  return t;
}
function card(label, value, note) { const c = el('div'); c.className = 'card'; c.append(el('small', label), el('h3', String(value))); if (note) c.append(el('p', note)); return c; }
function bars(counts) {
  const max = Math.max(1, ...Object.values(counts));
  return table(['Value', 'Count', ''], Object.entries(counts).map(([k, v]) => { const b = el('div'); b.className = 'bar'; const s = el('span'); s.style.width = (100 * v / max) + '%'; b.append(s); return [k, String(v), b]; }));
}
async function load(path) { return (await api(path)).json(); }

async function channelDashboards() {
  const [data, records] = await Promise.all([load('insights'), load('complaints')]);
  const grid = el('div'); grid.className = 'insight-grid';
  for (const [id, label] of Object.entries(CHANNEL_NAMES)) {
    const s = data.channels[id] || {count: 0, avg_rating: null, rated: 0};
    grid.append(card(label, s.count, s.avg_rating == null ? 'No ratings recorded' : 'Average rating ' + s.avg_rating + ' from ' + s.rated));
  }
  const filter = el('select'); filter.setAttribute('aria-label', 'Channel');
  filter.append(new Option('All channels', ''));
  Object.entries(CHANNEL_NAMES).forEach(([id, label]) => filter.append(new Option(label, id)));
  const holder = el('div');
  const ids = {online: 'online_review', in_app: 'in_app', staff: 'staff_shift_note', call_centre: 'call_centre_ticket'};
  const render = () => holder.replaceChildren(table(['Received', 'Channel', 'Store', 'Rating', 'Status', 'Feedback', ''],
    records.filter(r => !filter.value || ids[r.payload.channel] === filter.value).slice(0, 100).map(r => [
      new Date(r.created * 1000).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata'}), CHANNEL_NAMES[ids[r.payload.channel]] || r.payload.channel,
      r.payload.store_id || r.payload.store_selection || 'Unresolved', r.payload.rating ?? '—', r.status,
      (r.payload.text || 'Call recording').slice(0, 90), action('Open evidence', () => open(r.id))])));
  filter.onchange = render; render();
  const portals = el('p'); portals.append('Public portals: ');
  [['/feedback/online', 'Online review'], ['/feedback/in-app', 'In-app'], ['/feedback/staff', 'Staff notes'], ['/feedback/call-centre', 'Call centre']]
    .forEach(([href, text], i) => { const a = el('a', text); a.href = href; a.target = '_blank'; portals.append(i ? ' · ' : '', a); });
  panel.append(grid, portals, filter, holder, el('small', 'Feedback is unverified customer and staff input. Most recent 100 shown.'));
}

async function severityView() {
  const data = await load('insights');
  const grid = el('div'); grid.className = 'insight-grid';
  data.escalation.forEach(row => grid.append(card(row.severity.toUpperCase() + ' · ' + row.policy, row.actionable, 'Actionable records')));
  const sev = el('div'); sev.className = 'insight-grid';
  const model = el('section'), review = el('section');
  model.append(el('h3', 'Model suggestions'), bars(data.severity.model));
  review.append(el('h3', 'Human reviews'), bars(data.severity.review));
  sev.append(model, review);
  panel.append(grid, el('h3', 'High and critical queue'), table(['Severity', 'Policy', 'Source', 'Issue', 'Department', 'Store', 'Region', 'Received', ''],
    data.escalation_queue.map(r => { const s = el('strong', r.severity); s.className = 'sev-' + r.severity;
      return [s, r.policy, r.source, r.issue_type_id, r.department, r.store_id || 'Unresolved', r.region, new Date(r.created_at).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata'}), action('Open', () => open(r.id))]; })),
    sev, el('small', data.policy_note + ' Severity = max(policy floor, impact). Human review takes precedence over model suggestions.'));
}

async function languageView() {
  const data = await load('insights');
  const grid = el('div'); grid.className = 'insight-grid';
  for (const [title, counts] of [['Declared by submitter', data.languages.declared], ['Reported by local model', data.languages.detected], ['Writing script of original text', data.languages.scripts]]) {
    const s = el('section'); s.append(el('h3', title), bars(counts)); grid.append(s);
  }
  panel.append(grid, el('small', 'Script is computed from Unicode characters and is not a language identification. Model languages appear only after verified local analysis.'));
}

async function trendView() {
  const data = await load('insights');
  const channels = Object.keys(CHANNEL_NAMES);
  panel.append(el('h3', 'Weekly volume (IST weeks starting Monday)'), table(['Week', ...channels.map(c => CHANNEL_NAMES[c]), 'Top classified issues'],
    data.trend.map(w => [w.week_start, ...channels.map(c => String(w.channels[c] || 0)), Object.entries(w.issues).slice(0, 3).map(([k, v]) => k + ' ×' + v).join(', ') || 'Not classified'])));
  panel.append(el('h3', 'Weekly top-five issues by region'));
  const regions = Object.entries(data.regional_top_five);
  if (!regions.length) panel.append(el('p', 'No classified feedback yet. Top-five issues appear after verified local analysis; counts are never estimated.'));
  const arrow = {up: '↑', down: '↓', flat: '→'};
  for (const [region, block] of regions) {
    panel.append(el('h4', region + ' · week of ' + block.week_start), table(['Issue', 'Cases', 'Previous week', 'Trend'],
      block.issues.map(i => [i.issue_type_id, String(i.cases), String(i.previous), arrow[i.trend]])));
  }
}

async function usersView() {
  const users = await load('users');
  panel.append(table(['Account', 'Role', 'Status', 'Department', 'Portal', 'Regions', 'Stores', 'HR', 'Hosted sign-in'],
    users.map(u => [u.id, u.role, u.active ? 'Active' : 'Revoked', u.department, u.intake_portal, u.regions.join(', ') || 'All', u.stores.length ? u.stores.length + ' stores' : 'All', u.hr_access ? 'Yes' : 'No', u.hosted_identity ? 'Bound' : '—'])),
    el('small', 'Roles and scopes are changed only through scripts/users.py on this machine. Token values are never displayed.'));
}

async function auditView() {
  const filter = el('select'); filter.setAttribute('aria-label', 'Event type');
  const holder = el('div');
  const render = async () => {
    const data = await load('audit-log?limit=300' + (filter.value ? '&event=' + encodeURIComponent(filter.value) : ''));
    if (filter.options.length === 0) { filter.append(new Option('All events', '')); data.events.forEach(e => filter.append(new Option(e, e))); }
    holder.replaceChildren(table(['Time (IST)', 'Event', 'Record', 'Actor', 'Detail'], data.entries.map(e => [
      new Date(e.created_at).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata'}), e.event, action(e.complaint_id.slice(0, 8), () => open(e.complaint_id)),
      e.detail.actor || '—', JSON.stringify(Object.fromEntries(Object.entries(e.detail).filter(([k]) => k !== 'actor'))).slice(0, 140)])));
  };
  filter.onchange = () => render().catch(error => tell(error.message));
  await render();
  panel.append(filter, holder);
}

const pct = v => v == null ? '—' : (100 * v).toFixed(1) + '%';
const when = v => v ? new Date(typeof v === 'number' ? v * 1000 : v).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata'}) : '—';

async function cloudView() {
  const data = await load('cloud/results');
  const status = el('p', data.status + ' · ' + data.detail);
  panel.append(status, table(['Received', 'Channel', 'Store', 'Region', 'Issue', 'Severity', 'Actionable', 'Model', 'Evidence'],
    data.rows.map(r => [when(r.created_at), r.channel, r.store_id || 'Unresolved', r.region, r.issue_type_id, r.severity,
      r.actionable ? 'Yes' : 'No', r.model_version, (r.evidence?.[0]?.quote || '').slice(0, 80)])),
    el('small', 'Offline mode never contacts Supabase. Rows are limited by Supabase RLS and then by your local scope.'));
}

async function evidenceView() {
  const filter = el('select'); filter.setAttribute('aria-label', 'Evidence type');
  [['', 'All evidence'], ['image', 'Staff images'], ['audio', 'Call recordings'], ['transcript', 'Transcripts'], ['quote', 'Model evidence quotes']]
    .forEach(([v, t]) => filter.append(new Option(t, v)));
  const holder = el('div');
  const render = async () => {
    const data = await load('evidence-centre' + (filter.value ? '?kind=' + filter.value : ''));
    holder.replaceChildren(table(['Received', 'Channel', 'Store', 'Image', 'Audio', 'Transcript', 'Evidence quote', 'Issue', ''],
      data.items.map(i => [when(i.created), i.channel, i.store_id || 'Unresolved', i.image ? i.image.mime + ' ' + i.image.sha256.slice(0, 10) : '—',
        i.audio_sha256 ? 'WAV ' + i.audio_sha256.slice(0, 10) : '—', i.transcript ? i.transcript.slice(0, 80) : '—',
        i.quote ? '“' + i.quote.slice(0, 80) + '”' : '—', i.issue_type_id ? i.issue_type_id + ' · ' + i.severity : '—',
        action('Open', () => open(i.id))])));
  };
  filter.onchange = () => render().catch(error => tell(error.message));
  panel.append(filter, holder, el('small', 'Originals are immutable; checksums identify the stored bytes. Feedback is unverified.'));
  await render();
}

async function benchmarkView() {
  const data = await load('benchmarks');
  if (data.status !== 'measured') { panel.append(el('p', 'No measured benchmark runs are available.')); return; }
  const m = ['issue_type_macro_f1', 'severity_weighted_f1', 'actionable_f1', 'classification_score', 'lead_score', 'primary_score'];
  panel.append(table(['Run', 'Issue macro-F1', 'Severity wF1', 'Actionable F1', 'Classification', 'Lead score', 'Primary', 'Scored'],
    data.runs.map(r => [r.title, ...m.slice(0, 4).map(k => pct(r.metrics[k])), r.primary_comparable ? pct(r.metrics.lead_score) : 'n/a',
      r.primary_comparable ? pct(r.metrics.primary_score) : 'n/a', String(r.n_scored)])));
  for (const r of data.runs) panel.append(el('p', r.title + ': ' + r.note + ' Source: ' + r.source + '.'));
  panel.append(el('small', data.note + ' Primary = 0.6 × classification + 0.4 × lead score.'));
}

async function submissionView() {
  const data = await load('submission/manifest');
  if (data.status !== 'available') { panel.append(el('p', 'No submission package has been generated.')); return; }
  const banner = el('h3', data.ready ? 'Package passes all checks' : 'Package needs attention');
  banner.className = data.ready ? '' : 'sev-critical';
  panel.append(banner, el('p', data.file + ' · ' + (data.bytes / 1024).toFixed(0) + ' KB · ' + data.entries + ' files'),
    table(['Check', 'Result', 'Detail'], data.checks.map(c => [c.check, c.ok ? 'Pass' : 'Fail', c.detail == null ? '' : Array.isArray(c.detail) ? c.detail.join(', ') : String(c.detail)])));
  const downloads = el('p');
  [['zip', 'Submission ZIP'], ['predictions', 'R5_predictions.csv'], ['flags', 'R5_emerging_flags.csv'], ['command', 'detector_cmd.txt']].forEach(([key, label]) =>
    downloads.append(action('Download ' + label, async () => {
      const response = await api('evaluation/download/' + key);
      const url = URL.createObjectURL(await response.blob()); const link = el('a'); link.href = url;
      link.download = key === 'zip' ? data.file : label; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    })));
  const tree = el('details'); tree.append(el('summary', 'Package contents'), el('pre', data.tree.join('\n')));
  panel.append(downloads, tree);
}

const metadataBox = el('section'); metadataBox.className = 'metadata-box'; metadataBox.hidden = true;
document.getElementById('original').after(metadataBox);
const metadataOpen = open;
open = async id => {
  await metadataOpen(id);
  const m = current.metadata;
  metadataBox.replaceChildren(); metadataBox.hidden = !m;
  if (!m) return;
  const list = el('dl');
  const store = m.store.store_id ? [m.store.store_id, m.store.name, m.store.city, m.store.format, m.store.size_sqft && m.store.size_sqft + ' sq ft'].filter(Boolean).join(' · ') : 'Not identified (' + m.store.selection + ')';
  for (const [k, v] of [['Feedback ID', m.feedback_id], ['Channel', m.channel_id], ['Received (IST)', m.created_at_ist], ['Week starting', m.week_start_ist + ' · ' + m.day_of_week],
    ['Mode', m.execution_mode], ['Source', m.intake_source], ['Store', store], ['Region', m.reporting_region || m.store.region || '—'], ['Rating', m.rating ?? 'Not applicable'],
    ['Declared language', m.declared_language || 'Not declared'], ['Script', m.text.scripts.map(s => s.script + ' ' + Math.round(s.share * 100) + '%').join(', ') || '—'],
    ['Length', m.text.words + ' words · ' + m.text.characters + ' characters'], ['Evidence', m.evidence.map(e => e.kind + ' ' + e.sha256.slice(0, 12)).join(', ') || 'Text only'],
    ['Record version', m.record_version + ' · ' + m.processing_status]]) { list.append(el('dt', k), el('dd', String(v))); }
  const details = el('details'); details.append(el('summary', 'Record metadata'), list, el('small', m.note));
  metadataBox.append(details);
};
})();
