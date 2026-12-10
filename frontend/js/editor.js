// Éditeurs contextuels : waypoint sélectionné, POI sélectionné, paramètres du quadrillage.

import { $, readNumber, writeValue } from './util.js';
import { analysisFresh, removePoi, removeWaypoint, updateAllWaypoints, updatePoi, updateWaypoint } from './mission.js';

const selectedWp = (s) => (s.selected?.kind === 'wp' ? s.waypoints.find((w) => w.id === s.selected.id) : null);
const selectedPoi = (s) => (s.selected?.kind === 'poi' ? s.pois.find((p) => p.id === s.selected.id) : null);

export function bindEditors(store, { regenerateSurvey }) {
  const editWp = (changes) => {
    const wp = selectedWp(store.get());
    if (wp) store.set((s) => updateWaypoint(s, wp.id, changes), { history: true });
  };
  const num = (sel, key) => $(sel).addEventListener('change', (e) => {
    const v = readNumber(e.target);
    if (v !== null) editWp({ [key]: key === 'hold_s' ? Math.round(v) : v });
  });
  num('#wp-agl', 'agl');
  num('#wp-hold', 'hold_s');
  $('#wp-photo').addEventListener('change', (e) => editWp({ photo: e.target.checked }));
  $('#wp-poi').addEventListener('change', (e) => editWp({ poi_id: e.target.value || null }));
  $('#wp-delete').addEventListener('click', () => {
    const wp = selectedWp(store.get());
    if (wp) store.set((s) => removeWaypoint(s, wp.id), { history: true });
  });
  $('#wp-apply-all').addEventListener('click', () => {
    const wp = selectedWp(store.get());
    if (wp) store.set((s) => updateAllWaypoints(s, { agl: wp.agl, poi_id: wp.poi_id }), { history: true });
  });

  $('#poi-height').addEventListener('change', (e) => {
    const poi = selectedPoi(store.get());
    const v = readNumber(e.target);
    if (poi && v !== null) store.set((s) => updatePoi(s, poi.id, { height: v }), { history: true });
  });
  $('#poi-delete').addEventListener('click', () => {
    const poi = selectedPoi(store.get());
    if (poi) store.set((s) => removePoi(s, poi.id), { history: true });
  });
  $('#poi-target-all').addEventListener('click', () => {
    const poi = selectedPoi(store.get());
    if (poi) store.set((s) => updateAllWaypoints(s, { poi_id: poi.id }), { history: true });
  });

  const surveyParam = (key, value) => {
    const { survey } = store.get();
    if (!survey || value === null) return;
    store.set({ survey: { ...survey, [key]: value } });
    regenerateSurvey();
  };
  $('#sv-spacing').addEventListener('change', (e) => surveyParam('spacing_m', readNumber(e.target)));
  $('#sv-angle').addEventListener('input', (e) => {
    $('#sv-angle-out').textContent = `${e.target.value}°`;
    surveyParam('angle_deg', readNumber(e.target));
  });
  $('#sv-remove').addEventListener('click', () => store.set({ survey: null }, { history: true }));
}

function renderPoiOptions(select, pois, value) {
  const wanted = ['', ...pois.map((p) => p.id)].join('|');
  if (select.dataset.ids !== wanted) {
    select.dataset.ids = wanted;
    select.replaceChildren(new Option('Aucun (cap libre)', ''), ...pois.map((p, i) => new Option(`POI ${i + 1}`, p.id)));
  }
  select.value = value ?? '';
}

function renderFacts(dl, info) {
  if (!info) {
    dl.replaceChildren();
    return;
  }
  const rows = [
    ['Sol', `${info.terrain_m} m`],
    ['Altitude AMSL', `${info.amsl_m} m`],
    ['Relative départ', `${info.rel_home_m} m`],
    ['Hauteur effective', `${info.height_m} m`],
    ...(info.poi_heading_deg == null ? [] : [['Cap vers POI', `${info.poi_heading_deg}°`], ['Inclinaison caméra', `${info.gimbal_pitch_deg}°`]]),
  ];
  dl.replaceChildren(...rows.flatMap(([k, v]) => {
    const dt = document.createElement('dt');
    const dd = document.createElement('dd');
    dt.textContent = k;
    dd.textContent = v;
    return [dt, dd];
  }));
}

export function renderEditors(s) {
  const wp = selectedWp(s);
  $('#card-wp').hidden = !wp;
  if (wp) {
    const index = s.waypoints.indexOf(wp);
    $('#wp-title').textContent = `#${index + 1}`;
    writeValue($('#wp-agl'), wp.agl);
    writeValue($('#wp-hold'), wp.hold_s);
    writeValue($('#wp-photo'), wp.photo);
    renderPoiOptions($('#wp-poi'), s.pois, wp.poi_id);
    const info = analysisFresh(s) ? s.analysis.waypoints[index] ?? null : null;
    renderFacts($('#wp-facts'), info);
  }

  const poi = selectedPoi(s);
  $('#card-poi').hidden = !poi;
  if (poi) writeValue($('#poi-height'), poi.height);

  $('#card-survey').hidden = !s.survey;
  if (s.survey) {
    writeValue($('#sv-spacing'), s.survey.spacing_m);
    writeValue($('#sv-angle'), s.survey.angle_deg);
    $('#sv-angle-out').textContent = `${s.survey.angle_deg}°`;
  }
}
