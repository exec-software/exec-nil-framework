// Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
import assert from 'node:assert/strict';
import test from 'node:test';
import {indexNotes, parseLinks, tags} from './links.js';

test('links preserve targets, fragments, aliases, order and repeated uses', () => {
  assert.deepEqual(parseLinks('[[ Plan ]] [[notes/NIL.ipynb#VM | outline ]] [[#Locals]] [[Plan|]] [[ ]] [[|empty]]'), [
    {target: 'Plan', label: 'Plan'},
    {target: 'notes/NIL.ipynb#VM', label: 'outline'},
    {target: '#Locals', label: '#Locals'},
    {target: 'Plan', label: 'Plan'},
  ]);
});

test('skip fenced examples, longer delimiters, quoted blocks and inline code', () => {
  const markdown = [
    '````ny', '[[ignore]] #hidden', '```', '[[ignore]]', '````',
    '  ~~~matrix', '[[ignore]]', '  ~~~~',
    '> ```python', '> [[ignore]] #hidden', '> ```',
    'A `[[ignore]] #hidden` and ``[[ignore]] ` #hidden`` [[yes]] #tag',
    'Cross `line', '[[ignore]]`. \\[[escaped]] \\#escaped',
    '', 'Unmatched ` followed by [[second]].', '```', '[[unclosed]] #hidden',
  ].join('\r\n');
  assert.deepEqual(parseLinks(markdown).map(link => link.target), ['yes', 'second']);
  assert.deepEqual(tags(markdown), ['tag']);
});

test('tags support hierarchies and Unicode, and ignore headings and fragments', () => {
  const text = '# Heading\n### More\n#project/ny #résumé #Foo_1 #project/ny (#todo-now) #123 ' +
    '[[#anchor]] [[Note#part|#label]] [link](foo.md#frag) https://example.org/#anchor';
  assert.deepEqual(tags(text), ['project/ny', 'résumé', 'Foo_1', 'todo-now']);
});

test('resolve relative and vault paths, extensionless names and local fragments', () => {
  const input = [
    {path: 'lab/work.ipynb', markdown: '# Today ##\n[[./Plan]] [[../index.md]] [[lab/Plan.md#one|A]] ' +
      '[[/index]] [[#Today]] [[../index#two]] [[../../index]] [[Missing]] #lab'},
    {path: 'lab/Plan.md', markdown: '[[work.ipynb]] [[work|Again]]'},
    {path: 'index.md', markdown: '[[/lab/Plan]]'},
  ];
  const before = structuredClone(input);
  const [work, plan, index] = indexNotes(input);
  assert.deepEqual(input, before);
  assert.equal(work.title, 'Today');
  assert.equal(plan.title, 'Plan');
  assert.deepEqual(work.tags, ['lab']);
  assert.deepEqual(work.links.map(l => l.path), [
    'lab/Plan.md', 'index.md', 'lab/Plan.md', 'index.md', 'lab/work.ipynb', 'index.md', null, null,
  ]);
  assert.deepEqual(work.links[2], {target: 'lab/Plan.md#one', label: 'A', path: 'lab/Plan.md', ambiguous: false});
  assert.ok(work.links.every(l => !l.ambiguous));
  assert.deepEqual(work.backlinks, ['lab/Plan.md']);
  assert.deepEqual(plan.backlinks, ['lab/work.ipynb', 'index.md']);
  assert.deepEqual(index.backlinks, ['lab/work.ipynb']);
});

test('bare names prefer siblings, ambiguous and missing links stay distinct', () => {
  const [root, sibling, md, notebook, other] = indexNotes([
    {path: 'root.md', markdown: '[[run]] [[missing]] [[a/run]] [[a/run.ipynb]] [[run.md]] [[./run.md]]'},
    {path: 'b/home.md', markdown: '[[run]] [[../a/run.md]]'},
    {path: 'a/run.md', markdown: ''},
    {path: 'a/run.ipynb', markdown: ''},
    {path: 'b/run.md', markdown: ''},
  ]);
  assert.deepEqual(root.links.map(l => [l.path, l.ambiguous]), [
    [null, true], [null, false], [null, true], ['a/run.ipynb', false], [null, true], [null, false],
  ]);
  assert.deepEqual(sibling.links.map(l => l.path), ['b/run.md', 'a/run.md']);
  assert.deepEqual(md.backlinks, ['b/home.md']);
  assert.deepEqual(notebook.backlinks, ['root.md']);
  assert.deepEqual(other.backlinks, ['b/home.md']);
});

test('lookup preserves original file spelling, including Unicode normalization', () => {
  const index = indexNotes([
    {path: 'A.md', markdown: '[[cafe\u0301]] [[__proto__]] [[toString]]'},
    {path: 'Research/Café.IPYNB', markdown: ''},
    {path: '__proto__.md', markdown: ''},
  ]);
  assert.deepEqual(index[0].links.map(l => l.path), ['Research/Café.IPYNB', '__proto__.md', null]);
  assert.deepEqual(indexNotes([]), []);
});

test('Obsidian title, tag and alias properties work with inline and block lists', () => {
  const markdown = [
    '---', 'title: "Testing, live"', 'tags: [research, "field/notes"]', 'aliases:',
    '  - "Run 1"', '  - Experiment', '---', '# Old heading', '#research #later',
  ].join('\r\n');
  const [source, note, other] = indexNotes([
    {path: 'start.md', markdown: '[[Run 1|See it]] [[Experiment]] [[Second, alias]]'},
    {path: 'lab/live.ipynb', markdown},
    {path: 'sample.md', markdown: '---\naliases: [Experiment, "Second, alias"]\ntags:\n  - sample\n---\n'},
  ]);
  assert.equal(note.title, 'Testing, live');
  assert.deepEqual(note.tags, ['research', 'field/notes', 'later']);
  assert.deepEqual(note.tags, tags(markdown));
  assert.deepEqual(note.backlinks, ['start.md']);
  assert.deepEqual(other.tags, ['sample']);
  assert.deepEqual(source.links.map(l => [l.path, l.ambiguous]), [
    ['lab/live.ipynb', false], [null, true], ['sample.md', false],
  ]);
  assert.deepEqual(parseLinks('---\nno closing header\n[[still prose]]'), [
    {target: 'still prose', label: 'still prose'},
  ]);
});
