// Liste des waypoints dans le panneau : sélection au clic, suppression individuelle (🗑).

import { removeWaypoint } from './mission.js';
import { $ } from './util.js';

const SVG_NS = 'http://www.w3.org/2000/svg';

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function row(wp, index, selected, poiNumber) {
  const li = el('li', selected ? 'sel' : '');
  li.dataset.id = wp.id;
  const tags = [
    wp.hold_s > 0 ? `⏱ ${wp.hold_s} s` : null,
    wp.photo ? '📷' : null,
    poiNumber ? `◎ POI ${poiNumber}` : null,
  ].filter(Boolean).join('  ');
  const trash = el('button', 'row-trash');
  const icon = document.createElementNS(SVG_NS, 'svg');
  const use = document.createElementNS(SVG_NS, 'use');
  icon.setAttribute('class', 'ico');
  use.setAttribute('href', '#i-trash');
  icon.append(use);
  trash.append(icon);
  trash.title = `Supprimer le point ${index + 1}`;
  trash.type = 'button';
  li.append(el('b', '', String(index + 1)), el('span', 'agl', `${wp.agl} m`), el('span', 'tags', tags), trash);
  return li;
}

export function bindWaypointList(store, view) {
  $('#wp-list').addEventListener('click', (e) => {
    const li = e.target.closest('li[data-id]');
    if (!li) return;
    const { id } = li.dataset;
    if (e.target.closest('.row-trash')) {
      store.set((s) => removeWaypoint(s, id), { history: true });
      return;
    }
    const wp = store.get().waypoints.find((w) => w.id === id);
    if (wp) {
      store.set({ selected: { kind: 'wp', id } });
      view.reveal(wp.lat, wp.lon);
    }
  });
}

export function renderWaypointList(s, prev) {
  if (prev && s.waypoints === prev.waypoints && s.selected === prev.selected && s.pois === prev.pois) return;
  const list = $('#wp-list');
  const poiIndex = new Map(s.pois.map((p, i) => [p.id, i + 1]));
  const selId = s.selected?.kind === 'wp' ? s.selected.id : null;
  list.replaceChildren(...s.waypoints.map((wp, i) => row(wp, i, wp.id === selId, poiIndex.get(wp.poi_id))));
  $('#list-count').textContent = s.waypoints.length ? `(${s.waypoints.length})` : '';
  $('#list-empty').hidden = s.waypoints.length > 0;
  list.querySelector('li.sel')?.scrollIntoView({ block: 'nearest' });
}
