// Bascule Drone (multirotor) / Aile volante : profils par défaut servis par le backend,
// réglages de chaque véhicule mémorisés pour être restaurés au retour.

import { $, $$, toast } from './util.js';

const CONFIG_KEYS = ['battery', 'defaults', 'settings', 'fixed_wing'];
const G = 9.80665;

export function configFromPreset(preset, s) {
  return {
    battery: { ...preset.battery },
    defaults: { ...s.defaults, agl: preset.default_agl },
    settings: { ...s.settings, safety_margin_m: preset.safety_margin_m, end_action: preset.end_action },
    fixed_wing: s.fixed_wing,
  };
}

/** Mémoire des véhicules incluant les réglages actuels du véhicule courant. */
export const rememberCurrent = (s) => ({ ...s.vehicleMemory, [s.vehicle]: Object.fromEntries(CONFIG_KEYS.map((k) => [k, s[k]])) });

function switchVehicle(store, presets, vehicle) {
  const s = store.get();
  if (s.vehicle === vehicle || !presets[vehicle]) return;
  const remembered = s.vehicleMemory[vehicle];
  const memory = rememberCurrent(s);
  store.set({ vehicle, vehicleMemory: memory, ...(remembered ?? configFromPreset(presets[vehicle], s)) });
  toast(`${presets[vehicle].label} — ${remembered ? 'réglages restaurés' : `profil par défaut (${presets[vehicle].battery_label})`}`);
}

export function bindVehicle(store, presets) {
  $$('#vehicle [data-vehicle]').forEach((b) => b.addEventListener('click', () => {
    const choice = b.dataset.vehicle;
    if (choice === 'indoor') {
      store.set({ workspace: 'indoor' });
      return;
    }
    store.set({ workspace: 'outdoor' });
    switchVehicle(store, presets, choice);
  }));
}

const turnRadius = (speed, bankDeg) => (speed * speed) / (G * Math.tan((bankDeg * Math.PI) / 180));

function fact(label, value, bad = false) {
  const dt = document.createElement('dt');
  const dd = document.createElement('dd');
  dt.textContent = label;
  dd.textContent = value;
  if (bad) dd.className = 'bad';
  return [dt, dd];
}

export function renderVehicle(s, presets, rules) {
  const fw = s.vehicle === 'fixedwing';
  const indoor = s.workspace === 'indoor';
  document.body.classList.toggle('fw', fw && !indoor);
  document.body.classList.toggle('indoor', indoor);
  $$('#vehicle [data-vehicle]').forEach((b) => {
    const on = indoor ? b.dataset.vehicle === 'indoor' : b.dataset.vehicle === s.vehicle;
    b.classList.toggle('active', on);
    b.setAttribute('aria-checked', String(on));
  });
  $('#bat-label').textContent = `(défaut : ${presets[s.vehicle]?.battery_label ?? ''})`;
  if (!fw) return;
  const p = s.fixed_wing;
  const speed = s.battery.speed_ms;
  const minSpeed = p.stall_speed_ms * rules.stall_safety_factor;
  const radius = turnRadius(speed, p.bank_angle_deg);
  $('#fw-facts').replaceChildren(
    ...fact('Rayon de virage mini', `${Math.round(radius)} m`, p.loiter_radius_m < radius),
    ...fact('Vitesse mini sûre', `${minSpeed.toFixed(1)} m/s (croisière ${speed} m/s)`, speed < minSpeed),
  );
}
