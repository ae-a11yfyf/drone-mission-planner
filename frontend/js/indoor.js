// Séquenceur intérieur : édition des blocs (unités physiques), calibrage, plafond, calcul du plan.

import { post } from './api.js';
import { $, $$, debounce, readNumber, uid, writeValue } from './util.js';

const TITLES = {
  takeoff: 'Décollage', altitude: 'Altitude', move: 'Déplacement', yaw: 'Rotation', hover: 'Stationnaire', land: 'Atterrissage',
};
const DIRS = { forward: 'Avancer', backward: 'Reculer', left: 'Crabe gauche', right: 'Crabe droite' };
// [clé, libellé, unité | options, min, max, pas]
const FIELDS = {
  takeoff: [['target_z_m', 'Hauteur cible', 'm', 0.1, 10, 0.1], ['vz_ms', 'Vitesse verticale', 'm/s', 0.05, 3, 0.05]],
  altitude: [['target_z_m', 'Hauteur cible', 'm', 0.1, 10, 0.1], ['vz_ms', 'Vitesse verticale', 'm/s', 0.05, 3, 0.05]],
  move: [['direction', 'Direction', DIRS], ['distance_m', 'Distance', 'm', 0.1, 50, 0.1], ['speed_ms', 'Vitesse', 'm/s', 0.05, 5, 0.05]],
  yaw: [['angle_deg', 'Angle (+ = droite)', '°', -180, 180, 5], ['mode', 'Référence', { relative: 'Relatif', absolute: 'Absolu (cap initial = 0°)' }],
    ['rate_dps', 'Vitesse de rotation', '°/s', 5, 360, 5]],
  hover: [['duration_s', 'Durée', 's', 0.1, 120, 0.5]],
  land: [['vz_ms', 'Vitesse de descente', 'm/s', 0.05, 2, 0.05]],
};

const withId = (s) => ({ ...s, id: uid('st') });

export const indoorInitial = (d) => ({
  steps: d.steps.map(withId), calibration: d.calibration, ceiling_m: d.ceiling_m, stepDefaults: d.step_defaults,
  selected: null, plan: null, planError: null,
});

export const sequencePayload = (ind) => ({
  steps: ind.steps.map(({ id, ...step }) => step), calibration: ind.calibration, ceiling_m: ind.ceiling_m,
});

function summary(step) {
  const n = (v, d = 2) => Number(v).toFixed(d);
  switch (step.type) {
    case 'takeoff': case 'altitude': return `→ ${n(step.target_z_m)} m à ${n(step.vz_ms)} m/s`;
    case 'move': return `${DIRS[step.direction]} ${n(step.distance_m)} m à ${n(step.speed_ms)} m/s`;
    case 'yaw': return `${step.angle_deg > 0 ? '+' : ''}${n(step.angle_deg, 0)}°${step.mode === 'absolute' ? ' abs.' : ''} à ${n(step.rate_dps, 0)}°/s`;
    case 'hover': return `${n(step.duration_s, 1)} s`;
    default: return `→ 0,00 m à ${n(step.vz_ms)} m/s, disarm`;
  }
}

const stepDuration = (plan, index) => (plan?.segments ?? [])
  .filter((s) => s.step_index === index).reduce((sum, s) => sum + s.duration, 0);

// --- rendu de la liste des blocs ------------------------------------------------------
function fieldRow(step, [key, label, unit, min, max, stepSize]) {
  const row = document.createElement('label');
  row.className = 'row';
  row.append(label);
  if (typeof unit === 'object') {
    const select = document.createElement('select');
    select.dataset.key = key;
    Object.entries(unit).forEach(([value, text]) => select.append(new Option(text, value)));
    select.value = step[key];
    row.append(select);
    return row;
  }
  const wrap = document.createElement('span');
  const input = Object.assign(document.createElement('input'), { type: 'number', min, max, step: stepSize, value: step[key] });
  input.dataset.key = key;
  wrap.append(input, ` ${unit}`);
  row.append(wrap);
  return row;
}

function itemNode(step, index, selected) {
  const li = document.createElement('li');
  li.className = `seq-item${selected ? ' sel' : ''}`;
  li.dataset.id = step.id;
  const head = document.createElement('div');
  head.className = 'seq-head';
  const num = document.createElement('b');
  num.textContent = String(index + 1);
  const title = document.createElement('div');
  title.className = 'seq-title';
  const tools = document.createElement('div');
  tools.className = 'seq-tools';
  [['up', '↑', 'Monter'], ['down', '↓', 'Descendre'], ['del', '✕', 'Supprimer']].forEach(([act, glyph, tip]) => {
    const b = Object.assign(document.createElement('button'), { type: 'button', textContent: glyph, title: tip });
    b.dataset.act = act;
    if (act === 'del') b.className = 'del';
    tools.append(b);
  });
  head.append(num, title, tools);
  li.append(head);
  if (selected) {
    const body = document.createElement('div');
    body.className = 'seq-body';
    FIELDS[step.type].forEach((f) => body.append(fieldRow(step, f)));
    li.append(body);
  }
  return li;
}

function refreshTitles(ind) {
  $$('#seq-list .seq-item').forEach((li, i) => {
    const step = ind.steps[i];
    const title = li.querySelector('.seq-title');
    const dur = stepDuration(ind.plan, i);
    title.replaceChildren(TITLES[step.type], Object.assign(document.createElement('small'), {
      textContent: `${summary(step)}${dur ? ` · ${dur.toFixed(1)} s` : ''}`,
    }));
    li.querySelectorAll('[data-key]').forEach((el) => writeValue(el, step[el.dataset.key]));
  });
}

let lastStructure = '';

function renderIssues(ind) {
  const items = [
    ...(ind.planError ? [{ level: 'danger', text: ind.planError }] : []),
    ...(ind.plan?.errors ?? []).map((text) => ({ level: 'danger', text })),
    ...(ind.plan?.warnings ?? []),
  ];
  $('#seq-issues').replaceChildren(...items.map((w) => Object.assign(document.createElement('li'), {
    className: w.level === 'danger' ? 'danger' : '', textContent: w.text,
  })));
}

export function renderIndoor(s) {
  const ind = s.indoor;
  const structure = `${ind.steps.map((st) => `${st.id}:${st.type}`).join(',')}|${ind.selected}`;
  if (structure !== lastStructure) {
    lastStructure = structure;
    $('#seq-list').replaceChildren(...ind.steps.map((st, i) => itemNode(st, i, st.id === ind.selected)));
  }
  refreshTitles(ind);
  $('#seq-count').textContent = `(${ind.steps.length})`;
  renderIssues(ind);
  $$('[data-cal]').forEach((el) => writeValue(el, ind.calibration[el.dataset.cal] ?? ''));
  $('#cal-hover-out').textContent = `${ind.calibration.hover_throttle_pct} %`;
  const comp = ind.calibration.battery_comp_pct;
  $('#cal-batt-out').textContent = `${comp > 0 ? '+' : ''}${comp} %`;
  writeValue($('#ceil'), ind.ceiling_m);
  $('#ceil-out').textContent = `${Number(ind.ceiling_m).toFixed(1)} m`;
}

// --- édition -----------------------------------------------------------------------------
/** Action sur un bloc de la liste (supprimer, monter, descendre, sélectionner) → patch d'état. */
function listAction(ind, id, act) {
  const i = ind.steps.findIndex((st) => st.id === id);
  if (act === 'del') return { steps: ind.steps.filter((st) => st.id !== id), selected: ind.selected === id ? null : ind.selected };
  if (act === 'up' || act === 'down') {
    const j = act === 'up' ? i - 1 : i + 1;
    if (j < 0 || j >= ind.steps.length) return {};
    const steps = ind.steps.map((st, k) => (k === i ? ind.steps[j] : k === j ? ind.steps[i] : st));
    return { steps };
  }
  return { selected: ind.selected === id ? null : id };
}

/** Nouveau bloc inséré avant l'atterrissage final (sauf un atterrissage, ajouté en fin). */
function addStep(ind, type) {
  const step = withId(ind.stepDefaults[type]);
  const landIdx = ind.steps.findIndex((st) => st.type === 'land');
  const at = type !== 'land' && landIdx >= 0 ? landIdx : ind.steps.length;
  return { steps: [...ind.steps.slice(0, at), step, ...ind.steps.slice(at)], selected: step.id };
}

function bindSequenceList(setIndoor) {
  const list = $('#seq-list');
  list.addEventListener('click', (e) => {
    const li = e.target.closest('.seq-item');
    if (!li || e.target.closest('.seq-body')) return;
    const act = e.target.closest('[data-act]')?.dataset.act;
    setIndoor((ind) => listAction(ind, li.dataset.id, act));
  });
  list.addEventListener('change', (e) => {
    const key = e.target.dataset.key;
    const id = e.target.closest('.seq-item')?.dataset.id;
    if (!key || !id) return;
    const value = e.target.tagName === 'SELECT' ? e.target.value : readNumber(e.target);
    if (value === null) return;
    setIndoor((ind) => ({ steps: ind.steps.map((st) => (st.id === id ? { ...st, [key]: value } : st)) }));
  });
  $('#seq-add').addEventListener('click', (e) => {
    const type = e.target.closest('[data-add]')?.dataset.add;
    if (type) setIndoor((ind) => addStep(ind, type));
  });
}

function bindCalibration(setIndoor) {
  $$('[data-cal]').forEach((el) => {
    el.addEventListener(el.type === 'range' ? 'input' : 'change', () => {
      const raw = el.tagName === 'SELECT' ? el.value : readNumber(el);
      if (raw === null) return;
      const value = 'int' in el.dataset ? Math.round(raw) : raw;
      setIndoor((ind) => ({ calibration: { ...ind.calibration, [el.dataset.cal]: value } }));
    });
  });
  $('#ceil').addEventListener('input', (e) => {
    const value = readNumber(e.target);
    if (value !== null) setIndoor(() => ({ ceiling_m: value }));
  });
}

/** Recalcul du plan (conversion physique → RC) à chaque modification ; réponses périmées ignorées. */
function startReplanning(store, setIndoor) {
  let seq = 0;
  const replan = debounce(async () => {
    const id = ++seq;
    try {
      const plan = await post('/api/indoor/plan', sequencePayload(store.get().indoor));
      if (id === seq) setIndoor(() => ({ plan, planError: null }));
    } catch (e) {
      if (id === seq) setIndoor(() => ({ plan: null, planError: e.message }));
    }
  }, 150);
  store.subscribe((s, prev) => {
    const a = s.indoor;
    const b = prev.indoor;
    if (a.steps !== b.steps || a.calibration !== b.calibration || a.ceiling_m !== b.ceiling_m) replan();
  });
  replan();
}

export function bindIndoor(store) {
  const setIndoor = (fn) => store.set((s) => ({ indoor: { ...s.indoor, ...fn(s.indoor) } }));
  bindSequenceList(setIndoor);
  bindCalibration(setIndoor);
  startReplanning(store, setIndoor);
}
