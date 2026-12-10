// Utilitaires sans état partagé.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function debounce(fn, ms) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

export const uid = (prefix) => `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

export function fmtDistance(m) {
  if (m == null || Number.isNaN(m)) return '—';
  return m >= 1000 ? `${(m / 1000).toFixed(2)} km` : `${Math.round(m)} m`;
}

export function fmtDuration(s) {
  if (s == null || Number.isNaN(s)) return '—';
  const total = Math.round(s);
  const h = Math.floor(total / 3600);
  const min = Math.floor((total % 3600) / 60);
  const sec = total % 60;
  if (h > 0) return `${h} h ${String(min).padStart(2, '0')}`;
  return `${min} min ${String(sec).padStart(2, '0')}`;
}

export function toast(message, kind = 'info', ms = 3800) {
  const box = document.getElementById('toasts');
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => el.remove(), ms);
}

/** Menu déroulant : ouverture au clic, fermeture au choix, au clic extérieur ou sur Échap. */
export function bindMenu(button, list) {
  const toggle = (open) => {
    list.hidden = !open;
    button.setAttribute('aria-expanded', String(open));
  };
  button.addEventListener('click', (e) => {
    e.stopPropagation();
    const willOpen = list.hidden;
    document.dispatchEvent(new Event('menus:close'));
    toggle(willOpen);
  });
  list.addEventListener('click', () => toggle(false));
  document.addEventListener('menus:close', () => toggle(false));
  document.addEventListener('click', () => toggle(false));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') toggle(false); });
}

const CONFIRM_MS = 3000;

/** Action destructive en deux clics : le 1er arme le bouton (libellé de confirmation), le 2e exécute. */
export function armConfirm(button, confirmLabel, action) {
  const original = button.textContent;
  let timer = null;
  const reset = () => {
    clearTimeout(timer);
    button.classList.remove('confirm');
    button.textContent = original;
  };
  button.addEventListener('click', () => {
    if (!button.classList.contains('confirm')) {
      button.classList.add('confirm');
      button.textContent = confirmLabel;
      timer = setTimeout(reset, CONFIRM_MS);
      return;
    }
    reset();
    action();
  });
}

/** Lit un champ numérique et le borne ; renvoie null si invalide. */
export function readNumber(input) {
  const v = Number.parseFloat(input.value);
  if (!Number.isFinite(v)) return null;
  const min = input.min === '' ? -Infinity : Number(input.min);
  const max = input.max === '' ? Infinity : Number(input.max);
  return clamp(v, min, max);
}

/** Écrit une valeur dans un champ sans gêner la saisie en cours. */
export function writeValue(input, value) {
  if (document.activeElement === input) return;
  const str = value == null ? '' : String(value);
  if (input.type === 'checkbox') input.checked = Boolean(value);
  else if (input.value !== str) input.value = str;
}
