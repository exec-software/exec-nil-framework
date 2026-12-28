import assert from 'node:assert/strict';
import test from 'node:test';
import {languageOf, withLanguage, markdownOf, readCatalog} from './catalog.js';

test('picker updates only the magic line and leaves unrelated languages alone', () => {
  const source = 'print("%%ny")\n';
  assert.equal(languageOf(source), 'python');
  assert.equal(withLanguage(source, 'ny'), '%%ny\n' + source);
  assert.equal(withLanguage('%%ny --out result\nabc', 'matrix'), '%%matrix --out result\nabc');
  assert.equal(withLanguage('%%matrix --out result\nabc', 'python'), 'abc');
  assert.equal(withLanguage('%%bash\nls', 'ny'), '%%bash\nls');
  assert.equal(languageOf('%%nyx'), null);
});

test('notes index includes only markdown source, never executable cells or results', () => {
  assert.equal(markdownOf('doc.ipynb', {cells: [
    {cell_type: 'code', source: '[[fake]]', outputs: ['[[fake]]']},
    {cell_type: 'markdown', source: ['[[first]]', ' prose']},
    {cell_type: 'raw', source: 'no'},
    {cell_type: 'markdown', source: '#chapter'}
  ]}), '[[first]] prose\n\n#chapter');
});

test('reading is bounded, skips hidden directories, tolerates unavailable notes', async () => {
  const files = [
    {name: 'guide.md', path: 'guide.md', size: 12},
    {name: 'gone.md', path: 'gone.md'},
    {name: 'large.ipynb', path: 'large.ipynb', size: 5000000},
    {name: 'program.ny', path: 'program.ny'},
    {name: '.obsidian', type: 'directory', path: '.obsidian'},
    {name: 'node_modules', type: 'directory', path: 'node_modules'}
  ];
  const seen = [];
  const result = await readCatalog({async get(path) {
    seen.push(path);
    if (path === 'gone.md') throw Error('removed');
    return {content: path ? '# Guide' : files};
  }});
  assert.deepEqual(seen, ['', 'guide.md', 'gone.md']);
  assert.deepEqual(result, {notes: [{path: 'guide.md', markdown: '# Guide'}], skipped: 2, limited: false});
});

test('directory budget counts all levels, including folders already visited', async () => {
  let reads = 0;
  const result = await readCatalog({async get(parent) {
    reads++;
    return {content: Array.from({length: 5}, (_, i) => ({
      type: 'directory', name: String(i), path: parent ? parent + '/' + i : String(i)
    }))};
  }});
  assert.equal(reads, 151); // Workspace root and up to 150 subdirectories.
  assert.equal(result.limited, true);
});

test('wide directories stop at the entry budget before requesting further notes', async () => {
  const files = Array.from({length: 10000}, (_, i) => ({name: String(i), path: String(i)}));
  files.push({name: 'last.md', path: 'last.md'});
  const result = await readCatalog({async get(path) {
    assert.equal(path, '');
    return {content: files};
  }});
  assert.deepEqual(result, {notes: [], skipped: 0, limited: true});
});
