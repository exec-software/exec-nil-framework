// Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
// Only the supplied note texts and paths participate in this index.
const wiki = /\[\[([^\[\]\r\n]+)\]\]/g;
const noteExtension = /\.(?:md|ipynb)$/i;
const key = s => s.normalize('NFC').toLowerCase();

// Match closing runs of exactly the opening width. A lone backtick in prose
// must not hide every link after it. Code spans can cross soft line breaks.
function withoutSpans(block) {
  const runs = [...block.matchAll(/`+/g)];
  const next = new Map();
  for (let i = runs.length - 1; i >= 0; i--) {
    const width = runs[i][0].length;
    runs[i].close = next.get(width);
    next.set(width, i);
  }
  let offset = 0;
  let prose = '';
  for (let i = 0; i < runs.length; i++) {
    if (runs[i].close === undefined) continue;
    prose += block.slice(offset, runs[i].index) + ' ';
    i = runs[i].close;
    offset = runs[i].index + runs[i][0].length;
  }
  return prose + block.slice(offset);
}

// Read the simple properties used by Obsidian note templates. Only literal
// strings and lists are supported. Nothing in the header is evaluated.
function properties(markdown) {
  const meta = {title: '', aliases: [], tags: [], body: markdown};
  if (!/^---\r?\n/.test(markdown)) return meta;
  const lines = markdown.split(/\r?\n/);
  const end = lines.indexOf('---', 1);
  if (end < 0) return meta;
  meta.body = lines.slice(end + 1).join('\n');
  const unquote = s => s.trim().replace(/^(['"])(.*)\1$/, '$2').trim();
  let list;
  for (const line of lines.slice(1, end)) {
    const item = /^\s*-\s+(.+)$/.exec(line);
    if (list && item) {
      list.push(unquote(item[1]));
      continue;
    }
    const property = /^(title|aliases|tags):\s*(.*)$/.exec(line);
    list = null;
    if (!property) continue;
    const [, name, value] = property;
    if (name === 'title') meta.title = unquote(value);
    else if (!value) list = meta[name];
    else if (value.startsWith('[') && value.endsWith(']')) {
      const values = value.slice(1, -1).match(/"[^"]*"|'[^']*'|[^,\s][^,]*/g) ?? [];
      for (const item of values) meta[name].push(unquote(item));
    } else meta[name].push(unquote(value));
  }
  return meta;
}

function prose(markdown) {
  const lines = [];
  let fence;
  for (const line of markdown.split(/\r\n?|\n/)) {
    const marker = /^ {0,3}(?:> *)*(`{3,}|~{3,})(.*)$/.exec(line);
    if (fence) {
      if (marker && marker[1][0] === fence[0] &&
          marker[1].length >= fence.length && !marker[2].trim()) fence = null;
    } else if (marker && !(marker[1][0] === '`' && marker[2].includes('`'))) {
      fence = marker[1];
      lines.push('');
    } else {
      lines.push(line.replace(/\\([\\`#\[])/g, ' '));
    }
  }
  return lines.join('\n').split(/\n[ \t]*\n/).map(withoutSpans).join('\n\n');
}

function linksIn(text) {
  const result = [];
  for (const [, body] of text.matchAll(wiki)) {
    const [name, ...alias] = body.split('|');
    const target = name.trim();
    if (target) result.push({target, label: alias.join('|').trim() || target});
  }
  return result;
}

function tagsIn(text, declared) {
  const result = new Set(declared.map(tag => tag.replace(/^#/, '')).filter(Boolean));
  const tag = /(?:^|[\s([{'",;:!?])#([\p{L}\p{M}\p{N}_-]+(?:\/[\p{L}\p{M}\p{N}_-]+)*)/gu;
  for (const [, name] of text.replace(wiki, ' ').matchAll(tag)) {
    if (!/^\d+$/.test(name)) result.add(name);
  }
  return [...result];
}

export const parseLinks = markdown => linksIn(prose(properties(markdown).body));
export function tags(markdown) {
  const meta = properties(markdown);
  return tagsIn(prose(meta.body), meta.tags);
}

// Resolve lexical paths in the vault's POSIX namespace, never on the host.
function resolvePath(folder, target) {
  const parts = folder ? folder.split('/') : [];
  for (const part of target.split('/')) {
    if (!part || part === '.') continue;
    if (part === '..') {
      if (!parts.length) return null;
      parts.pop();
    } else parts.push(part);
  }
  return parts.join('/');
}

function add(index, name, note) {
  const id = key(name);
  if (!index.has(id)) index.set(id, new Set());
  index.get(id).add(note);
}

export function indexNotes(notes) {
  const paths = new Map();
  const names = new Map();
  const aliases = new Map();
  const entries = notes.map(({path, markdown}) => {
    const meta = properties(markdown);
    const text = prose(meta.body);
    const stem = path.replace(noteExtension, '');
    const basename = stem.slice(stem.lastIndexOf('/') + 1);
    const heading = /^ {0,3}#[ \t]+(.+)$/m.exec(text)?.[1].replace(/[ \t]+#+[ \t]*$/, '').trim();
    const title = meta.title || heading || basename;
    const note = {path, title, links: linksIn(text), tags: tagsIn(text, meta.tags), backlinks: []};
    add(paths, path, note);
    add(paths, stem, note);
    add(names, path.slice(path.lastIndexOf('/') + 1), note);
    add(names, basename, note);
    for (const alias of meta.aliases) if (alias) add(aliases, alias, note);
    return note;
  });

  function lookup(note, target) {
    const name = target.split('#', 1)[0].trim();
    if (!name) return new Set([note]);
    const folder = note.path.split('/').slice(0, -1).join('/');
    const relative = resolvePath(folder, name);
    if (relative === null) return undefined;
    if (/^\.\.?\//.test(name)) return paths.get(key(relative));
    if (!name.includes('/')) return paths.get(key(relative)) ?? names.get(key(name)) ?? aliases.get(key(name));
    const absolute = resolvePath('', name);
    return (absolute === null ? undefined : paths.get(key(absolute))) ??
      (name.startsWith('/') ? undefined : paths.get(key(relative)));
  }

  for (const note of entries) {
    const linked = new Set();
    note.links = note.links.map(link => {
      const matches = lookup(note, link.target);
      const other = matches?.size === 1 ? matches.values().next().value : null;
      if (other && other !== note) linked.add(other);
      return {...link, path: other?.path ?? null, ambiguous: (matches?.size ?? 0) > 1};
    });
    for (const other of linked) other.backlinks.push(note.path);
  }
  return entries;
}
