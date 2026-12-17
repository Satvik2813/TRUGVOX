(() => {
  const departments = ['Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital'];
  const states = {OPEN:'Open', ACKNOWLEDGED:'Acknowledged', IN_PROGRESS:'In progress', RESOLVED:'Resolved'};
  const routes = {incident:'Assigned incident', human_review:'Human review', model:'Model suggestion'};
  const channels = {online:'Online review', in_app:'In-app feedback', staff:'Staff note', call_centre:'Call Centre'};
  const pageSize = 30;

  function element(tag, text) {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    return item;
  }

  function control(label, entries) {
    const group = element('label', label);
    const select = element('select');
    for (const [value, name] of entries) select.append(new Option(name, value));
    group.append(select);
    return [group, select];
  }

  function button(label, callback) {
    const item = element('button', label);
    item.type = 'button';
    item.addEventListener('click', callback);
    return item;
  }

  async function render(root, request) {
    const workspace = element('div');
    workspace.className = 'department-workspace';
    const status = element('p');
    status.setAttribute('role', 'status');
    const list = element('div');
    list.className = 'department-list';
    const detail = element('section');
    detail.className = 'department-case';
    detail.hidden = true;
    let offset = 0;
    let queueRequest = 0;
    let caseRequest = 0;
    const initial = await (await request('department/queue')).json();
    const [departmentField, department] = control('Department', initial.department
      ? [[initial.department, initial.department]]
      : [['', 'All permitted departments'], ...departments.filter(name => name !== 'HR' || initial.hr_access).map(name => [name,name])]);
    const [stateField, state] = control('Follow-up status', [['','All statuses'], ...Object.entries(states)]);
    department.disabled = Boolean(initial.department);
    const filters = element('div');
    filters.className = 'department-filters';
    filters.append(departmentField, stateField);
    workspace.append(filters, status, detail, list);
    root.replaceChildren(workspace);

    function report(error) { status.textContent = error.message; }

    async function openCase(id) {
      const generation = ++caseRequest;
      const row = await (await request('department/complaints/' + id)).json();
      if (generation !== caseRequest) return;
      detail.replaceChildren();
      detail.hidden = false;
      const title = element('h3', 'Complaint ' + id);
      title.tabIndex = -1;
      detail.append(title, element('p', [row.department, routes[row.routing_source], states[row.state]].join(' · ')));
      const original = element('p', row.text || 'Original evidence is the call recording.');
      original.className = 'department-original';
      detail.append(element('h4','Original evidence'), original);
      if (row.transcript) {
        const transcript = element('p', row.transcript);
        transcript.className = 'department-original';
        detail.append(element('h4','Generated call transcript'), transcript);
      }
      const media = element('div');
      media.className = 'department-media';
      for (const [kind, label] of [['audio','Download original WAV'], ['image','Download original image']]) {
        if (!row[kind]) continue;
        media.append(button(label, async () => {
          try {
            const response = await request('department/complaints/' + id + '/media/' + kind);
            const blob = await response.blob();
            const url = URL.createObjectURL(blob);
            const link = element('a');
            link.href = url;
            link.download = 'original-evidence.' + ({'image/jpeg':'jpg','image/png':'png','audio/wav':'wav'}[blob.type]);
            link.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
          } catch (error) { report(error); }
        }));
      }
      if (media.childElementCount) detail.append(media);
      if (row.history.length) {
        const history = element('ul');
        for (const note of row.history) {
          history.append(element('li', new Date(note.created * 1000).toLocaleString() + ' · ' + note.actor +
            ' · ' + states[note.state] + ' · ' + note.note));
        }
        detail.append(element('h4','Follow-up history'), history);
      }
      if (initial.can_update) {
        const form = element('form');
        const [nextLabel, next] = control('Move to', row.next_states.map(value => [value, states[value]]));
        const noteLabel = element('label','Follow-up note');
        const note = element('textarea');
        note.required = true;
        note.maxLength = 2000;
        noteLabel.append(note);
        const save = element('button','Save follow-up');
        form.append(nextLabel, noteLabel, save);
        form.addEventListener('submit', async event => {
          event.preventDefault();
          if (save.disabled) return;
          save.disabled = true;
          try {
            await request('department/complaints/' + id + '/followup', {
              method:'POST', headers:{'Content-Type':'application/json'},
              body:JSON.stringify({state:next.value, note:note.value, route:row.route, version:row.version}),
            });
            await refresh();
            await openCase(id);
            status.textContent = 'Follow-up saved and audited.';
          } catch (error) { report(error); }
          finally { save.disabled = false; }
        });
        detail.append(form);
      }
      detail.append(button('Close complaint', () => {
        ++caseRequest;
        detail.replaceChildren();
        detail.hidden = true;
      }));
      title.focus();
    }

    function display(queue) {
      status.textContent = queue.total + ' assigned complaint' + (queue.total === 1 ? '' : 's');
      list.replaceChildren();
      for (const row of queue.items) {
        const card = element('article');
        const copy = element('div');
        copy.append(element('h3', [channels[row.channel] || row.channel, row.store_id || 'Unknown store'].join(' · ')),
          element('p', [row.department, row.region, row.severity, states[row.state], routes[row.routing_source]].filter(Boolean).join(' · ')));
        card.append(copy, button('Open complaint', () => openCase(row.id).catch(report)));
        list.append(card);
      }
      if (!queue.items.length) list.append(element('p','No complaints match these filters.'));
      const controls = element('div');
      controls.className = 'department-pagination';
      const previous = button('Previous page', () => { offset = Math.max(0, offset-pageSize); refresh().catch(report); });
      const next = button('Next page', () => { if (offset + pageSize < queue.total) offset += pageSize; refresh().catch(report); });
      previous.disabled = offset === 0;
      next.disabled = offset + pageSize >= queue.total;
      controls.append(previous, next);
      list.append(controls);
    }

    async function refresh() {
      const generation = ++queueRequest;
      const params = new URLSearchParams({offset, limit:pageSize});
      if (department.value) params.set('department',department.value);
      if (state.value) params.set('state', state.value);
      const queue = await (await request('department/queue?' + params)).json();
      if (generation === queueRequest) display(queue);
    }

    for (const select of [department,state]) {
      select.addEventListener('change', () => {
        offset = 0;
        ++caseRequest;
        detail.replaceChildren();
        detail.hidden = true;
        refresh().catch(report);
      });
    }
    display(initial);
  }

  window.renderDepartmentPortal = render;
  const login = document.querySelector('#department-login');
  if (!login) return;
  const loginStatus = document.querySelector('#department-login-status');
  const queue = document.querySelector('#department-queue');
  const credentials = window.portalCredentials(login, 'department');
  const submit = login.querySelector('button');
  fetch('/api/v1/health').then(response => {
    if (!response.ok) throw new Error('Portal availability could not be checked.');
    return response.json();
  }).then(health => {
    credentials.configure(health);
    submit.disabled = false;
  }).catch(error => {
    loginStatus.textContent = error.message;
  });
  let token = '';
  async function request(path, options = {}) {
    const response = await fetch('/api/v1/' + path, {...options, headers:{...options.headers, Authorization:'Bearer ' + token}});
    if (!response.ok) throw new Error((await response.json()).detail || 'Unable to load the department queue.');
    return response;
  }
  const lock = button('Lock portal', () => {
    token = '';
    queue.replaceChildren();
    loginStatus.replaceChildren();
    login.hidden = false;
    login.elements.token.focus();
  });
  login.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    try {
      token = await credentials.token();
      login.elements.token.value = '';
      await render(queue, request);
      login.hidden = true;
      loginStatus.replaceChildren(lock);
    } catch (error) {
      token = '';
      loginStatus.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });
})();
