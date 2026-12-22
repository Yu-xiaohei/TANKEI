const root = document.documentElement;
const style = getComputedStyle(root);
const variable = name => style.getPropertyValue(`--${name}`).trim();
const colors = { bg: '底层', paper: '内容', accent: '重点', ink: '主文', muted: '辅文', 'action-text': '交互文字' };
const levels = { display: '页面标题', title: '模块标题', section: '分组标题', subhead: '小标题', body: '正文', label: '标签', caption: '注释' };

function row(list, key) {
  const li = document.createElement('li');
  li.dataset[list] = key;
  document.getElementById(list === 'color' ? 'colors' : list).append(li);
  return li;
}

function text(tag, value) {
  const el = document.createElement(tag);
  el.textContent = value;
  return el;
}

for (const [key, name] of Object.entries(colors)) {
  const li = row('color', key);
  li.style.setProperty('--sample', `var(--${key})`);
  li.append(text('span', name), text('code', ''));
}

for (const [key, name] of Object.entries(levels)) {
  const sample = text('span', name);
  sample.style.fontSize = `var(--size-${key})`;
  sample.style.fontWeight = `var(--weight-${key})`;
  sample.style.lineHeight = `var(--line-${key})`;
  row('type', key).append(sample, text('code', ''));
}

for (const key of ['xs', 'sm', 'md', 'lg', 'xl', 'xxl']) {
  const ruler = document.createElement('span');
  ruler.setAttribute('aria-hidden', 'true');
  const gap = document.createElement('i');
  gap.style.width = `var(--space-${key})`;
  ruler.append(gap);
  row('space', key).append(text('span', key.toUpperCase()), ruler, text('code', parseFloat(variable(`space-${key}`))));
}

function refreshColors() {
  document.querySelector('#appearance').textContent = style.colorScheme === 'dark' ? '深色' : '浅色';
  for (const li of document.querySelectorAll('[data-color]'))
    li.querySelector('code').textContent = variable(li.dataset.color).toUpperCase();
}

function refreshSizes() {
  for (const li of document.querySelectorAll('[data-type]')) {
    const sample = getComputedStyle(li.firstElementChild);
    li.querySelector('code').textContent = `${parseFloat(sample.fontSize)} / ${parseFloat(sample.lineHeight)}`;
  }
}

document.querySelector('fieldset').addEventListener('change', event => {
  if (event.target.value === 'system') delete root.dataset.theme;
  else root.dataset.theme = event.target.value;
  refreshColors();
});
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', refreshColors);
document.querySelector('select').addEventListener('change', event => {
  root.style.fontSize = `${event.target.value}%`;
  refreshSizes();
});
refreshColors();
refreshSizes();
