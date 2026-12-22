(() => {
  const { samples, messages } = statusExamples;
  const summary = document.querySelector('#summary');
  const options = document.querySelector('#options');
  const sample = document.querySelector('#sample');
  const root = document.documentElement;

  function node(tag, value, className) {
    const el = document.createElement(tag);
    if (value) el.textContent = value;
    if (className) el.className = className;
    return el;
  }

  function detail(key, description, value) {
    const row = node('div', '', 'detail');
    row.append(node('h3', messages[key]));
    if (key === 'task' && description) row.append(node('p', description));
    row.append(node('strong', value));
    if (key === 'permit') row.append(node('p', description));
    return row;
  }

  function render(view) {
    summary.style.minHeight = view.loading && summary.offsetHeight ? `${summary.offsetHeight}px` : '';
    summary.setAttribute('aria-busy', String(Boolean(view.loading)));
    if (view.message) {
      summary.replaceChildren(node('p', view.message, 'notice'));
      return;
    }
    const identity = node('div', '', 'identity');
    identity.append(node('h2', view.alias), node('strong', view.link), node('p', view.model));
    const report = node('p', '', 'report');
    report.append(messages.reported, node('span', view.reported));
    identity.append(report);
    const permit = detail('permit', view.reason, view.permit);
    const content = [identity, permit];
    if (view.task === null) content.push(detail('task', '', messages.idle));
    else if (view.task) {
      const { title, stage, outcome } = view.task;
      content.push(detail('task', `${title} · ${stage}`, outcome));
    }
    if (view.metrics.length) {
      const readings = node('div', '', 'readings');
      const metrics = node('dl');
      for (const { label, value, note } of view.metrics) {
        const cell = node('div');
        const reading = node('dd', value);
        if (note) reading.append(node('small', note));
        cell.append(node('dt', label), reading);
        metrics.append(cell);
      }
      readings.append(node('h3', messages.metrics), metrics);
      content.push(readings);
    }
    summary.replaceChildren(...content);
  }

  const select = createSummary(messages, render);
  function choose(id) {
    const item = samples.find(s => s.id === id);
    sample.value = item.id;
    options.elements[sample.selectedIndex].checked = true;
    select(item)?.(item.device);
  }

  for (const { id, label } of samples) {
    sample.add(new Option(label, id));
    const choice = node('label');
    const radio = node('input');
    radio.type = 'radio';
    radio.name = 'scenario';
    radio.value = id;
    choice.append(radio, label);
    options.append(choice);
  }
  options.addEventListener('change', event => choose(event.target.value));
  sample.addEventListener('change', event => choose(event.target.value));
  document.querySelector('.modes').addEventListener('change', event => {
    const mode = event.target.value;
    if (mode === 'system') delete root.dataset.theme;
    else root.dataset.theme = mode;
  });
  document.querySelector('#scale').addEventListener('change', event => {
    root.style.fontSize = `${event.target.value}%`;
  });
  choose(samples[0].id);
})();
