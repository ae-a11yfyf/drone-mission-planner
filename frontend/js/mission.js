// Opérations pures sur la mission : chaque fonction renvoie un « patch » d'état neuf.

import { uid } from './util.js';

export const newWaypoint = (lat, lon, agl) => ({
  id: uid('wp'), lat, lon, agl, hold_s: 0, photo: false, poi_id: null,
});

export const newPoi = (lat, lon) => ({ id: uid('poi'), lat, lon, height: 0 });

export function insertWaypoint(state, wp, index = state.waypoints.length) {
  const list = state.waypoints;
  return { waypoints: [...list.slice(0, index), wp, ...list.slice(index)], selected: { kind: 'wp', id: wp.id } };
}

export const updateWaypoint = (state, id, changes) => ({
  waypoints: state.waypoints.map((w) => (w.id === id ? { ...w, ...changes } : w)),
});

export const updateAllWaypoints = (state, changes) => ({
  waypoints: state.waypoints.map((w) => ({ ...w, ...changes })),
});

export const removeWaypoint = (state, id) => ({
  waypoints: state.waypoints.filter((w) => w.id !== id),
  selected: state.selected?.id === id ? null : state.selected,
});

export const updatePoi = (state, id, changes) => ({
  pois: state.pois.map((p) => (p.id === id ? { ...p, ...changes } : p)),
});

export const removePoi = (state, id) => ({
  pois: state.pois.filter((p) => p.id !== id),
  waypoints: state.waypoints.map((w) => (w.poi_id === id ? { ...w, poi_id: null } : w)),
  selected: state.selected?.id === id ? null : state.selected,
});

export const waypointsFromPoints = (points, agl) => points.map((p) => newWaypoint(p.lat, p.lon, agl));

/** Corps de requête attendu par l'API (identifiants internes retirés). */
export function toMissionPayload(state) {
  return {
    vehicle: state.vehicle,
    fixed_wing: state.fixed_wing,
    home: state.home,
    waypoints: state.waypoints.map(({ lat, lon, agl, hold_s, photo, poi_id }) => ({ lat, lon, agl, hold_s, photo, poi_id })),
    pois: state.pois.map(({ id, lat, lon, height }) => ({ id, lat, lon, height })),
    settings: state.settings,
    battery: state.battery,
  };
}

// Entrées dont dépend l'analyse serveur (profil, batterie, trajectoire lissée…).
const ANALYSIS_INPUTS = ['waypoints', 'home', 'pois', 'settings', 'battery', 'vehicle', 'fixed_wing'];

export const analysisInputs = (s) => Object.fromEntries(ANALYSIS_INPUTS.map((k) => [k, s[k]]));

/** L'analyse affichée correspond-elle exactement à l'état courant ? */
export const analysisFresh = (s) => s.analysisStatus === 'ok' && Boolean(s.analysis)
  && Boolean(s.analysisFor) && ANALYSIS_INPUTS.every((k) => s.analysisFor[k] === s[k]);

export const missionChanged = (s, prev) =>
  s.waypoints !== prev.waypoints || s.home !== prev.home || s.pois !== prev.pois
  || s.settings !== prev.settings || s.battery !== prev.battery
  || s.vehicle !== prev.vehicle || s.fixed_wing !== prev.fixed_wing;
