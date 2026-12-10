// Panneaux de la barre latérale : statistiques, batterie, alertes, réglages mission et LiPo.

import { $, fmtDistance, fmtDuration, readNumber, writeValue } from './util.js';

// [sélecteur, groupe d'état, clé, entier ?]
const SETTINGS_FIELDS = [
  ['#set-margin', 'settings', 'safety_margin_m'],
  ['#set-trigdist', 'settings', 'photo_trigger_dist_m'],
  ['#set-end', 'settings', 'end_action'],
  ['#set-land', 'settings', 'land_after_rth'],
  ['#set-repeat', 'settings', 'repeat_count', true],
  ['#set-altmode', 'settings', 'inav_alt_mode'],
  ['#bat-cap', 'battery', 'capacity_mah'],
  ['#bat-current', 'battery', 'avg_current_a'],
  ['#bat-speed', 'battery', 'speed_ms'],
  ['#bat-climb', 'battery', 'climb_rate_ms'],
  ['#def-agl', 'defaults', 'agl'],
  ['#def-eps', 'defaults', 'epsilon_m'],
  ['#fw-stall', 'fixed_wing', 'stall_speed_ms'],
  ['#fw-bank', 'fixed_wing', 'bank_angle_deg'],
  ['#fw-climb', 'fixed_wing', 'max_climb_deg'],
  ['#fw-dive', 'fixed_wing', 'max_dive_deg'],
  ['#fw-radius', 'fixed_wing', 'loiter_radius_m'],
  ['#fw-dir', 'fixed_wing', 'loiter_direction'],
];
const END_LABELS = { rth: 'RTH inclus', loiter: 'hors orbite finale', land: 'atterrissage inclus' };

function readField(el, integer) {
  if (el.type === 'checkbox') return el.checked;
  if (el.tagName === 'SELECT') return el.value;
  const v = readNumber(el);
  return v !== null && integer ? Math.round(v) : v;
}

export function bindSettings(store) {
  SETTINGS_FIELDS.forEach(([sel, group, key, integer]) => {
    const el = $(sel);
    const evt = el.type === 'range' ? 'input' : 'change';
    el.addEventListener(evt, () => {
      const value = readField(el, integer);
      if (value === null) return;
      store.set((s) => ({ [group]: { ...s[group], [key]: value } }));
    });
  });
}

function renderSettings(s) {
  SETTINGS_FIELDS.forEach(([sel, group, key]) => writeValue($(sel), s[group][key]));
  $('#set-margin-out').textContent = `+${s.settings.safety_margin_m} m`;
  $('#row-land').hidden = s.settings.end_action !== 'rth';
  const passes = 1 + (s.settings.repeat_count || 0);
  $('.battery-head span').textContent = `Batterie (${END_LABELS[s.settings.end_action]}${passes > 1 ? `, ${passes} passages` : ''})`;
}

function renderBattery(s) {
  const b = s.analysisStatus === 'error' ? null : s.analysis?.battery; // jamais de chiffres périmés après une erreur
  const card = $('#card-stats');
  const fill = $('#bat-fill');
  const limit = s.battery.alert_ratio;
  $('#bat-limit').style.left = `${limit * 100}%`;
  if (!b) {
    ['#st-distance', '#st-time', '#bat-pct'].forEach((sel) => { $(sel).textContent = '—'; });
    $('#bat-mah').textContent = '— mAh';
    $('#bat-rth').textContent = 'Pire RTH —';
    fill.style.width = '0';
    card.classList.remove('alert');
    return;
  }
  const ratio = Math.max(b.used_ratio, b.worst_rth_ratio);
  $('#st-distance').textContent = fmtDistance(b.total_distance_m);
  $('#st-time').textContent = fmtDuration(b.flight_time_s);
  $('#bat-pct').textContent = `${Math.round(ratio * 100)} %`;
  $('#bat-mah').textContent = `${Math.round(b.consumption_mah)} / ${s.battery.capacity_mah} mAh`;
  const crit = b.critical_wp_index == null ? '' : ` (pt ${b.critical_wp_index + 1})`;
  $('#bat-rth').textContent = `Pire RTH ${Math.round(b.worst_rth_ratio * 100)} %${crit}`;
  fill.style.width = `${Math.min(100, ratio * 100)}%`;
  fill.className = `gauge-fill${b.alert ? ' alert' : ratio > limit * 0.85 ? ' warn' : ''}`;
  card.classList.toggle('alert', b.alert);
}

function renderWarnings(s) {
  const list = $('#warnings');
  const warnings = s.analysisStatus === 'error'
    ? [{ level: 'danger', text: `Analyse impossible : ${s.analysisError}` }]
    : (s.analysis?.warnings ?? []);
  list.replaceChildren(...warnings.map((w) => {
    const li = document.createElement('li');
    li.textContent = w.blocking ? `Bloquant — ${w.text}` : w.text;
    if (w.level === 'danger') li.className = 'danger';
    return li;
  }));
}

export function renderPanels(s) {
  $('#st-count').textContent = String(s.waypoints.length);
  renderSettings(s);
  renderBattery(s);
  renderWarnings(s);
  const status = $('#profile-status');
  const a = s.analysis;
  status.textContent = s.analysisStatus === 'loading' ? 'Calcul du relief…'
    : a ? `Relief : ${a.elevation_sources.join(', ') || 'indisponible'} · garde min. ${a.profile.min_clearance_m ?? '—'} m` : '';
}
