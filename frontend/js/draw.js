// Outils de tracé : points, main levée, polygone, rectangle, POI, point de départ.
// `ctx` = état du contrôleur (mode, tracé en cours, polygone en cours).

const HINTS = {
  points: 'Ajouter un point · clic sur le trajet : insérer · Suppr : supprimer le point sélectionné',
  freehand: 'Maintenez le clic gauche et dessinez le trajet — simplifié automatiquement',
  polygon: 'Ajouter un sommet · double-clic, Entrée ou 1er sommet : terminer · Échap : annuler',
  rect: 'Clic gauche glissé pour délimiter la zone à quadriller',
  poi: 'Clic : placer un point d\'intérêt (cible caméra)',
  home: 'Clic : définir le point de départ (décollage / RTH)',
};
const DRAG_MODES = new Set(['freehand', 'rect']);
const MIN_STROKE_PX = 3;
const CLOSE_PX = 12;
const DUPLICATE_PX = 4;
const MIN_RECT_PX = 10;
const CLICK_SUPPRESS_MS = 350; // le « click » DOM qui suit un tracé ne doit pas ajouter de point
const TEMP_STYLE = { color: '#1D4ED8', weight: 2, dashArray: '5 5', interactive: false };

const toPoint = (ll) => ({ lat: ll.lat, lon: ll.lng });

function cancelTemp(ctx) {
  ctx.stroke?.layer.remove();
  ctx.stroke = null;
  ctx.polygon?.line.remove();
  ctx.polygon = null;
}

// --- Polygone (clics successifs) ----------------------------------------------------
function finishPolygon(ctx) {
  if (!ctx.polygon) return;
  const { map } = ctx;
  const pts = ctx.polygon.latlngs.filter((ll, i, arr) =>
    i === 0 || map.latLngToContainerPoint(ll).distanceTo(map.latLngToContainerPoint(arr[i - 1])) > DUPLICATE_PX);
  cancelTemp(ctx);
  if (pts.length >= 3) ctx.actions.polygonDone(pts.map(toPoint));
}

function polygonClick(ctx, latlng) {
  const { map } = ctx;
  if (!ctx.polygon) {
    ctx.polygon = { latlngs: [latlng], line: L.polyline([latlng], TEMP_STYLE).addTo(map) };
    return;
  }
  const first = map.latLngToContainerPoint(ctx.polygon.latlngs[0]);
  if (ctx.polygon.latlngs.length >= 3 && first.distanceTo(map.latLngToContainerPoint(latlng)) < CLOSE_PX) {
    finishPolygon(ctx);
    return;
  }
  ctx.polygon = { ...ctx.polygon, latlngs: [...ctx.polygon.latlngs, latlng] };
  ctx.polygon.line.setLatLngs(ctx.polygon.latlngs);
}

function onMapClick(ctx, e) {
  if (performance.now() < ctx.suppressClickUntil) return;
  const { actions } = ctx;
  if (ctx.mode === 'points') actions.addWaypoint(toPoint(e.latlng));
  else if (ctx.mode === 'poi') actions.addPoi(toPoint(e.latlng));
  else if (ctx.mode === 'home') actions.setHome(toPoint(e.latlng));
  else if (ctx.mode === 'polygon') polygonClick(ctx, e.latlng);
}

// --- Tracés au pointeur : main levée et rectangle ----------------------------------------
function onPointerDown(ctx, e) {
  if (!DRAG_MODES.has(ctx.mode) || e.button !== 0 || e.target.closest('.leaflet-marker-icon, .leaflet-control')) return;
  const start = ctx.map.mouseEventToLatLng(e);
  const layer = ctx.mode === 'freehand'
    ? L.polyline([start], { ...TEMP_STYLE, dashArray: null, color: '#2563EB', weight: 3 })
    : L.rectangle(L.latLngBounds(start, start), { ...TEMP_STYLE, fillOpacity: 0.08 });
  ctx.stroke = { start, points: [start], last: [e.clientX, e.clientY], layer: layer.addTo(ctx.map) };
  ctx.container.setPointerCapture(e.pointerId);
  e.preventDefault();
}

function onPointerMove(ctx, e) {
  const { stroke } = ctx;
  if (!stroke) return;
  const ll = ctx.map.mouseEventToLatLng(e);
  if (ctx.mode === 'rect') {
    stroke.layer.setBounds(L.latLngBounds(stroke.start, ll));
    ctx.stroke = { ...stroke, end: ll };
    return;
  }
  if (Math.hypot(e.clientX - stroke.last[0], e.clientY - stroke.last[1]) < MIN_STROKE_PX) return;
  ctx.stroke = { ...stroke, points: [...stroke.points, ll], last: [e.clientX, e.clientY] };
  stroke.layer.addLatLng(ll);
}

function finishFreehand(ctx, points) {
  // Tolérance mini = 3 px à l'écran : le tremblement de la main est en pixels, pas en mètres.
  const { map } = ctx;
  const c = map.getSize().divideBy(2);
  const pxMeters = map.containerPointToLatLng(c).distanceTo(map.containerPointToLatLng(c.add([MIN_STROKE_PX, 0])));
  ctx.actions.freehandDone(points.map(toPoint), pxMeters);
}

function finishRectangle(ctx, start, end) {
  const { map } = ctx;
  const b = L.latLngBounds(start, end);
  const size = map.latLngToContainerPoint(b.getNorthEast()).distanceTo(map.latLngToContainerPoint(b.getSouthWest()));
  if (size > MIN_RECT_PX) {
    ctx.actions.polygonDone([b.getSouthWest(), b.getNorthWest(), b.getNorthEast(), b.getSouthEast()].map(toPoint));
  }
}

function onPointerUp(ctx) {
  const done = ctx.stroke;
  if (!done) return;
  cancelTemp(ctx);
  ctx.suppressClickUntil = performance.now() + CLICK_SUPPRESS_MS;
  if (ctx.mode === 'freehand' && done.points.length >= 2) finishFreehand(ctx, done.points);
  if (ctx.mode === 'rect' && done.end) finishRectangle(ctx, done.start, done.end);
}

export function createDrawController(view, actions) {
  const { map } = view;
  const container = map.getContainer();
  const ctx = {
    map, view, actions, container, zone: container.closest('.map-zone'), hint: document.getElementById('mode-hint'),
    mode: 'points', stroke: null, polygon: null, suppressClickUntil: 0,
  };
  map.on('click', (e) => onMapClick(ctx, e));
  map.on('dblclick', () => { if (ctx.mode === 'polygon') finishPolygon(ctx); });
  container.addEventListener('pointerdown', (e) => onPointerDown(ctx, e));
  container.addEventListener('pointermove', (e) => onPointerMove(ctx, e));
  container.addEventListener('pointerup', () => onPointerUp(ctx));

  return {
    setMode(next) {
      cancelTemp(ctx);
      ctx.mode = next;
      ctx.zone.classList.toggle('drawing', next !== 'points');
      view.setMarkersDraggable(!DRAG_MODES.has(next));
      ctx.hint.textContent = HINTS[next] ?? '';
    },
    get mode() { return ctx.mode; },
    finishPolygon: () => finishPolygon(ctx),
  };
}
