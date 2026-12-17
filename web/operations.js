// Local operations panels. Evidence is always inserted as text, never markup.
const extraStyle=document.createElement('style');extraStyle.textContent=`
.ops-tabs button.active{background:#2868df;color:white}.ops-panel{margin:20px 0}.ops-panel table{border-collapse:collapse;width:100%}.ops-panel td,.ops-panel th{text-align:left;padding:12px;border-bottom:1px solid var(--line)}.ops-panel .bar{height:5px;background:var(--blue);margin-top:6px}.ops-panel h3{margin-top:28px}.ops-panel textarea{min-height:80px}.ops-panel .tools{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.ops-panel .tools input,.ops-panel .tools select{width:180px;margin:0}.ops-panel button{margin:4px}.ops-panel .empty{padding:24px 0;color:var(--muted)}.ops-panel .notice{padding:12px;border-left:3px solid var(--blue);background:var(--bg)}@media print{header,nav,button,#login,#metrics,.layout,#message,.ops-tabs{display:none!important}body{--bg:white;--panel:white;--text:black;--muted:#444;--line:#ddd}main{margin:0;padding:0}.ops-panel{border:0}.ops-panel .tools{display:none}}`;
document.head.append(extraStyle);
const tabs=document.createElement('nav');tabs.className='ops-tabs';
const panel=document.createElement('section');panel.className='ops-panel';panel.hidden=true;
$('metrics').after(tabs,panel);
const views=['Overview','Emerging issues','Review queue','Department Portal','Store directory','Evaluation Centre','Incidents','Duplicate reports','Store analytics','Regional report','Data import','Processing jobs','Settings'];
let selectedView='Overview';
function el(tag,text){let n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n}
function action(text,fn){let b=el('button',text);b.onclick=()=>Promise.resolve().then(fn).catch(e=>tell(e.message));return b}
function empty(text){panel.append(el('p',text))}
function table(headers,rows){let t=el('table'),head=el('tr');headers.forEach(h=>head.append(el('th',h)));t.append(head);rows.forEach(row=>{let tr=el('tr');row.forEach(value=>{let td=el('td');value instanceof Node?td.append(value):td.textContent=value;tr.append(td)});t.append(tr)});return t}
function select(options){let s=el('select');for(let [value,label] of options){let o=el('option',label);o.value=value;s.append(o)}return s}
async function show(view){selectedView=view;tabs.querySelectorAll('button').forEach(b=>b.classList.toggle('active',b.textContent===view));panel.replaceChildren();panel.hidden=view==='Overview';document.querySelector('.layout').hidden=view!=='Overview';if(view==='Overview')return;panel.append(el('h2',view));
if(view==='Review queue')await reviewQueue();
if(view==='Department Portal'){
  const mount=el('div');
  panel.append(mount);
  await window.renderDepartmentPortal(mount,api);
}
if(view==='Store directory')await storeDirectory();
if(view==='Evaluation Centre')await evaluationCentre();
if(view==='Emerging issues')await emergingIssues();
if(view==='Incidents')await incidentList();
if(view==='Duplicate reports')await duplicateReports();
if(view==='Store analytics')await storeAnalytics();
if(view==='Regional report')await regionReport();
if(view==='Data import')importView();
if(view==='Processing jobs')await processing();
if(view==='Settings')await settings();
}
views.forEach(view=>tabs.append(action(view,()=>show(view))));
async function emergingIssues() {
  const tools = el('div');
  tools.className = 'tools';
  const week = el('input');
  week.type = 'date';
  week.setAttribute('aria-label', 'Week starting Monday UTC');
  const results = el('div');
  const status = el('p');
  status.setAttribute('role', 'status');
  let request = 0;
  async function render() {
    const sequence = ++request;
    status.textContent = 'Checking weekly signals…';
    try {
      const query = week.value ? '?' + new URLSearchParams({week:week.value}) : '';
      const report = await (await api('emerging-issues' + query)).json();
      if (sequence !== request || !results.isConnected) return;
      week.value = report.week;
      status.textContent = report.eligible_stores + ' stores with baseline coverage · ' +
        report.flags.length + ' shown of ' + report.candidate_count + ' signals';
      results.replaceChildren();
      if (!report.flags.length) {
        results.append(el('p', report.eligible_stores ?
          'No issue met the local screening threshold this week.' :
          'No stores have enough visible weekly history for comparison.'));
      }
      const patterns = {multi_region:'Multiple visible regions', regional:'Shared regional rise',
                        store:'Store-level signal', limited_peers:'Limited peer coverage'};
      for (const flag of report.flags) {
        const card = el('article');
        card.append(el('h3', flag.issue_type_id + ' · ' + flag.store_id + ' / ' + flag.region),
          el('p', flag.observed + ' observed · ' + flag.expected.toFixed(2) + ' expected from ' +
            flag.baseline_weeks + ' weeks · ' + (flag.basis === 'footfall' ? 'Footfall' : 'Feedback-volume proxy')),
          el('p', patterns[flag.pattern] + ' · ' + flag.rising_peers + ' of ' +
            flag.peer_stores + ' comparable regional peers also rose'));
        for (const evidence of flag.evidence) {
          const quote = el('blockquote', evidence.quote);
          card.append(quote, action('Open supporting complaint', () => open(evidence.complaint_id)));
        }
        results.append(card);
      }
    } catch (error) {
      if (sequence === request && results.isConnected) {
        results.replaceChildren();
        status.textContent = error.message;
      }
    }
  }
  tools.append(week, action('Check week', render));
  panel.append(el('p','Provisional weekly screening. Each signal links at least two original complaints for review.'),
               tools, status, results);
  if (localIdentity?.role === 'admin') {
    const details = el('details');
    details.append(el('summary', 'Record measured store footfall'));
    const inputs = {};
    for (const [key,label,type] of [['region','Region','text'],['store_id','Store ID','text'],
      ['visits','Measured visits','number'],['available_at','Source availability time in UTC','datetime-local']]) {
      const field = el('label',label);
      const input = el('input');
      input.type = type;
      inputs[key] = input;
      field.append(input);
      details.append(field);
    }
    details.append(action('Save footfall for selected week', async () => {
      if (!week.value || Object.values(inputs).some(input => !input.value.trim())) throw Error('Complete all footfall fields.');
      await api('emerging-issues/footfall', {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({week:week.value,region:inputs.region.value.trim(),store_id:inputs.store_id.value.trim(),
          visits:Number(inputs.visits.value),available_at:inputs.available_at.value+'Z'})
      });
      await render();
    }));
    panel.append(details);
  }
  await render();
}
async function reviewQueue(){let tools=el('div');tools.className='tools';let query=el('input');query.placeholder='Search original text';query.setAttribute('aria-label','Search original text');let mode=select([['pending','Awaiting review'],['critical','Critical, human reviewed'],['','All complaints']]);mode.setAttribute('aria-label','Review filter');let channel=select([['','All channels'],['online','Online reviews'],['in_app','In-app feedback'],['staff','Staff notes'],['call_centre','Call Centre']]);channel.setAttribute('aria-label','Feedback channel');tools.append(query,mode,channel);let list=el('div');let offset=0;
async function run(){let r=await(await api('search?'+new URLSearchParams({q:query.value,review:mode.value,channel:channel.value,offset,limit:50}))).json();list.replaceChildren(el('p',`${r.total} matching records · showing ${r.items.length} from ${offset+1}`));for(let row of r.items){let a=el('article');a.append(el('small',row.payload.store_id+' · '+row.status),el('p',row.payload.text),action('Review original evidence',()=>open(row.id)));list.append(a)}list.append(action('Previous',()=>{offset=Math.max(0,offset-50);return run()}),action('Next',()=>{if(offset+50<r.total)offset+=50;return run()}))}
tools.append(action('Search',()=>{offset=0;return run()}));panel.append(tools,list);await run()}
async function incidentList(){let rows=await(await api('incidents')).json();empty('Incidents are created by a human from original evidence. AI detection is unavailable.');if(!rows.length)empty('No incidents yet. Open a complaint and choose Create incident.');else panel.append(table(['Incident','Department','State',''],rows.map(r=>[r.title,r.department,r.state,action('Manage',()=>manageIncident(r.id))])))}
async function manageIncident(id){let r=await(await api('incidents/'+id)).json();panel.replaceChildren(el('h2',r.title));panel.append(action('View supporting complaint',()=>open(r.complaint_id)),el('p',`Current state: ${r.state} · version ${r.version}`));let states=['DETECTED','ASSIGNED','ACKNOWLEDGED','INVESTIGATING','ACTION_TAKEN','VERIFIED','RESOLVED','DISMISSED'];let state=select(states.map(s=>[s,s])),dept=select(['Store Ops','HR','Supply Chain','Merchandising','Digital'].map(s=>[s,s]));state.value=r.state;dept.value=r.department;let note=el('textarea');note.placeholder='Required justification for status or ownership change';note.setAttribute('aria-label','Change justification');panel.append(el('label','Next state'),state,el('label','Accountable department'),dept,note,action('Save incident change',async()=>{if(!note.value.trim())throw Error('Add a justification');await api('incidents/'+id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({version:r.version,state:state.value,department:dept.value,note:note.value})});tell('Incident change audited');await manageIncident(id)}),el('h3','History'),table(['State','Department','Justification'],r.history.map(e=>[e.state,e.department,e.note])))}
async function storeAnalytics(){let r=await(await api('operations/analytics')).json();empty(r.basis);for(let [key,title] of [['stores','Complaints by store'],['regions','Complaints by region'],['channels','Channels'],['languages','Declared language'],['severity','Reviewed severity'],['departments','Reviewed department'],['weeks','Weekly intake'],['incident_states','Incident lifecycle']]){panel.append(el('h3',title));let entries=Object.entries(r[key]);if(!entries.length){empty('No records available');continue}let max=Math.max(...entries.map(e=>e[1]));let rows=entries.sort((a,b)=>b[1]-a[1]).map(([name,count])=>{let label=el('div',name),bar=el('div');bar.className='bar';bar.style.width=(count/max*100)+'%';label.append(bar);return [label,count]});panel.append(table(['Group','Records'],rows))}}
async function regionReport(){let a=await(await api('operations/analytics')).json();let region=select(Object.keys(a.regions).map(s=>[s,s]));if(!Object.keys(a.regions).length){empty('No regional records available. Reports are generated from actual local intake.');return}let tools=el('div');tools.className='tools';let out=el('div');let from=el('input'),to=el('input');from.type=to.type='date';from.setAttribute('aria-label','From date UTC');to.setAttribute('aria-label','Through date UTC');tools.append(el('label','Region'),region,el('label','From UTC'),from,el('label','Through UTC'),to);panel.append(tools,out);async function render(){let query=new URLSearchParams({region:region.value,from_date:from.value,to_date:to.value});let r=await(await api('reports/regional?'+query)).json();out.replaceChildren(el('h3',region.value+' · evidence brief'),el('p',`${r.total} complaints · ${r.reviewed} human reviewed · ${r.incidents} linked incidents`),el('p','No issue ranking or AI recommendations are generated without an approved taxonomy and model. Receipt time determines this report period.'));for(let row of r.evidence){let a=el('article');a.append(el('small',row.store+' · '+row.id),el('p',row.text),el('small',row.severity?'Human reviewed: '+row.severity+' · '+row.department:'Awaiting review'));out.append(a)}if(r.total>r.evidence.length)out.append(el('p',`Showing the latest ${r.evidence.length} evidence records.`))}tools.append(action('Generate',render),action('Print / Save PDF',()=>window.print()));
if(localIdentity?.role!=='viewer'&&!localIdentity?.stores.length)tools.append(action('Queue cloud summary',async()=>{
  if(!from.value||!to.value)throw Error('Select the first and last UTC dates');
  let result=await(await api('reports/regional/publications',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({region:region.value,period_start:from.value,period_end:to.value})})).json();
  tell('Regional summary queued with '+result.summary.total+' complaints. View delivery status in Processing jobs.');
}));await render()}
function importView(){
  const [workspace, organizer] = ['Workspace CSV','Official RT-05 feedback.csv'];
  const format = select([['csv',workspace],['organizer',organizer]]);
  format.setAttribute('aria-label','CSV format');
  const guidance = el('p');
  function updateGuidance(){
    guidance.textContent = format.value === 'organizer'
      ? 'Offline administrator import. Preserves official feedback IDs, IST timestamps, and missing store IDs or ratings. Maximum 50,000 rows / 20 MiB.'
      : 'Upload UTF-8 CSV with text, store_id, region, channel and optional language. Channels: online, in_app, staff, call_centre. Maximum 1,000 rows / 2 MiB.';
  }
  format.addEventListener('change',updateGuidance);
  updateGuidance();
  const file=el('input');
  file.type='file';
  file.accept='.csv,text/csv';
  file.setAttribute('aria-label','CSV to import');
  panel.append(format,guidance,file,action('Validate and import',async()=>{
    if(!file.files[0])throw Error('Choose a CSV');
    const body=new FormData();
    body.append('file',file.files[0]);
    const r=await(await api('import/'+format.value,{method:'POST',body})).json();
    tell(r.inserted === undefined
      ? r.rows+' rows accepted. File SHA-256: '+r.sha256
      : r.inserted+' imported · '+r.existing+' already present. File SHA-256: '+r.sha256);
    await load();
  }));
}
async function processing(){let jobs=await(await api('jobs')).json();empty('Analysis requires a verified local model and the official taxonomy. Transcription and delivery have separate provider settings.');panel.append(table(['Job','State','Reason'],jobs.map(r=>[r.kind,r.status,r.error||''])));let sync=await(await api('sync')).json();panel.append(el('h3','Synchronization outbox'),el('p',sync.reason),table(['Complaint','Version','State'],sync.outbox.map(r=>[r.complaint_id,r.version,r.status])))}
async function settings(){
  const integration=await(await api('system/integrations')).json();
  const status = ready => ready ? 'Configured' : integration.mode === 'offline' ? 'Offline' : 'Awaiting configuration';
  panel.append(el('h3','Execution mode'),el('p',integration.mode === 'offline' ? 'Offline · SQLite and local evidence' : 'Online · configured providers'),
    table(['Service','Status'],[
      [integration.analysis_provider,integration.analysis_configured ? 'Configured' : integration.analysis_reason],
      ['Groq transcription',status(integration.groq_configured)],
      ['Supabase delivery',status(integration.supabase_delivery_configured)],
      ['Google Drive and Sheets',status(integration.google_delivery_configured)],
      ['Realtime',integration.realtime_status],
    ]),
    el('h3','Your access'),el('p',localIdentity.id+' · '+localIdentity.role+' · role, store and region scopes apply.'),
    el('h3','Backup and recovery'),el('p','The local backup script captures SQLite and checksum-verified files. Restores use a separate directory.'),
  );
}
// Add human incident creation and authenticated audio playback to the evidence viewer.
const incidentButton=action('Create incident from this evidence',()=>{let box=$('incident-create');box.hidden=!box.hidden});
const incidentBox=el('div');incidentBox.id='incident-create';incidentBox.hidden=true;let title=el('input');title.placeholder='Incident title';title.setAttribute('aria-label','Incident title');let department=select(['Store Ops','HR','Supply Chain','Merchandising','Digital'].map(s=>[s,s]));department.setAttribute('aria-label','Incident department');let reason=el('textarea');reason.placeholder='Why this evidence warrants an incident';reason.setAttribute('aria-label','Incident justification');incidentBox.append(title,department,reason,action('Create accountable incident',async()=>{if(!title.value.trim()||!reason.value.trim())throw Error('Add an incident title and justification');await api('incidents',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({complaint_id:current.id,title:title.value,department:department.value,note:reason.value})});incidentBox.hidden=true;title.value=reason.value='';$('detail').close();tell('Incident created with original evidence linked');await show('Incidents')}));
$('original').after(incidentButton,incidentBox);let player=el('audio');player.controls=true;player.hidden=true;$('upload').after(action('Play preserved audio',async()=>{let r=await api('complaints/'+current.id+'/media'),blob=await r.blob();if(player.dataset.url)URL.revokeObjectURL(player.dataset.url);player.dataset.url=URL.createObjectURL(blob);player.src=player.dataset.url;player.hidden=false;await player.play()}),player);
const originalOpen=open;open=async id=>{incidentBox.hidden=true;player.pause();player.hidden=true;await originalOpen(id)};

// Local exports and privacy preview are available without any provider credentials.
async function downloadReport(extension){let response=await api('reports/complaints.'+extension);let blob=await response.blob();let url=URL.createObjectURL(blob),link=el('a');link.href=url;link.download='trugvox-complaints.'+extension;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);tell('Downloaded '+extension.toUpperCase()+' report with pattern redaction enabled. Review it before sharing.')}
$('export').after(action('Export XLSX',()=>downloadReport('xlsx')),action('Export PDF',()=>downloadReport('pdf')));
let privacyBox=el('div');privacyBox.hidden=true;let privacyText=el('pre');privacyBox.append(el('h3','Redacted preview'),privacyText);
$('original').after(action('Preview PII redaction',async()=>{let r=await(await api('complaints/'+current.id+'/privacy')).json();privacyText.textContent=r.text+'\n\n'+r.limitation;privacyBox.hidden=false}),privacyBox);
const privacyOpen=open;open=async id=>{privacyBox.hidden=true;await privacyOpen(id)};

let localIdentity=null;
async function refreshIdentity(){localIdentity=await(await api('me')).json();let label=$('access-label');if(!label){label=el('p');label.id='access-label';$('metrics').before(label)}label.textContent=`Signed in as ${localIdentity.id} · ${localIdentity.role} · Regions: ${localIdentity.regions.join(', ')||'all'} · Stores: ${localIdentity.stores.join(', ')||'all'} · HR: ${localIdentity.hr_access?'authorized':'restricted'}`;let readonly=localIdentity.role==='viewer';for(let form of [$('intake'),$('review')])for(let control of form.querySelectorAll('input,textarea,select,button'))control.disabled=readonly;$('upload').disabled=readonly;incidentButton.disabled=readonly;for(let form of [$('review'),$('intake')]){let dept=form.elements.department;if(dept)for(let option of dept.options)option.disabled=option.value==='HR'&&!localIdentity.hr_access}}
const baseUnlock=$('connect').onclick;$('connect').onclick=async()=>{await baseUnlock();if(!$('workspace').hidden)try{await refreshIdentity()}catch(e){tell(e.message)}};
const legacyProcessing=processing;processing=async()=>{await legacyProcessing();let delivery=await(await api('delivery')).json();panel.append(el('h3','Delivery worker'),el('p',delivery.reason),table(['Version','State','Attempts','Next retry',''],delivery.events.map(r=>[r.version,r.status,r.attempts,r.status==='PENDING'&&r.next_attempt?new Date(r.next_attempt*1000).toLocaleString():'—',r.status==='FAILED'&&localIdentity?.role==='admin'?action('Retry failed delivery',()=>retryEvent(r.id)):r.status==='CONFLICT'&&localIdentity?.role==='admin'?action('Review conflict',()=>reviewDeliveryConflict(r.id)):el('span',r.status==='CONFLICT'?'Held for reconciliation':'')])))};
async function retryEvent(id){let note=el('textarea');note.setAttribute('aria-label','Retry justification');note.placeholder='Required retry justification';let box=el('div');box.append(note,action('Confirm retry',async()=>{if(!note.value.trim())throw Error('Add a retry justification');await api('delivery/'+id+'/retry',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({note:note.value})});tell('Retry queued; delivery runs only when online sync is configured');await show('Processing jobs')}));panel.append(box);note.focus()}
async function reviewDeliveryConflict(id) {
  const path = 'delivery/' + id + '/conflict';
  const conflict = await (await api(path)).json();
  const previous = panel.querySelector('.delivery-conflict');
  if (previous) previous.remove();
  const box = el('section');
  box.className = 'delivery-conflict';
  box.append(el('h3', 'Delivery conflict'));
  const note = el('textarea');
  note.setAttribute('aria-label', 'Resolution justification');
  note.placeholder = 'Explain the resolution';
  async function resolve(decision) {
    if (!note.value.trim()) throw Error('Add a resolution justification');
    const result = await (await api(path, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action: decision, note: note.value, decision_id: conflict.decision_id,
                            local_head: conflict.local_head, remote_version: conflict.remote?.version})
    })).json();
    tell(result.status === 'SUPERSEDED' ? 'Cloud version kept. Local evidence is available.' : 'Delivery queued for retry.');
    await show('Processing jobs');
  }
  if (conflict.kind === 'supabase_version') {
    const local = el('details');
    local.append(el('summary', 'Queued local version ' + conflict.local_version), el('pre', JSON.stringify(conflict.local, null, 2)));
    const remote = el('details');
    remote.append(el('summary', 'Current cloud version ' + conflict.remote.version), el('pre', JSON.stringify(conflict.remote, null, 2)));
    box.append(local, remote, el('p', 'Keeping the cloud version retires the queued versions through local version ' + conflict.local_head + '. Local evidence stays available.'), note,
               action('Keep cloud version', () => resolve('keep_cloud')));
    if (conflict.can_retry_local) box.append(action('Retry against reviewed cloud version', () => resolve('retry_local')));
  } else {
    box.append(el('p', 'Check and correct the provider destination or record before retrying. Delivery checks for conflicts again.'), note,
               action('Retry after provider repair', () => resolve('retry_provider')));
  }
  panel.append(box);
  note.focus();
}

const cloudActivity = el('section');
cloudActivity.hidden = true;
cloudActivity.setAttribute('aria-label', 'Cloud activity');
function mountCloudActivity() {
  const workspace = $('workspace');
  if (workspace && !cloudActivity.isConnected) workspace.append(cloudActivity);
}
async function updateCloudActivity() {
  if (!token || $('workspace').hidden) {
    cloudActivity.replaceChildren();
    cloudActivity.hidden = true;
    return;
  }
  const activeToken = token;
  try {
    const state = await (await api('cloud/activity')).json();
    if (activeToken !== token) return;
    mountCloudActivity();
    cloudActivity.replaceChildren(el('h2', 'Cloud activity'));
    const status = {offline: 'Cloud Realtime is off', connecting: 'Connecting to Supabase',
                    connected: 'Connected to Supabase', reconnecting: 'Reconnecting to Supabase'};
    cloudActivity.append(el('p', status[state.status] || 'Cloud status unavailable'));
    if (state.activity.length) {
      const rows = state.activity.map(item => [
        item.resource.replaceAll('_', ' '), new Date(item.created_at).toLocaleString()
      ]);
      cloudActivity.append(table(['Activity', 'Received'], rows));
    } else if (state.status === 'connected') {
      cloudActivity.append(el('p', 'No recent cloud activity in your scope.'));
    }
    cloudActivity.hidden = false;
  } catch {
    if (activeToken !== token) return;
    cloudActivity.replaceChildren();
    cloudActivity.hidden = true;
  }
}
setInterval(updateCloudActivity, 5000);

const existingWorkspaceProcessing = processing;
async function reviewIncidentWrite(eventId) {
  const path = 'delivery/workspace/' + eventId + '/conflict';
  const review = await (await api(path)).json();
  panel.querySelector('.incident-write-conflict')?.remove();
  const section = el('section');
  section.className = 'incident-write-conflict';
  const note = el('textarea');
  note.setAttribute('aria-label', 'Incident resolution justification');
  note.placeholder = 'Explain which version should be kept';
  const state = el('p');
  state.setAttribute('role', 'status');
  const local = el('details');
  local.open = true;
  local.append(el('summary', 'Local version ' + review.local.version),
    el('p', review.local.title + ' · ' + review.local.state + ' · ' + (review.local.department || 'Unassigned')));
  const cloud = el('details');
  cloud.open = true;
  cloud.append(el('summary', 'Supabase version ' + review.remote.version),
    el('p', review.remote.title + ' · ' + review.remote.state + ' · ' + (review.remote.department || 'Unassigned')));
  for (const entry of review.remote.history || []) {
    cloud.append(el('p', entry.state + ' · ' + entry.note));
  }
  async function decide(choice) {
    if (!note.value.trim()) { state.textContent = 'Enter a justification.'; return; }
    for (const button of section.querySelectorAll('button')) button.disabled = true;
    try {
      await api(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: choice, review_token: review.review_token, note: note.value})});
      tell(choice === 'keep_cloud' ? 'Cloud version kept. Local incident history is preserved.' : 'Reviewed local state queued for Supabase.');
      await show('Processing jobs');
    } catch (error) {
      state.textContent = error.message;
      for (const button of section.querySelectorAll('button')) button.disabled = false;
    }
  }
  section.append(el('h3', 'Reconcile incident'), local, cloud,
    el('p', 'Keeping the cloud version retires queued local edits. Publishing the local state appends a resolution entry to the cloud history.'),
    note, state, action('Keep cloud version', () => decide('keep_cloud')),
    action('Queue local state', () => decide('publish_local')),
    action('Reload versions', () => reviewIncidentWrite(eventId)));
  panel.append(section);
  note.focus();
}
processing = async () => {
  await existingWorkspaceProcessing();
  const workspace = await (await api('delivery/workspace')).json();
  panel.append(el('h3','Supabase workspace writes'),
    el('p',workspace.enabled?'Incidents, predictions and report summaries are queued for Supabase.':'Supabase delivery is offline. Workspace changes are saved in the local queue.'),
    table(['Record','State','Attempts','Details','Action'], workspace.events.map(item=>[
      item.kind,item.state,item.attempts,item.error||'',
      item.kind==='incident' && item.state==='CONFLICT' && localIdentity?.role==='admin'
        ? action('Reconcile incident',()=>reviewIncidentWrite(item.id)) : ''
    ])));
};

async function storeDirectory() {
  const stores = await (await api('store-directory')).json();
  if (!stores.length) { empty('No official store directory is configured.'); return; }
  panel.append(table(['ID','Store','City','State','Region','Format','Area (sq ft)','Weekly footfall','Opening date'],
    stores.map(row => [row.id,row.name,row.city,row.state,row.region,row.format,row.size_sqft,row.avg_weekly_footfall,row.opened_date]
      .map(value => value ?? ''))));
}

async function evaluationCentre() {
  const report = await (await api('evaluation')).json();
  if (report.status === 'measured') {
    const data = report.metrics;
    const fields = [
      ['Primary score', data.primary_score], ['Classification', data.classification_score],
      ['Issue macro-F1', data.issue_type_macro_f1 ?? data.issue_macro_f1],
      ['Severity weighted-F1', data.severity_weighted_f1], ['Actionable F1', data.actionable_f1],
      ['Lead score', data.lead_score], ['Average flags per week', data.avg_flags_per_week],
      ['Flood factor', data.flood_factor], ['Flag precision', data.flag_precision],
      ['Valid evidence flags', data.n_flags_valid], ['Rejected evidence flags', data.n_flags_rejected],
      ['Sample week runtime (seconds)', report.seconds],
      ...(report.weekly_runtime?.weeks ? [['Slowest week runtime, all ' + report.weekly_runtime.weeks + ' weeks (seconds, limit 600)', report.weekly_runtime.max_seconds],
        ['Mean week runtime (seconds)', report.weekly_runtime.mean_seconds]] : []),
      ['Actionable precision', data.precision_statement?.escalated_truly_actionable],
      ['High / critical actionable precision', data.precision_statement?.escalated_high_or_critical_truly_actionable],
    ];
    panel.append(el('p',report.split),table(['Metric','Value'],fields.filter(([,value]) => value != null)));
    if (data.incidents?.length) {
      panel.append(table(['Incident','Lead weeks','Score'],data.incidents.map(item => [item.incident_id,item.lead_weeks,item.incident_score])));
    }
  } else empty('The official evaluator has no result configured for this workspace.');
  const downloads = el('div');
  downloads.className = 'tools';
  for (const [key, label, name] of [
    ['predictions','Predictions CSV','R5_predictions.csv'], ['flags','Emerging flags CSV','R5_emerging_flags.csv'],
    ['command','Detector command','detector_cmd.txt'], ['score','Evaluator JSON','score.json'], ['zip','Submission ZIP','TRUGVOX_R5.zip'],
  ]) downloads.append(action(label, async () => {
    const result = await api('evaluation/download/' + key);
    const url = URL.createObjectURL(await result.blob());
    const link = el('a');
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }));
  panel.append(downloads);
  const brief = el('div');
  brief.className = 'tools';
  const week = el('input');
  week.type = 'date';
  week.setAttribute('aria-label','Brief week start');
  const region = select(['North','South','East','West','Central'].map(name => [name,name]));
  region.setAttribute('aria-label','Brief region');
  brief.append(week,region,action('Download regional brief',async()=>{
    if (!week.value) throw Error('Select a Monday from the organizer calendar.');
    const response = await api('evaluation/brief?' + new URLSearchParams({week:week.value,region:region.value}));
    const url = URL.createObjectURL(await response.blob());
    const link = el('a');
    link.href = url;
    link.download = 'regional-brief-' + week.value + '-' + region.value + '.html';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }));
  panel.append(el('h3','Weekly regional briefs'),brief);
  const calculator = el('div');
  calculator.className = 'tools';
  const controls = ['Issue macro-F1','Severity weighted-F1','Actionable F1','Final lead score'].map(label => {
    const field = el('label',label + ' (%)');
    const input = el('input');
    input.type='number'; input.min='0'; input.max='100'; input.step='0.01'; input.value='0';
    field.append(input);
    calculator.append(field);
    return input;
  });
  const output = el('p');
  const compute = () => {
    if (controls.some(input => !input.validity.valid)) { output.textContent='Enter percentages from 0 to 100.'; return; }
    const [issue,severity,actionable,lead] = controls.map(input => Number(input.value));
    const classification = .5*issue + .25*severity + .25*actionable;
    output.textContent = 'Classification ' + classification.toFixed(2) + '% · Primary score ' + (.6*classification + .4*lead).toFixed(2) + '%';
  };
  for (const input of controls) input.addEventListener('input',compute);
  compute();
  panel.append(el('h3','Hypothetical score calculator'),calculator,output);
}

async function duplicateReports() {
  const until = el('input');
  until.type = 'date';
  until.setAttribute('aria-label','Last date to compare');
  const days = select([[30,'30 days'],[60,'60 days'],[90,'90 days']]);
  days.setAttribute('aria-label','Comparison period');
  const results = el('div');
  const controls = el('div');
  controls.className = 'tools';
  let generation = 0;
  const channels = {online:'Online review',in_app:'In-app feedback',staff:'Staff notes',call_centre:'Call Centre'};
  async function refresh() {
    const current = ++generation;
    const params = new URLSearchParams({days:days.value});
    if (until.value) params.set('until',until.value);
    const response = await (await api('duplicates?'+params)).json();
    if (generation !== current || !results.isConnected) return;
    results.replaceChildren();
    if (!response.pairs.length) results.append(el('p','No cross-channel matches in this period.'));
    if (response.truncated) results.append(el('p','Results are limited. Choose a shorter comparison period.'));
    for (const pair of response.pairs) {
      const card = el('article');
      card.append(el('h3',pair.store_id+' · '+pair.region),
        el('p',({PENDING:'Needs review',LINKED:'Linked by reviewer',DISMISSED:'Dismissed by reviewer'})[pair.state]+(pair.match?' · '+(pair.match==='exact'?'Identical text':'Similar text '+Math.round(pair.similarity*100)+'%'):'')));
      for (const member of [pair.first,pair.second]) {
        card.append(action(channels[member.channel]+' · '+new Date(member.created*1000).toLocaleDateString('en-IN',
          {timeZone:'Asia/Kolkata'}),()=>open(member.id)));
      }
      if (pair.note) card.append(el('p',pair.note));
      if (localIdentity.role !== 'viewer') {
        const note = el('textarea');
        note.setAttribute('aria-label','Duplicate review note');
        note.placeholder = 'Explain the decision';
        note.maxLength = 2000;
        async function decide(state) {
          if (!note.value.trim()) throw Error('Enter a decision note.');
          await api('duplicates/decision',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
            first:pair.first.id,second:pair.second.id,state,version:pair.version,note:note.value,
          })});
          tell('Duplicate review saved.');
          await refresh();
        }
        card.append(note,action('Link reports',()=>decide('LINKED')),action('Dismiss match',()=>decide('DISMISSED')));
      }
      results.append(card);
    }
  }
  controls.append(until,days,action('Compare reports',refresh));
  panel.append(controls,results);
  await refresh();
}
