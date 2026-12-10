// Marqueurs de la carte, synchronisés par identifiant : waypoints, POI, départ, sommets du polygone,
// poubelle flottante de l'élément sélectionné. `ctx` = état de la vue (voir map.js).

export const div = (html, size) => L.divIcon({ className: '', html, iconSize: [size, size], iconAnchor: [size / 2, size / 2] });

const VERTEX_Z = 1500; // > waypoint sélectionné (1000), < curseur du profil (2000) et poubelle (3000)
const TRASH_HTML = '<button class="map-trash" title="Supprimer ce point (Suppr)"><svg class="ico"><use href="#i-trash"/></svg></button>';

function wpIconKey(index, wp, selected) {
  const cls = ['wp-icon', wp.hold_s > 0 && 'hold', wp.photo && 'photo', selected && 'sel'].filter(Boolean).join(' ');
  return `${index}|${cls}`;
}

/** Petite poubelle flottante à côté de l'élément sélectionné (waypoint ou POI). */
export const createTrash = (handlers) => L.marker([0, 0], {
  icon: L.divIcon({ className: '', html: TRASH_HTML, iconSize: [24, 24], iconAnchor: [-10, 30] }),
  zIndexOffset: 3000,
  keyboard: false,
}).on('click', () => handlers.onRemoveSelected());

function bindCommon(ctx, marker, ref, onMove) {
  marker.on('click', () => ctx.handlers.onSelect(ref));
  marker.on('dragstart', () => ctx.trash.remove());
  marker.on('dragend', () => {
    const ll = marker.getLatLng();
    onMove(ref.id, ll.lat, ll.lng);
  });
  return marker;
}

function dropMissing(markers, items) {
  const ids = new Set(items.map((it) => it.id));
  [...markers.keys()].filter((id) => !ids.has(id)).forEach((id) => { markers.get(id).remove(); markers.delete(id); });
}

export function syncTrash(ctx, s) {
  const sel = s.selected;
  const item = sel?.kind === 'wp' ? s.waypoints.find((w) => w.id === sel.id)
    : sel?.kind === 'poi' ? s.pois.find((p) => p.id === sel.id) : null;
  if (!item) {
    ctx.trash.remove();
    return;
  }
  ctx.trash.setLatLng([item.lat, item.lon]);
  if (!ctx.map.hasLayer(ctx.trash)) ctx.trash.addTo(ctx.map);
}

export function syncWaypoints(ctx, s) {
  dropMissing(ctx.wpMarkers, s.waypoints);
  s.waypoints.forEach((wp, i) => {
    const selected = s.selected?.kind === 'wp' && s.selected.id === wp.id;
    const key = wpIconKey(i, wp, selected);
    let m = ctx.wpMarkers.get(wp.id);
    if (!m) {
      const icon = div('<div class="wp-icon"></div>', 26);
      m = bindCommon(ctx, L.marker([wp.lat, wp.lon], { icon, draggable: true, keyboard: false, autoPan: true }),
        { kind: 'wp', id: wp.id }, ctx.handlers.onMoveWaypoint);
      m.on('drag', ctx.livePath);
      ctx.wpMarkers.set(wp.id, m.addTo(ctx.map));
    }
    const ll = m.getLatLng();
    if (ll.lat !== wp.lat || ll.lng !== wp.lon) m.setLatLng([wp.lat, wp.lon]);
    if (m.options.iconKey !== key) {
      m.options.iconKey = key;
      m.setIcon(div(`<div class="${key.split('|')[1]}">${i + 1}</div>`, 26));
      m.setZIndexOffset(selected ? 1000 : 0);
    }
  });
}

export function syncPois(ctx, s) {
  dropMissing(ctx.poiMarkers, s.pois);
  s.pois.forEach((poi) => {
    const selected = s.selected?.kind === 'poi' && s.selected.id === poi.id;
    let m = ctx.poiMarkers.get(poi.id);
    if (!m) {
      m = bindCommon(ctx, L.marker([poi.lat, poi.lon], { icon: div('<div class="poi-icon"></div>', 28), draggable: true, keyboard: false }),
        { kind: 'poi', id: poi.id }, ctx.handlers.onMovePoi);
      ctx.poiMarkers.set(poi.id, m.addTo(ctx.map));
    }
    m.setLatLng([poi.lat, poi.lon]);
    if (m.options.sel !== selected) {
      m.options.sel = selected;
      m.setIcon(div(`<div class="poi-icon${selected ? ' sel' : ''}"></div>`, 28));
    }
  });
}

export function syncHome(ctx, s) {
  if (!s.home) {
    ctx.homeMarker?.remove();
    ctx.homeMarker = null;
    return;
  }
  if (!ctx.homeMarker) {
    const marker = L.marker([s.home.lat, s.home.lon], { draggable: true, icon: div('<div class="home-icon">H</div>', 28), zIndexOffset: 500 });
    marker.on('dragend', () => { const ll = marker.getLatLng(); ctx.handlers.onMoveHome(ll.lat, ll.lng); });
    ctx.homeMarker = marker.addTo(ctx.map);
  }
  ctx.homeMarker.setLatLng([s.home.lat, s.home.lon]);
}

/** Polygone de survol et ses sommets déplaçables (le quadrillage est recalculé à la fin du glisser). */
export function syncSurvey(ctx, s) {
  const poly = s.survey?.polygon ?? [];
  const { survey } = ctx.layers;
  survey.setLatLngs(poly.map((p) => [p.lat, p.lon]));
  if (ctx.vertexMarkers.length === poly.length) {
    ctx.vertexMarkers.forEach((m, i) => m.setLatLng([poly[i].lat, poly[i].lon]));
    return;
  }
  ctx.vertexMarkers.forEach((m) => m.remove());
  // Au-dessus des waypoints : les lignes du quadrillage démarrent à quelques mètres des coins et leurs
  // pastilles masqueraient sinon les poignées de sommet.
  ctx.vertexMarkers = poly.map((p, i) => L.marker([p.lat, p.lon], {
    draggable: true, icon: div('<div class="vertex-icon"></div>', 12), zIndexOffset: VERTEX_Z,
  })
    .on('drag', () => survey.setLatLngs(ctx.vertexMarkers.map((v) => v.getLatLng())))
    .on('dragend', (e) => { const ll = e.target.getLatLng(); ctx.handlers.onMoveVertex(i, ll.lat, ll.lng); })
    .addTo(ctx.map));
}
