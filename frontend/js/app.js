// Point d'entrée de l'interface : état initial, câblage carte / outils / panneaux / FC.

import { api, post } from './api.js';
import { bindAnalysis } from './analysis.js';
import { createDrawController } from './draw.js';
import { bindEditors, renderEditors } from './editor.js';
import { bindFc, renderFc } from './fc.js';
import { bindGuide } from './guide.js';
import { bindIndoor, indoorInitial, renderIndoor } from './indoor.js';
import { bindIndoorRun } from './indoor-run.js';
import { createIndoorViews } from './indoor-views.js';
import { bindKeyboard } from './keyboard.js';
import { createMapView } from './map.js';
import {
  insertWaypoint, newPoi, newWaypoint, removePoi, removeWaypoint, updatePoi, updateWaypoint, waypointsFromPoints,
} from './mission.js';
import { bindSettings, renderPanels } from './panels.js';
import { createProfile } from './profile.js';
import { bindProfiles } from './profiles.js';
import { bindSearch } from './search.js';
import { createStore } from './store.js';
import { $, $$, armConfirm, bindMenu, debounce, toast } from './util.js';
import { bindVehicle, configFromPreset, renderVehicle } from './vehicle.js';
import { bindWaypointList, renderWaypointList } from './wplist.js';

const MODES = ['points', 'freehand', 'polygon', 'rect', 'poi', 'home'];
const SURVEY_DEFAULTS = { spacing_m: 30, angle_deg: 0 };

// Profils par défaut servis par le backend (source unique de vérité).
let vehicles;
let indoorDefaults;
try {
  [vehicles, indoorDefaults] = await Promise.all([api('/api/vehicles'), api('/api/indoor/defaults')]);
} catch (e) {
  document.body.insertAdjacentHTML('afterbegin', '<div class="fatal" role="alert"></div>');
  document.querySelector('.fatal').textContent = `Démarrage impossible : ${e.message}. Fermez puis relancez Drone Mission Planner.`;
  throw e;
}
const { presets, rules, fixed_wing_defaults: fixedWingDefaults } = vehicles;

const baseState = {
  workspace: 'outdoor', // 'outdoor' (GPS, carte) | 'indoor' (séquenceur sans GPS)
  indoor: indoorInitial(indoorDefaults),
  vehicle: 'multirotor',
  vehicleMemory: {},
  mode: 'points',
  home: null,
  waypoints: [],
  pois: [],
  survey: null,
  selected: null,
  settings: { safety_margin_m: 20, end_action: 'rth', land_after_rth: true, repeat_count: 0, photo_trigger_dist_m: 0, inav_alt_mode: 'relative' },
  battery: {},
  defaults: { agl: 30, epsilon_m: 8 },
  fixed_wing: fixedWingDefaults,
  analysis: null,
  analysisFor: null,
  analysisStatus: 'idle',
  analysisError: null,
  fc: { connected: false, busy: false, uploading: false, port: null, identity: null, gps: null, wp_info: null },
  base: 'ign-ortho',
  relief: false,
};
const store = createStore({ ...baseState, ...configFromPreset(presets.multirotor, baseState) });
const commit = (patch) => store.set(patch, { history: true });

// --- Quadrillage -------------------------------------------------------------
async function generateSurvey() {
  const { survey } = store.get();
  if (!survey) return;
  try {
    const { points } = await post('/api/geo/survey', survey);
    // Réponse périmée (annulation, polygone retiré, paramètre modifié entre-temps) : ignorée.
    if (store.get().survey !== survey) return;
    store.set((s) => ({ waypoints: waypointsFromPoints(points, s.defaults.agl), selected: null }));
  } catch (e) {
    toast(e.message, 'error');
  }
}
const regenerateSurvey = debounce(generateSurvey, 200);

// --- Carte ------------------------------------------------------------------
function nearestSegment(map, waypoints, latlng) {
  const p = map.latLngToContainerPoint(latlng);
  const pts = waypoints.map((w) => map.latLngToContainerPoint([w.lat, w.lon]));
  let best = { index: waypoints.length, d: Infinity };
  for (let i = 0; i < pts.length - 1; i += 1) {
    const d = L.LineUtil.pointToSegmentDistance(p, pts[i], pts[i + 1]);
    if (d < best.d) best = { index: i + 1, d };
  }
  return best.index;
}

function removeSelected() {
  const { selected } = store.get();
  if (selected?.kind === 'wp') commit((s) => removeWaypoint(s, selected.id));
  if (selected?.kind === 'poi') commit((s) => removePoi(s, selected.id));
}

let draw = null;
const view = createMapView({
  onSelect: (selected) => store.set({ selected }),
  onMoveWaypoint: (id, lat, lon) => commit((s) => updateWaypoint(s, id, { lat, lon })),
  onRemoveSelected: removeSelected,
  onMovePoi: (id, lat, lon) => commit((s) => updatePoi(s, id, { lat, lon })),
  onMoveHome: (lat, lon) => commit({ home: { lat, lon } }),
  onMoveVertex: (i, lat, lon) => {
    commit((s) => ({ survey: { ...s.survey, polygon: s.survey.polygon.map((p, j) => (j === i ? { lat, lon } : p)) } }));
    regenerateSurvey();
  },
  onPathClick: (latlng) => {
    if (draw?.mode !== 'points') return;
    const s = store.get();
    const index = nearestSegment(view.map, s.waypoints, latlng);
    commit(insertWaypoint(s, newWaypoint(latlng.lat, latlng.lng, s.defaults.agl), index));
  },
});

function setMode(mode) {
  draw.setMode(mode);
  store.set({ mode });
}

draw = createDrawController(view, {
  addWaypoint: ({ lat, lon }) => commit((s) => insertWaypoint(s, newWaypoint(lat, lon, s.defaults.agl))),
  addPoi: ({ lat, lon }) => {
    const poi = newPoi(lat, lon);
    commit((s) => ({ pois: [...s.pois, poi], selected: { kind: 'poi', id: poi.id } }));
    setMode('points');
  },
  setHome: (home) => {
    commit({ home });
    setMode('points');
  },
  freehandDone: async (points, minEpsilonM) => {
    try {
      const s = store.get();
      const epsilon = Math.min(500, Math.max(s.defaults.epsilon_m, minEpsilonM));
      const res = await post('/api/geo/simplify', { points, epsilon_m: epsilon });
      commit((st) => ({ waypoints: [...st.waypoints, ...waypointsFromPoints(res.points, st.defaults.agl)] }));
      toast(`${res.input_count} points dessinés → ${res.points.length} waypoints`, 'success');
    } catch (e) {
      toast(e.message, 'error');
    }
  },
  polygonDone: (polygon) => {
    commit({ survey: { polygon, ...(store.get().survey ?? SURVEY_DEFAULTS), polygon } });
    generateSurvey();
    setMode('points');
  },
});

// --- Profil ------------------------------------------------------------------
const profile = createProfile($('#profile-chart'), {
  onHover: (lat, lon) => view.showCursor(lat, lon),
  onLeave: () => view.hideCursor(),
});

// --- Barre d'outils, fonds de carte, actions -------------------------------
$$('#tools button').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
$$('#layers [data-layer]').forEach((b) => b.addEventListener('click', () => store.set({ base: b.dataset.layer })));
$('#layers [data-overlay]').addEventListener('click', () => store.set((s) => ({ relief: !s.relief })));
$('#btn-undo').addEventListener('click', () => store.undo());
$('#btn-redo').addEventListener('click', () => store.redo());
$('#btn-fit').addEventListener('click', () => view.fit(store.get()));
// Menus déroulants : « Exporter » (actions câblées dans fc.js) et fond de carte.
bindMenu($('#btn-export'), $('#export-menu .menu-list'));
bindMenu($('#btn-layers'), $('#layers'));
const LAYER_NAMES = { 'ign-ortho': 'Satellite', 'ign-plan': 'Plan IGN', osm: 'OSM' };

armConfirm($('#btn-clear'), 'Confirmer ?', () => {
  commit({ waypoints: [], pois: [], survey: null, home: null, selected: null });
  toast('Mission effacée — Ctrl+Z pour annuler');
});

bindKeyboard({
  store, modes: MODES, setMode, removeSelected,
  finishPolygon: () => draw.finishPolygon(),
  fit: () => view.fit(store.get()),
});

// --- Rendu ---------------------------------------------------------------------
const MAP_KEYS = ['waypoints', 'pois', 'home', 'survey', 'selected', 'settings', 'battery', 'vehicle', 'fixed_wing',
  'analysis', 'analysisStatus'];

function render(s, prev) {
  if (!prev || MAP_KEYS.some((k) => s[k] !== prev[k])) view.render(s);
  if (!prev || s.base !== prev.base) view.setBase(s.base);
  if (!prev || s.relief !== prev.relief) view.setRelief(s.relief);
  if (!prev || s.analysis !== prev.analysis || s.settings !== prev.settings) profile.update(s.analysis, s.settings.safety_margin_m);
  $$('#tools button').forEach((b) => b.classList.toggle('active', b.dataset.mode === s.mode));
  $$('#layers [data-layer]').forEach((b) => b.classList.toggle('active', b.dataset.layer === s.base));
  $('#layers [data-overlay]').classList.toggle('active', s.relief);
  $('#layer-label').textContent = LAYER_NAMES[s.base] + (s.relief ? ' + relief' : '');
  renderVehicle(s, presets, rules);
  if (s.workspace === 'indoor') {
    renderIndoor(s);
    const ind = s.indoor;
    const pind = prev?.indoor;
    if (!prev || prev.workspace !== 'indoor' || ind.plan !== pind.plan || ind.selected !== pind.selected
      || ind.ceiling_m !== pind.ceiling_m) indoorViews.update(ind.plan, ind);
  }
  renderPanels(s);
  renderEditors(s);
  renderWaypointList(s, prev);
  renderFc(s);
}

// --- Séquenceur intérieur -------------------------------------------------------
const indoorViews = createIndoorViews({
  onSelectStep: (index) => store.set((s) => ({ indoor: { ...s.indoor, selected: s.indoor.steps[index]?.id ?? null } })),
});

store.subscribe(render);
bindVehicle(store, presets);
bindIndoor(store);
bindIndoorRun(store, indoorViews);
bindGuide(store);
bindSettings(store);
bindEditors(store, { regenerateSurvey });
bindAnalysis(store);
bindFc(store);
bindProfiles(store);
bindSearch(view);
bindWaypointList(store, view);
setMode('points');
render(store.get(), null);
