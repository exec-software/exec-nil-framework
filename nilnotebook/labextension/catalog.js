// Use Jupyter's contents service, including its drive and access policy.
// Reading the catalog is explicit. Ignore notebook outputs, code and metadata.
export function markdownOf(path, content) {
  if (/\.md$/i.test(path)) return typeof content === 'string' ? content : '';
  return (content?.cells ?? []).filter(cell => cell.cell_type === 'markdown')
    .map(cell => Array.isArray(cell.source) ? cell.source.join('') : cell.source)
    .join('\n\n');
}

export async function readCatalog(contents) {
  const directories = [''];
  const notes = [];
  const seen = new Set();
  let queued = 0;
  let bytes = 0;
  let skipped = 0;
  let limited = false;
  const maxFile = 2 * 1024 * 1024;
  while (directories.length) {
    const folder = directories.shift();
    let listing;
    try {
      listing = await contents.get(folder, {content: true});
    } catch (error) {
      if (!folder) throw error;
      skipped++;
      continue;
    }
    for (const entry of listing.content) {
      const {path, name, type, size} = entry;
      if (!name || name.startsWith('.') || seen.has(path)) continue;
      if (seen.size >= 10000) return {notes, skipped, limited: true};
      seen.add(path);
      if (type === 'directory') {
        if (['node_modules', '__pycache__', 'venv', 'build', 'dist'].includes(name)) continue;
        if (queued >= 150 || path.split('/').length > 12) {
          limited = true;
        } else {
          directories.push(path);
          queued++;
        }
        continue;
      }
      if (!/\.(ipynb|md)$/i.test(path)) continue;
      if (size > maxFile) { skipped++; continue; }
      if (notes.length >= 500 || bytes + (size ?? maxFile) > 16 * 1024 * 1024) {
        return {notes, skipped, limited: true};
      }
      try {
        const doc = await contents.get(path, /\.ipynb$/i.test(path)
          ? {type: 'notebook', content: true}
          : {type: 'file', format: 'text', content: true});
        const markdown = markdownOf(path, doc.content);
        bytes += size ?? new TextEncoder().encode(markdown).length;
        notes.push({path, markdown});
      } catch {
        // A file can be removed, malformed or unreadable during the scan.
        skipped++;
      }
    }
  }
  return {notes, skipped, limited};
}

const magic = /^%%(ny|matrix|nil)(?=[ \t]|\r?\n|$)/;
export function languageOf(source) {
  return source.match(magic)?.[1] ?? (source.startsWith('%%') ? null : 'python');
}

export function withLanguage(source, language) {
  const current = languageOf(source);
  if (current === null || language === current) return source;
  if (language === 'python') return source.replace(/^%%[^\n]*(?:\n|$)/, '');
  if (current === 'python') return '%%' + language + '\n' + source;
  return source.replace(magic, '%%' + language);
}
