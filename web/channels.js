// Standalone online reviews and three sections of internal feedback.
const channels={
 'Online reviews':{path:'/intake/online',channel:'online',description:'Preserve the customer’s original review and turn it into a traceable operational report.',label:'Original customer review',hint:'Paste the review exactly as received, in its original language.',tips:['Keep the original wording and spelling.','Select the store the review refers to.','Separate quoted feedback from interpretation.']},
 'In-app reviews':{path:'/intake/in-app',channel:'in_app',description:'Capture in-app comments with the context needed for operational follow-up.',label:'Original in-app comment',hint:'Enter the original comment, including the described step or experience.',tips:['Preserve the original in-app comment.','Retain the described app interaction.','Avoid unnecessary customer identifiers.']},
 'Staff notes':{path:'/intake/staff',channel:'staff',description:'Give shift observations a clear evidence trail and an accountable next step.',label:'Original staff shift note',hint:'Record the staff observation: what happened, where and when.',tips:['Distinguish observations from assumptions.','Preserve timing and location details.','Mark confidential HR evidence before submitting.']},
 'Audio transcripts':{path:'/intake/call-centre',channel:'call_centre',description:'Submit a call transcript or an original recording for transcription.',label:'Original call transcript',hint:'Paste the call transcript in the original language.',tips:['Keep the original language of the call.','Attach an authorized WAV recording if available.','Review the resulting transcript against the original audio.']}
};
const channelStyle=el('link');channelStyle.rel='stylesheet';channelStyle.href='/channels.css';document.head.append(channelStyle);
const channelLayout=el('div');channelLayout.className='channel-layout';channelLayout.hidden=true;intakeSection.before(channelLayout);channelLayout.append(intakeSection);const channelAside=el('aside');channelAside.className='channel-aside';channelLayout.append(channelAside);

const customerLinks = el('nav');
customerLinks.setAttribute('aria-label', 'Customer submission portals');
for (const [label, path] of [
  ['Online review portal', '/feedback/online'], ['In-app feedback portal', '/feedback/in-app'],
  ['Staff Notes portal', '/feedback/staff'], ['Call Centre portal', '/feedback/call-centre']
]) {
  const link = el('a', label);
  link.href = path;
  customerLinks.append(link);
}
channelLayout.before(customerLinks);
customerLinks.className = 'customer-portal-links';
customerLinks.hidden = true;

const internalPath = '/intake/internal';
const internalTabs = new Map([
  ['In-app reviews', 'in-app'], ['Staff notes', 'staff'], ['Audio transcripts', 'audio']
]);
function channelPath(view) {
  if (!internalTabs.has(view)) return channels[view]?.path;
  const channel = internalTabs.get(view);
  return channel === 'in-app' ? internalPath : internalPath + '?' + new URLSearchParams({channel});
}
function channelAtLocation() {
  if (location.pathname === internalPath) {
    const slug = new URLSearchParams(location.search).get('channel');
    return [...internalTabs].find(([, value]) => value === slug)?.[0] || 'In-app reviews';
  }
  return Object.keys(channels).find(view => channels[view].path === location.pathname);
}
const picker = el('div');
picker.className = 'channel-picker';
picker.append(action('Online reviews', () => show('Online reviews')),
  action('Internal feedback', () => show('In-app reviews')));

const onlineNav = action('Online reviews', () => show('Online reviews'));
onlineNav.dataset.view = 'Online reviews';
onlineNav.title = 'Online reviews';
onlineNav.setAttribute('aria-label', 'Online reviews');
const onlineIcon = outlineIcon(['M3 4h18v13H8l-5 4z','M7 8h10','M7 12h6']);
onlineIcon.classList.add('nav-icon');
onlineNav.prepend(onlineIcon);
onlineNav.disabled = true;
tabs.insertBefore(onlineNav, intakeNav);
intakeNav.dataset.view = 'Internal feedback';
intakeNav.title = 'Internal feedback';
intakeNav.setAttribute('aria-label', 'Internal feedback');
intakeNav.lastChild.textContent = 'Internal feedback';
intakeNav.onclick = () => show('In-app reviews').catch(error => tell(error.message));

const sections = el('nav');
sections.className = 'internal-intake-tabs';
sections.setAttribute('aria-label', 'Internal feedback sections');
for (const view of internalTabs.keys()) {
  const link = el('a', view);
  link.href = channelPath(view);
  link.dataset.channel = view;
  link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    show(view).catch(error => tell(error.message));
  });
  sections.append(link);
}
sections.hidden = true;
const intakeTitle = intakeSection.querySelector('h2');
intakeTitle.before(picker, sections);
const audioLabel=el('label','Original call recording (optional WAV)'),audioFile=el('input');audioLabel.className='audio-intake';audioFile.type='file';audioFile.accept='audio/wav,.wav';audioFile.setAttribute('aria-label','Original call recording');audioLabel.append(audioFile,el('small','Original audio is retained. Online transcription stays pending until configured.'));audioLabel.hidden=true;$('intake').before(audioLabel);

const imageLabel = el('label', 'Staff image evidence (optional JPEG or PNG)');
imageLabel.className = 'audio-intake';
const imageFile = el('input');
imageFile.type = 'file';
imageFile.accept = 'image/jpeg,image/png';
imageLabel.append(imageFile);
imageLabel.hidden = true;
audioLabel.after(imageLabel);

let restoringIdentity = false;
let activeChannel = null;
const drafts = {};
const channelApi = api;
api = async (path, options = {}) => {
  const response = await channelApi(path, options);
  if (path !== 'complaints' || options.method !== 'POST') return response;
  const input = activeChannel === 'Staff notes' ? imageFile : null;
  if (!input?.files[0]) return response;
  const complaint = await response.clone().json();
  const kind = 'image';
  const body = new FormData();
  body.append('file', input.files[0]);
  try {
    await channelApi('complaints/' + complaint.id + '/' + kind, {method:'POST', body});
    input.value = '';
  } catch (error) {
    throw Error('Feedback saved. ' + kind + ' upload failed: ' + error.message + '. Retry the unchanged form.');
  }
  return response;
};

const routeShow = show;
const intakeForm = $('intake');
const draftKeys = new Map();
const intakeMode = fetch('/api/v1/health').then(response => response.json()).then(info => info.mode).catch(() => 'offline');
const submitIntake = intakeForm.onsubmit;
let submittingIntake = false;
intakeForm.onsubmit = async event => {
  event.preventDefault();
  if (!activeChannel || submittingIntake || localIdentity?.role === 'viewer') return;
  submittingIntake = true;
  const button = intakeForm.querySelector('button');
  button.disabled = true;
  try {
    const view = activeChannel;
    const fields = new FormData(intakeForm);
    const call = view === 'Audio transcripts';
    const file = call ? audioFile.files[0] : null;
    const body = JSON.stringify([Object.fromEntries(fields), file && [file.name, file.size, file.lastModified]]);
    const saved = draftKeys.get(view);
    pendingKey = saved?.body === body ? saved.key : crypto.randomUUID();
    draftKeys.set(view, {body, key:pendingKey});
    if (call) {
      fields.delete('channel');
      if (file) fields.set('file', file);
      await api('call-centre', {method:'POST', body:fields, headers:{'Idempotency-Key':pendingKey}});
      draftKeys.delete(view);
      pendingKey = crypto.randomUUID();
      intakeForm.reset();
      audioFile.value = '';
      await load();
      tell(file ? 'Call saved. Transcription queued.' : 'Original call transcript saved.');
    } else {
      await submitIntake.call(intakeForm, event);
    }
    if (draftKeys.get(view)?.key !== pendingKey) {
      draftKeys.delete(view);
      intakeForm.elements.channel.value = channels[view].channel;
    }
  } catch (error) {
    tell(error.message);
  } finally {
    button.disabled = localIdentity?.role === 'viewer';
    submittingIntake = false;
  }
};

show = async (view, options = {}) => {
  if (!token || submittingIntake) return;
  if (activeChannel) drafts[activeChannel] = Object.fromEntries(new FormData(intakeForm));
  const config = channels[view];
  const inside = internalTabs.has(view);
  await routeShow(config ? 'New feedback' : view);
  activeChannel = config ? view : null;
  channelLayout.hidden = !(config || view === 'New feedback');
  picker.hidden = !!config;
  customerLinks.hidden = !(view === 'New feedback' || config);
  sections.hidden = !inside;
  intakeForm.hidden = !config;
  const canUploadAudio = view === 'Audio transcripts' && await intakeMode === 'online';
  audioLabel.hidden = !canUploadAudio;
  imageLabel.hidden = view !== 'Staff notes';
  channelAside.replaceChildren();
  if (config) {
    const group = inside ? 'Internal feedback' : view;
    selectedView = view;
    eyebrow.textContent = 'FEEDBACK INTAKE';
    heading.textContent = group;
    description.textContent = config.description;
    currentCrumb.textContent = group;
    intakeTitle.textContent = inside ? view : 'Submit a review';
    // Reset text and select fields while keeping a selected audio file across tabs.
    const fields = intakeForm.elements;
    for (const key of ['store_id', 'region', 'language', 'text']) fields[key].value = drafts[view]?.[key] ?? '';
    fields.sensitive_hr.value = drafts[view]?.sensitive_hr ?? 'false';
    fields.channel.value = config.channel;
    fields.channel.parentElement.hidden = true;
    fields.text.parentElement.firstChild.textContent = config.label;
    fields.text.placeholder = config.hint;
    fields.text.required = !canUploadAudio;
    const guidance = el('section');
    guidance.append(el('h2', 'Submission guidance'));
    const list = el('ul');
    config.tips.forEach(tip => list.append(el('li', tip)));
    guidance.append(list);
    channelAside.append(guidance);
    for (const link of sections.querySelectorAll('a')) {
      if (link.dataset.channel === view) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    for (const button of tabs.querySelectorAll('button')) {
      const selected = button.dataset.view === group;
      button.classList.toggle('active', selected);
      if (selected) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    }
  } else if (view === 'New feedback') {
    intakeTitle.textContent = 'Choose a feedback workspace';
  }
  document.title = view + ' | TRUGVOX';
  if (options.navigate !== false && !restoringIdentity) {
    const path = channelPath(view) || (view === 'New feedback' ? '/intake' : '/');
    if (location.pathname + location.search !== path) history.pushState({view}, '', path);
  }
};
const routeIdentity = refreshIdentity;
refreshIdentity = async () => {
  const requested = channelAtLocation();
  activeChannel = null;
  for (const view of Object.keys(drafts)) delete drafts[view];
  draftKeys.clear();
  intakeForm.reset();
  audioFile.value = '';
  imageFile.value = '';
  const pickerRequested = location.pathname === '/intake';
  restoringIdentity = true;
  try {
    await routeIdentity();
    const readOnly = localIdentity.role === 'viewer';
    onlineNav.disabled = readOnly;
    intakeForm.querySelector('button').disabled = readOnly;
    if (requested) {
      await show(requested, {navigate:false});
      if (location.pathname !== internalPath && internalTabs.has(requested)) {
        history.replaceState({view:requested}, '', channelPath(requested));
      }
    } else if (pickerRequested) {
      await show('New feedback', {navigate:false});
    }
  } finally {
    restoringIdentity = false;
  }
};
addEventListener('popstate', () => {
  if (token) show(channelAtLocation() || (location.pathname === '/intake' ? 'New feedback' : history.state?.view || 'Overview'),
    {navigate:false}).catch(error => tell(error.message));
});
const transcriptBox=el('section');transcriptBox.className='transcript-evidence';transcriptBox.hidden=true;$('original').after(transcriptBox);const transcriptOpen=open;open=async id=>{await transcriptOpen(id);transcriptBox.replaceChildren();transcriptBox.hidden=!current.transcript;if(current.transcript){transcriptBox.append(el('h3','Audio transcript · original language'),el('small',current.transcript.language||'Language not supplied'),el('p',current.transcript.text));if(current.transcript.segments?.length){let details=el('details');details.append(el('summary','Timestamped segments'),el('pre',JSON.stringify(current.transcript.segments,null,2)));transcriptBox.append(details)}}};

const transcriptionProcessing=processing;processing=async()=>{await transcriptionProcessing();let state=await(await api('delivery')).json();panel.append(el('h3','Transcription worker'),el('p',state.transcription_enabled?'Online transcription configured; original recordings and transcripts remain independently reviewable.':'Offline / not configured. Original recordings are preserved; no speech API is called.'));let jobs=await(await api('jobs')).json();for(let job of jobs.filter(j=>j.kind==='TRANSCRIPTION'&&['FAILED','REVIEW_REQUIRED'].includes(j.status))){let box=el('section');box.append(el('p',job.status+' · '+job.error));if(localIdentity?.role==='admin'){let note=el('textarea');note.placeholder='Required justification after checking provider outcome';let checked=el('input');checked.type='checkbox';let label=el('label','I checked the provider outcome before authorizing a new request');label.prepend(checked);box.append(note,label,action('Authorize transcription retry',async()=>{await api('transcription/'+job.id+'/retry',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({note:note.value,provider_checked:checked.checked})});await show('Processing jobs')}))}panel.append(box)}};


const evidenceOpen = open;
open = async id => {
  await evidenceOpen(id);
  if (!current.staff_image) return;
  const download = action('Download staff image evidence', async () => {
    const response = await api('complaints/' + id + '/image');
    const url = URL.createObjectURL(await response.blob());
    const link = el('a');
    link.href = url;
    link.download = 'staff-evidence.' + (current.staff_image.mime === 'image/png' ? 'png' : 'jpg');
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  transcriptBox.hidden = false;
  transcriptBox.append(download);
};
