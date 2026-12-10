// Vue cartographique Leaflet : assemblage des fonds, couches et marqueurs ; API utilisée par app.js.

import { createBaseLayers, createOverlays, renderLines, setPathPoints } from './map-layers.js';
import { createTrash, div, syncHome, syncPois, syncSurvey, syncTrash, syncWaypoints } from './map-markers.js';
import { enableButtonPan } from './pan.js';

const FRANCE_VIEW = { center: [46.6, 2.4], zoom: 6 };

function createMap() {
  // dragging: false => le clic gauche ne déplace jamais la carte (voir pan.js : clic droit / molette).
  const map = L.map('map', { dragging: false, doubleClickZoom: false, zoomSnap: 0.5, wheelPxPerZoomLevel: 90 })
    .setView(FRANCE_VIEW.center, FRANCE_VIEW.zoom);
  map.zoomControl.setPosition('bottomright');
  L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(map);
  enableButtonPan(map);
  new ResizeObserver(() => map.invalidateSize({ pan: false })).observe(map.getContainer());
  return map;
}

export function createMapView(handlers) {
  const map = createMap();
  const ctx = {
    map, handlers, layers: createOverlays(map), trash: createTrash(handlers),
    wpMarkers: new Map(), poiMarkers: new Map(), vertexMarkers: [], homeMarker: null, order: [],
  };
  // Pendant le glisser d'un point, le trajet suit en direct (le modèle est mis à jour au lâcher).
  ctx.livePath = () => setPathPoints(ctx.layers, ctx.order.map((id) => ctx.wpMarkers.get(id)?.getLatLng()).filter(Boolean));
  ctx.layers.pathHit.on('click', (e) => handlers.onPathClick(e.latlng));
  const bases = createBaseLayers(map);
  let cursor = null;

  return {
    map,
    render(s) {
      syncWaypoints(ctx, s);
      syncPois(ctx, s);
      syncHome(ctx, s);
      ctx.order = s.waypoints.map((w) => w.id);
      renderLines(ctx.layers, s);
      syncSurvey(ctx, s);
      syncTrash(ctx, s);
    },
    reveal(lat, lon) {
      if (!map.getBounds().pad(-0.1).contains([lat, lon])) map.panTo([lat, lon]);
    },
    setBase: bases.setBase,
    setRelief: bases.setRelief,
    fit(s) {
      const pts = [...s.waypoints, ...s.pois, ...(s.home ? [s.home] : [])].map((p) => [p.lat, p.lon]);
      if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.2), { maxZoom: 18 });
    },
    flyTo(lat, lon, zoom = 16) { map.flyTo([lat, lon], zoom, { duration: 0.8 }); },
    showCursor(lat, lon) {
      cursor ??= L.marker([lat, lon], { icon: div('<div class="cursor-icon"></div>', 14), interactive: false, zIndexOffset: 2000 });
      cursor.setLatLng([lat, lon]);
      if (!map.hasLayer(cursor)) cursor.addTo(map);
    },
    hideCursor() { cursor?.remove(); },
    setMarkersDraggable(on) {
      [...ctx.wpMarkers.values(), ...ctx.poiMarkers.values()].forEach((m) => (on ? m.dragging.enable() : m.dragging.disable()));
    },
  };
}
