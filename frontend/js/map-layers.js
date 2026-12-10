// Fonds de carte (IGN, OSM, relief) et couches de tracé de la mission (trajet, orbites, POI, polygone).

import { analysisFresh } from './mission.js';

const IGN_WMTS = 'https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0'
  + '&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}';
const IGN_ATTR = '© <a href="https://www.geoportail.gouv.fr/" target="_blank">IGN Géoplateforme</a>';
const COLORS = { path: '#2563EB', poi: '#D97706', survey: '#2563EB', loiter: '#7C5CD6', casing: '#FFFFFF' };
// Liseré blanc sous la trajectoire : lisible aussi bien sur l'orthophoto que sur le plan clair.
const CASING_STYLE = { color: COLORS.casing, weight: 7, opacity: 0.85, interactive: false, lineJoin: 'round' };
const PATH_STYLE = { weight: 3, opacity: 0.95, dashArray: null };
const RAW_PATH_STYLE = { weight: 1.5, opacity: 0.5, dashArray: '3 6' }; // tracé brut sous la trajectoire lissée
const LOITER_STYLE = { color: COLORS.loiter, weight: 1.5, opacity: 0.9, fillOpacity: 0.06, dashArray: '5 5' };
const POI_LINE_STYLE = { color: COLORS.poi, weight: 1.5, opacity: 0.85, dashArray: '4 6', interactive: false };

const ignLayer = (layer, format, style = 'normal', extra = {}) => L.tileLayer(
  `${IGN_WMTS}&LAYER=${layer}&STYLE=${style}&FORMAT=${format}`,
  { attribution: IGN_ATTR, maxZoom: 21, maxNativeZoom: 19, ...extra },
);

const BASES = {
  'ign-ortho': () => ignLayer('ORTHOIMAGERY.ORTHOPHOTOS', 'image/jpeg'),
  'ign-plan': () => ignLayer('GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2', 'image/png'),
  osm: () => L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a>',
    maxZoom: 21, maxNativeZoom: 19,
  }),
};

export function createBaseLayers(map) {
  const cache = {};
  let base = null;
  const relief = ignLayer('ELEVATION.ELEVATIONGRIDCOVERAGE.SHADOW', 'image/png', 'estompage_grayscale',
    { opacity: 0.45, maxNativeZoom: 15 });
  return {
    setBase(id) {
      if (!BASES[id]) return;
      cache[id] ??= BASES[id]();
      if (base) map.removeLayer(base);
      base = cache[id].addTo(map);
      base.bringToBack();
    },
    setRelief(on) {
      if (on) relief.addTo(map);
      else map.removeLayer(relief);
    },
  };
}

/** Couches vectorielles, créées dans l'ordre d'empilement (la première est dessous). */
export const createOverlays = (map) => ({
  casing: L.polyline([], CASING_STYLE).addTo(map),
  legs: L.polyline([], { color: COLORS.path, weight: 2, opacity: 0.7, dashArray: '6 7', interactive: false }).addTo(map),
  path: L.polyline([], { color: COLORS.path, weight: 3, opacity: 0.95, interactive: false }).addTo(map),
  pathHit: L.polyline([], { weight: 18, opacity: 0, bubblingMouseEvents: false }).addTo(map),
  poiLines: L.layerGroup().addTo(map),
  loiters: L.layerGroup().addTo(map),
  smooth: L.polyline([], { color: COLORS.path, weight: 3, opacity: 0.95, interactive: false }).addTo(map),
  survey: L.polygon([], { color: COLORS.survey, weight: 1.5, fillOpacity: 0.07, dashArray: '4 4', interactive: false }).addTo(map),
});

export function setPathPoints(layers, pts) {
  layers.path.setLatLngs(pts);
  layers.casing.setLatLngs(pts);
}

function renderPoiLines(layers, s) {
  const pois = new Map(s.pois.map((p) => [p.id, p]));
  s.waypoints.filter((w) => pois.has(w.poi_id)).forEach((w) => {
    const p = pois.get(w.poi_id);
    L.polyline([[w.lat, w.lon], [p.lat, p.lon]], POI_LINE_STYLE).addTo(layers.poiLines);
  });
}

// Aile volante : trajectoire lissée (rayon de virage réel) + cercles d'orbite.
function renderFixedWing(layers, s) {
  const fresh = analysisFresh(s) && s.analysis.fixed_wing;
  layers.smooth.setLatLngs(fresh ? s.analysis.fixed_wing.smooth_path : []);
  if (fresh) layers.casing.setLatLngs(s.analysis.fixed_wing.smooth_path);
  layers.path.setStyle(fresh ? RAW_PATH_STYLE : PATH_STYLE);
  layers.loiters.clearLayers();
  const radius = s.fixed_wing.loiter_radius_m;
  const last = s.waypoints.length - 1;
  const arrow = s.fixed_wing.loiter_direction === 'cw' ? '↻' : '↺';
  s.waypoints.forEach((w, i) => {
    const orbit = w.hold_s > 0 || (i === last && s.settings.end_action === 'loiter');
    if (!orbit) return;
    L.circle([w.lat, w.lon], { radius, ...LOITER_STYLE })
      .bindTooltip(`${arrow} ${Math.round(radius)} m${w.hold_s > 0 ? ` · ${w.hold_s} s` : ' · infini'}`, { direction: 'top' })
      .addTo(layers.loiters);
  });
}

export function renderLines(layers, s) {
  const pts = s.waypoints.map((w) => [w.lat, w.lon]);
  setPathPoints(layers, pts);
  layers.pathHit.setLatLngs(pts);
  const home = s.home ? [s.home.lat, s.home.lon] : null;
  const rth = s.settings.end_action === 'rth';
  layers.legs.setLatLngs(home && pts.length ? [[home, pts[0]], ...(rth ? [[pts[pts.length - 1], home]] : [])] : []);
  layers.poiLines.clearLayers();
  if (s.vehicle === 'fixedwing') {
    renderFixedWing(layers, s);
    return;
  }
  layers.smooth.setLatLngs([]);
  layers.loiters.clearLayers();
  layers.path.setStyle(PATH_STYLE);
  renderPoiLines(layers, s);
}
