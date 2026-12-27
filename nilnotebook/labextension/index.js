import { INotebookTracker } from '@jupyterlab/notebook';
import { linkIcon } from '@jupyterlab/ui-components';
import { Widget } from '@lumino/widgets';
import { indexNotes } from './links.js';
import { languageOf, readCatalog, withLanguage } from './catalog.js';

function element(tag, className, text) {
  const el = document.createElement(tag);
  el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function action(text, onClick, className = 'nil-note-item') {
  const button = element('button', className, text);
  button.type = 'button';
  button.addEventListener('click', onClick);
  return button;
}

function attachPicker(panel) {
  const widget = new Widget();
  widget.addClass('nil-cell-picker');
  const picker = element('select', 'nil-language');
  picker.setAttribute('aria-label', 'NIL cell language');
  const placeholder = new Option('Language', '');
  placeholder.disabled = true;
  picker.add(placeholder);
  for (const name of ['Python', 'Ny', 'Matrix', 'NIL']) {
    picker.add(new Option(name, name.toLowerCase()));
  }
  widget.node.append(picker);
  if (!panel.toolbar.insertAfter('cellType', 'nil-language', widget)) {
    panel.toolbar.insertItem(1, 'nil-language', widget);
  }
  const notebook = panel.content;
  const session = panel.sessionContext;
  let cell;
  const update = () => {
    const isNil = session.session?.kernel?.name === 'nilnotebook';
    widget.setHidden(!isNil);
    const language = cell?.type === 'code' ? languageOf(cell.sharedModel.getSource()) : null;
    picker.disabled = !language;
    picker.value = language ?? '';
    picker.title = language ? 'Change the active cell language' : 'Select a supported code cell';
  };
  const active = () => {
    cell?.contentChanged.disconnect(update);
    cell = notebook.activeCell?.model;
    cell?.contentChanged.connect(update);
    update();
  };
  picker.onchange = () => {
    if (!cell || picker.disabled) return;
    const shared = cell.sharedModel;
    shared.setSource(withLanguage(shared.getSource(), picker.value));
    notebook.activeCell.editor?.focus();
  };
  notebook.activeCellChanged.connect(active);
  session.kernelChanged.connect(update);
  session.ready.then(() => { if (!widget.isDisposed) active(); });
  widget.disposed.connect(() => {
    notebook.activeCellChanged.disconnect(active);
    session.kernelChanged.disconnect(update);
    cell?.contentChanged.disconnect(update);
  });
  active();
}

class Notes extends Widget {
  constructor(app) {
    super();
    this.app = app;
    this.id = 'nil-linked-notes';
    this.title.caption = 'Linked notes';
    this.title.icon = linkIcon;
    this.addClass('nil-notes');
    this.entries = [];
    const header = element('header', 'nil-notes-header');
    this.refresh = action('Index workspace', () => this.load(), 'nil-refresh');
    header.append(element('h2', '', 'Linked notes'), this.refresh);
    this.search = element('input', 'nil-note-search');
    this.search.type = 'search';
    this.search.placeholder = 'Search notes or #tags';
    this.search.setAttribute('aria-label', this.search.placeholder);
    this.search.oninput = () => this.draw();
    this.status = element('p', 'nil-note-status',
      'Index saved Markdown and notebook prose in this Jupyter root. Nothing is executed.');
    this.status.setAttribute('role', 'status');
    this.results = element('div', 'nil-note-results');
    this.node.append(header, this.search, this.status, this.results);
    app.shell.currentChanged?.connect(() => this.draw());
  }

  async load() {
    if (this.refresh.disabled) return;
    this.refresh.disabled = true;
    this.status.textContent = 'Reading saved notes…';
    try {
      const {notes, skipped, limited} = await readCatalog(this.app.serviceManager.contents);
      this.entries = indexNotes(notes).map((note, i) => ({
        ...note, body: notes[i].markdown.toLowerCase()
      }));
      this.entries.sort((a, b) => a.title.localeCompare(b.title));
      this.refresh.textContent = 'Refresh';
      this.status.textContent = [
        notes.length + ' indexed', skipped && skipped + ' skipped', limited && 'partial index'
      ].filter(Boolean).join(' · ');
      this.draw();
    } catch (error) {
      this.status.textContent = 'Could not read the workspace. ' + error.message;
    } finally {
      this.refresh.disabled = false;
    }
  }

  open(path) {
    this.app.commands.execute('docmanager:open', {path}).catch(error => {
      this.status.textContent = 'Could not open the note. ' + error.message;
    });
  }

  draw() {
    const box = this.results;
    box.replaceChildren();
    if (!this.entries.length) return;
    const heading = text => box.append(element('h3', '', text));
    const link = (path, label) => {
      const button = action(label, () => this.open(path));
      button.title = path;
      button.append(element('small', '', path));
      box.append(button);
    };
    const active = this.app.shell.currentWidget?.context?.path;
    const current = this.entries.find(note => note.path === active);
    const q = this.search.value.trim().toLowerCase();
    if (current && !q) {
      box.append(element('h4', 'nil-active-note', current.title));
      for (const tag of current.tags) {
        box.append(action('#' + tag, () => {
          this.search.value = '#' + tag;
          this.draw();
        }, 'nil-tag'));
      }
      heading('Links · ' + current.links.length);
      for (const ref of current.links) {
        if (ref.path) link(ref.path, ref.label);
        else box.append(element('p', 'nil-unresolved',
          ref.label + (ref.ambiguous ? ' · ambiguous' : ' · missing')));
      }
      heading('Backlinks · ' + current.backlinks.length);
      for (const path of current.backlinks) {
        link(path, this.entries.find(note => note.path === path).title);
      }
    }
    const matches = this.entries.filter(note => q.startsWith('#')
      ? note.tags.some(tag => tag.toLowerCase().startsWith(q.slice(1)))
      : [note.title.toLowerCase(), note.path.toLowerCase(), note.body].some(text => text.includes(q)));
    heading((q ? 'Matches' : 'Workspace') + ' · ' + matches.length);
    for (const note of matches) link(note.path, note.title);
  }
}

export default {
  id: '@exec-software/nilnotebook:tools',
  autoStart: true,
  requires: [INotebookTracker],
  activate(app, tracker) {
    const notes = new Notes(app);
    app.shell.add(notes, 'left', {rank: 405});
    app.commands.addCommand('nilnotebook:notes', {
      label: 'Show linked notes',
      execute: () => app.shell.activateById(notes.id)
    });
    tracker.forEach(attachPicker);
    tracker.widgetAdded.connect((_, panel) => attachPicker(panel));
  }
};
