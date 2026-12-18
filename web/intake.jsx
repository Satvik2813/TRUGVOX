import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';

const publicNav = [
  ['/feedback/online', 'Online reviews'],
  ['/feedback/in-app', 'In-app feedback'],
];
const staffNav = [
  ['/feedback/staff', 'Staff Notes'],
  ['/feedback/call-centre', 'Call Centre'],
  ['/', 'Dashboard'],
];
const paths = {
  '/feedback/online': {title: 'Online review', api: 'customer/online', label: 'Your review',
    intro: 'Share what happened during your store visit or online order.'},
  '/feedback/in-app': {title: 'In-app feedback', api: 'customer/in_app', label: 'Your in-app experience',
    intro: 'Tell us what worked or where you got stuck in the app.'},
  '/feedback/staff': {title: 'Staff Notes', api: 'staff-notes', portal: 'staff', label: 'Original shift note',
    intro: 'Submit a shift observation and optional image evidence.'},
  '/feedback/call-centre': {title: 'Call Centre', api: 'call-centre', portal: 'call_centre', label: 'Original call transcript',
    intro: 'Submit an original call transcript.'},
};
const unresolved = value => ['unknown', 'online-only'].includes(value);

async function json(path, options) {
  const response = await fetch('/api/v1/' + path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check the required fields.');
  return result;
}

function StoreSelect({name, stores, onChange}) {
  return <label>Store ID
    <select name={name} defaultValue="" onChange={onChange} required>
      <option value="">Choose a store</option>
      <option value="unknown">Unknown store</option>
      <option value="online-only">Online-only experience</option>
      {stores.map(store => <option key={store.id} value={store.id}>
        {store.id} · {store.name} · {store.region}
      </option>)}
    </select>
  </label>;
}

function Credentials({hosted}) {
  return <>
    {hosted && <label>Account email
      <input type="email" name="login_email" autoComplete="username" required />
    </label>}
    <label>{hosted ? 'Supabase account password' : 'Portal access token'}
      <input type="password" name="login_secret" autoComplete={hosted ? 'current-password' : 'off'} required />
    </label>
  </>;
}

function Intake({config, pathname}) {
  const internal = Boolean(config.portal);
  const call = config.portal === 'call_centre';
  const nav = internal ? staffNav : publicNav;
  const [stores, setStores] = useState([]);
  const [health, setHealth] = useState(null);
  const [selection, setSelection] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const last = useRef(null);
  const inFlight = useRef(false);

  useEffect(() => {
    document.title = config.title + ' | Saffron Retail';
    const request = new AbortController();
    const options = {signal: request.signal};
    json('customer/stores', options).then(rows => {
      setStores(rows);
      if (internal && !rows.length) setStatus('The store directory is unavailable.');
    }).catch(error => {
      if (error.name !== 'AbortError') setStatus(internal ? 'The store directory is unavailable.'
        : 'Store list unavailable. Choose Unknown store or Online-only experience.');
    });
    if (internal) json('health', options).then(setHealth).catch(error => {
      if (error.name !== 'AbortError') setStatus('The workspace is unavailable.');
    });
    return () => request.abort();
  }, [config.title, internal]);

  const hosted = health?.portal_auth === 'SUPABASE';
  const allowsRecording = call && health?.mode === 'online';
  const regions = [...new Set(stores.map(store => store.region))].sort();
  const useRegion = internal && unresolved(selection);

  async function submit(event) {
    event.preventDefault();
    if (inFlight.current) return;
    const form = event.currentTarget;
    inFlight.current = true;
    setBusy(true);
    setStatus('Saving feedback…');

    try {
      const fields = new FormData(form);
      let body;
      let fingerprint;
      const headers = {};
      if (internal) {
        const file = fields.get('file');
        if (!file?.size) fields.delete('file');
        const email = fields.get('login_email');
        const secret = fields.get('login_secret');
        fields.delete('login_email');
        fields.delete('login_secret');
        const region = useRegion ? fields.get('reporting_region') : stores.find(store => store.id === selection)?.region;
        fields.set('region', region ?? '');
        fields.delete('reporting_region');
        const details = [...fields].filter(([key]) => key !== 'file');
        if (file?.size) {
          const checksum = new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()));
          details.push(['file', [...checksum]]);
        }
        fingerprint = JSON.stringify(details);
        let token = secret.trim();
        if (hosted) {
          form.elements.login_secret.value = '';
          const session = await json('portal-login', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({portal: config.portal, email: email.trim(), password: secret}),
          });
          token = session.access_token;
        }
        headers.Authorization = 'Bearer ' + token;
        body = fields;
      } else {
        body = JSON.stringify({store: fields.get('store'), text: fields.get('text'), rating: Number(fields.get('rating'))});
        fingerprint = body;
        headers['Content-Type'] = 'application/json';
      }
      if (fingerprint !== last.current?.fingerprint) last.current = {fingerprint, key: crypto.randomUUID()};
      headers['Idempotency-Key'] = last.current.key;
      const result = await json(config.api, {method: 'POST', headers, body});
      if (internal) {
        form.elements.text.value = '';
        form.elements.login_secret.value = '';
        if (form.elements.file) form.elements.file.value = '';
        form.elements.sensitive_hr.checked = false;
      } else {
        form.reset();
        setSelection('');
      }
      last.current = null;
      const time = new Intl.DateTimeFormat('en-IN', {
        dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata',
      }).format(new Date(result.created_at));
      setStatus('Feedback received on ' + time + ' IST. Reference ' + result.feedback_id + '.');
    } catch (error) {
      setStatus(error.message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  return <>
    <header className="portal-header">
      <a className="portal-brand" href={internal ? '/' : '/feedback/online'}>
        <img src="/brand/wordmark.png" alt="TRUGVOX" width="748" height="154" /><span>Saffron Retail Group</span>
      </a>
      <nav aria-label={internal ? 'Staff submission portals' : 'Feedback channels'}>
        {nav.map(([url, label]) => <a href={url} key={url} aria-current={pathname === url ? 'page' : undefined}>{label}</a>)}
      </nav>
    </header>
    <main className="intake-page">
      <div className="intake-intro">
        <p className="brand-kicker">{internal ? 'Staff feedback' : 'Customer feedback'}</p>
        <h1>{config.title}</h1>
        <p>{allowsRecording ? 'Submit a transcript or a WAV recording for transcription.' : config.intro}</p>
        <img className="intake-mark" src="/brand/icon.png" alt="" width="310" height="320" />
      </div>
      <form className="intake-form" method="post" onSubmit={submit}>
        {internal && <Credentials hosted={hosted} />}
        <StoreSelect name={internal ? 'store_id' : 'store'} stores={stores}
          onChange={event => setSelection(event.target.value)} />
        {useRegion && <label>Reporting region
          <select name="reporting_region" defaultValue="" required>
            <option value="">Choose a region</option>
            {regions.map(region => <option key={region}>{region}</option>)}
          </select>
        </label>}
        {!internal && <label>Rating (1–5)
          <select name="rating" defaultValue="" required>
            <option value="">Choose a rating</option>
            {['Excellent', 'Good', 'Okay', 'Poor', 'Very poor'].map((label, index) =>
              <option value={5 - index} key={label}>{5 - index} · {label}</option>)}
          </select>
        </label>}
        <label>{config.label}
          <textarea name="text" rows="7" maxLength={20000} required={!allowsRecording}
            placeholder={internal ? undefined : 'Tell us what happened in your own words.'} />
        </label>
        {(config.portal === 'staff' || allowsRecording) && <label>
          {call ? 'Original recording (WAV)' : 'Original image (JPEG or PNG)'}
          <input type="file" name="file" accept={call ? '.wav,audio/wav' : '.jpg,.jpeg,.png,image/jpeg,image/png'} />
        </label>}
        {internal && <label className="inline-field">
          <input type="checkbox" name="sensitive_hr" value="true" /> Restricted HR evidence
        </label>}
        <button type="submit" disabled={busy || (internal && (!health || !stores.length))}>{busy ? 'Saving…' : 'Submit feedback'}</button>
        <p id="status" role="status">{status}</p>
      </form>
    </main>
  </>;
}

const pathname = window.location.pathname;
createRoot(document.getElementById('intake-root')).render(<Intake config={paths[pathname]} pathname={pathname} />);
