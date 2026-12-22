import { dirname, relative, resolve, isAbsolute, sep } from 'node:path';

// 保留原行号，围栏内的示例不参与链接、标题或表格检查。
function prose(raw) {
  let fence;
  return raw.split(/\r?\n/).map(line => {
    const match = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    if (fence) {
      if (match?.[1].startsWith(fence) && !match[2].trim()) fence = null;
      return '';
    }
    if (!match) return line;
    fence = match[1];
    return '';
  });
}

function columns(line) {
  const row = line.trim().replace(/\\[\\|]/g, '_');
  return row.includes('|') ? row.replace(/^\||\|$/g, '').split('|') : [];
}

export function checkMarkdown(documents, exists) {
  const errors = [], links = [], headings = new Map();
  let total = 0, anchors = 0, tables = 0;
  for (const [file, raw] of documents) {
    if (!file.endsWith('.md')) continue;
    if (raw.includes('\uFFFD')) errors.push(`${file} 存在乱码`);
    const current = !file.startsWith('docs/archive/');
    const ids = new Set();
    if (current) headings.set(file, ids);
    const lines = prose(raw);
    let width = 0;
    for (const [i, line] of lines.entries()) {
      const at = `${file}:${i + 1}`;
      for (const [, href] of line.matchAll(/\]\(([^)\n]+)\)/g)) {
        if (!/^(?:https?:|mailto:)/i.test(href)) links.push({file, at, href});
      }
      if (!current) continue;
      for (const [,id] of line.matchAll(/<a id="([a-z0-9-]+)"><\/a>/g)) {
        if (ids.has(id)) errors.push(`${at} 重复锚点：${id}`);
        ids.add(id);
      }
      const title = /^ {0,3}#{1,6}[ \t]+(.+)$/.exec(line)?.[1];
      if (title) {
        const slug = title.trim().toLowerCase().replace(/[^\p{L}\p{M}\p{N} _-]/gu, '').trim().replaceAll(' ', '-');
        let id = slug;
        for (let n = 1; ids.has(id); n++) id = `${slug}-${n}`;
        ids.add(id);
      }
      const cells = columns(line);
      if (!cells.length) width = 0;
      else if (!width && i && cells.every(cell => /^\s*:?-+:?\s*$/.test(cell))) {
        width = columns(lines[i - 1]).length;
        if (width) tables++;
      }
      if (width && cells.length !== width) errors.push(`${at} 表格应有 ${width} 列，实际 ${cells.length} 列`);
    }
  }

  // 先收齐所有标题，跨文件链接与本页前向引用共用同一套检查。
  for (const {file, at, href} of links) {
    const [rawPath, fragment] = href.split('#', 2);
    let target = file;
    if (rawPath) {
      const path = decodeURIComponent(rawPath);
      total++;
      const local = relative(process.cwd(), resolve(dirname(file), path));
      target = local.replaceAll('\\', '/');
      if (local === '..' || local.startsWith(`..${sep}`) || isAbsolute(local) || !exists(target || '.')) {
        errors.push(`${at} -> ${path}`);
        continue;
      }
    }
    if (!fragment || !headings.has(file) || !headings.has(target)) continue;
    anchors++;
    if (!headings.get(target).has(decodeURIComponent(fragment))) errors.push(`${at} 标题锚点不存在：${href}`);
  }
  if (errors.length) throw new Error(`文档检查失败：\n${errors.join('\n')}`);
  return {total, anchors, tables};
}
