// Gestionnaire de profils d'appareils (sauvegardés côté serveur, dans %APPDATA%\Drone Mission Planner).
// `ctx` = { store, profiles, select }.

import { api } from './api.js';
import { $, armConfirm, readNumber, toast } from './util.js';
import { rememberCurrent } from './vehicle.js';

// Même règle que le backend (DeviceProfile.name) : lettres Unicode (accents compris), chiffres, ponctuation simple.
const NAME_RE = /^[\p{L}\p{N}_ .,()'’+#-]{1,40}$/u;

function snapshot(s, name, weight) {
  return {
    name,
    vehicle: s.vehicle,
    weight_g: weight ?? 0,
    default_agl: s.defaults.agl,
    safety_margin_m: s.settings.safety_margin_m,
    battery: s.battery,
    fixed_wing: s.fixed_wing,
  };
}

async function refresh(ctx, selected = ctx.select.value) {
  try {
    ({ profiles: ctx.profiles } = await api('/api/profiles'));
  } catch (e) {
    toast(e.message, 'error');
    return;
  }
  ctx.select.replaceChildren(new Option('— Profils enregistrés —', ''),
    ...ctx.profiles.map((p) => new Option(`${p.name} (${p.vehicle === 'fixedwing' ? 'aile' : 'drone'})`, p.name)));
  ctx.select.value = ctx.profiles.some((p) => p.name === selected) ? selected : '';
}

function loadProfile(ctx) {
  const p = ctx.profiles.find((x) => x.name === ctx.select.value);
  if (!p) {
    toast('Choisissez un profil à charger', 'error');
    return;
  }
  ctx.store.set((s) => ({
    vehicleMemory: rememberCurrent(s), // les réglages du véhicule quitté restent récupérables
    vehicle: p.vehicle,
    battery: p.battery,
    fixed_wing: p.fixed_wing,
    defaults: { ...s.defaults, agl: p.default_agl },
    settings: { ...s.settings, safety_margin_m: p.safety_margin_m },
  }));
  $('#pf-name').value = p.name;
  $('#pf-weight').value = p.weight_g || '';
  toast(`Profil « ${p.name} » chargé`, 'success');
}

async function saveProfile(ctx) {
  const name = $('#pf-name').value.trim();
  if (!NAME_RE.test(name)) {
    toast('Nom invalide (1 à 40 caractères : lettres, chiffres, espaces, - . , ( ) + #)', 'error');
    return;
  }
  try {
    await api('/api/profiles', { method: 'PUT', body: snapshot(ctx.store.get(), name, readNumber($('#pf-weight'))) });
    await refresh(ctx, name);
    toast(`Profil « ${name} » enregistré`, 'success');
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function deleteProfile(ctx) {
  const name = ctx.select.value;
  if (!name) {
    toast('Choisissez un profil à supprimer', 'error');
    return;
  }
  try {
    await api(`/api/profiles/${encodeURIComponent(name)}`, { method: 'DELETE' });
    await refresh(ctx, '');
    toast(`Profil « ${name} » supprimé`);
  } catch (e) {
    toast(e.message, 'error');
  }
}

export function bindProfiles(store) {
  const ctx = { store, profiles: [], select: $('#pf-select') };
  $('#pf-load').addEventListener('click', () => loadProfile(ctx));
  $('#pf-save').addEventListener('click', () => saveProfile(ctx));
  armConfirm($('#pf-delete'), '✓ ?', () => deleteProfile(ctx));
  refresh(ctx);
}
