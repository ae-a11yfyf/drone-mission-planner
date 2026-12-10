// Recherche de lieu (géocodage IGN via le serveur local).

import { api } from './api.js';
import { $, debounce, toast } from './util.js';

const MIN_CHARS = 3;

export function bindSearch(view) {
  const form = $('#search-form');
  const input = $('#search-input');
  const list = $('#search-results');
  let results = [];

  const hide = () => { list.hidden = true; };
  const go = (r) => {
    view.flyTo(r.lat, r.lon);
    input.value = r.label;
    hide();
  };

  async function lookup(showErrors) {
    const q = input.value.trim();
    if (q.length < MIN_CHARS) return hide();
    try {
      ({ results } = await api(`/api/geo/search?q=${encodeURIComponent(q)}`));
    } catch (e) {
      if (showErrors) toast(e.message, 'error');
      return hide();
    }
    list.replaceChildren(...results.map((r) => {
      const li = document.createElement('li');
      li.textContent = r.label;
      li.addEventListener('mousedown', () => go(r));
      return li;
    }));
    list.hidden = results.length === 0;
  }

  input.addEventListener('input', debounce(() => lookup(false), 350));
  input.addEventListener('blur', () => setTimeout(hide, 150));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    await lookup(true);
    if (results[0]) go(results[0]);
  });
}
