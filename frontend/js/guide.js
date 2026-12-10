// Accordéon « Guide de configuration matérielle & Tutoriel » : contenu selon l'onglet actif,
// étapes numérotées, blocs de commandes copiables en un clic.

import { GUIDES } from './guide-content.js';
import { $, toast } from './util.js';

const COPIED_MS = 1600;

/** Texte enrichi sûr : `code` et **gras** → nœuds DOM (jamais d'innerHTML). */
function rich(text) {
  const frag = document.createDocumentFragment();
  text.split(/(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g).filter(Boolean).forEach((part) => {
    if (part.startsWith('`')) frag.append(Object.assign(document.createElement('code'), { textContent: part.slice(1, -1) }));
    else if (part.startsWith('**')) frag.append(Object.assign(document.createElement('strong'), { textContent: part.slice(2, -2) }));
    else if (part.startsWith('*')) frag.append(Object.assign(document.createElement('em'), { textContent: part.slice(1, -1) }));
    else frag.append(part);
  });
  return frag;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = Object.assign(document.createElement('textarea'), { value: text });
    document.body.append(area);
    area.select();
    const ok = document.execCommand('copy'); // repli si l'API presse-papiers est refusée
    area.remove();
    return ok;
  }
}

function codeBlock({ code, caption }) {
  const box = document.createElement('div');
  box.className = 'guide-code';
  const head = document.createElement('div');
  head.className = 'guide-code-head';
  const button = Object.assign(document.createElement('button'), { type: 'button', className: 'guide-copy', textContent: 'Copier' });
  button.addEventListener('click', async () => {
    const ok = await copyText(code);
    if (!ok) {
      toast('Copie impossible : sélectionnez le texte manuellement.', 'error');
      return;
    }
    button.textContent = 'Copié ✓';
    button.classList.add('done');
    setTimeout(() => { button.textContent = 'Copier'; button.classList.remove('done'); }, COPIED_MS);
  });
  head.append(Object.assign(document.createElement('span'), { textContent: caption ?? 'Commandes' }), button);
  const pre = Object.assign(document.createElement('pre'), { textContent: code });
  box.append(head, pre);
  return box;
}

function block(b) {
  if (b.code !== undefined) return codeBlock(b);
  if (b.ul) {
    const ul = document.createElement('ul');
    b.ul.forEach((item) => { const li = document.createElement('li'); li.append(rich(item)); ul.append(li); });
    return ul;
  }
  if (b.note) {
    const note = document.createElement('p');
    note.className = `guide-note ${b.level ?? ''}`;
    note.append(rich(b.note));
    return note;
  }
  const p = document.createElement('p');
  p.append(rich(b.p));
  return p;
}

function renderGuide(key) {
  const guide = GUIDES[key];
  const intro = document.createElement('p');
  intro.className = 'guide-intro';
  intro.append(rich(guide.intro));
  const steps = document.createElement('ol');
  steps.className = 'guide-steps';
  guide.steps.forEach((step, i) => {
    const li = document.createElement('li');
    const head = document.createElement('h4');
    head.append(Object.assign(document.createElement('span'), { className: 'guide-num', textContent: String(i + 1) }), step.title);
    li.append(head, ...step.blocks.map(block));
    steps.append(li);
  });
  $('#guide-body').replaceChildren(intro, steps);
  $('#guide-mode').textContent = guide.label;
}

const guideKey = (s) => (s.workspace === 'indoor' ? 'indoor' : s.vehicle);

export function bindGuide(store) {
  const toggle = $('#guide-toggle');
  const panel = $('#guide-panel');
  let shown = null;

  const setOpen = (open) => {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    document.body.classList.toggle('guide-open', open);
  };
  toggle.addEventListener('click', () => setOpen(panel.hidden));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !panel.hidden) setOpen(false); });

  const sync = (s) => {
    const key = guideKey(s);
    if (key !== shown) {
      shown = key;
      renderGuide(key);
      $('#guide-body').scrollTop = 0;
    }
  };
  store.subscribe(sync);
  sync(store.get());
}
