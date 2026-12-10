// Carte de vol : ports COM, connexion MSP, check-list pré-vol, envoi de mission et exports.

import { api, post } from './api.js';
import { analysisFresh, toMissionPayload } from './mission.js';
import { $, toast } from './util.js';

const POLL_MS = 2000;
const MIN_SATS = 6;
const GPS_FIX_3D = 2;

function checklistItems(s) {
  const fc = s.fc;
  const expected = s.analysis?.inav_item_count ?? 0;
  const id = fc.identity;
  const gps = fc.gps;
  const info = fc.wp_info;
  return [
    ['Connexion USB', fc.connected, fc.connected ? fc.port : '—'],
    ['Firmware iNav', Boolean(id?.is_inav), id ? `${id.variant} ${id.version}` : '—'],
    ['GPS fix 3D', gps ? gps.fix_type >= GPS_FIX_3D : null, gps ? gps.fix_label : '—'],
    [`Satellites ≥ ${MIN_SATS}`, gps ? gps.num_sat >= MIN_SATS : null, gps ? String(gps.num_sat) : '—'],
    ['Mission dans la FC', info ? expected > 0 && info.waypoint_count === expected : null,
      info ? `${info.waypoint_count} / ${expected} items` : '—'],
    ['Mission valide (FC)', info ? info.mission_valid : null, info ? (info.mission_valid ? 'oui' : 'non') : '—'],
  ];
}

export function renderFc(s) {
  const fc = s.fc;
  const list = $('#fc-checklist');
  list.replaceChildren(...checklistItems(s).map(([label, ok, detail]) => {
    const li = document.createElement('li');
    li.className = ok === true ? 'ok' : ok === false ? 'bad' : '';
    const mark = document.createElement('b');
    mark.textContent = ok === true ? '✓' : ok === false ? '✕' : '·';
    const em = document.createElement('em');
    em.textContent = detail;
    li.append(mark, document.createTextNode(label), em);
    return li;
  }));

  const pill = $('#fc-pill');
  pill.classList.toggle('on', fc.connected);
  pill.querySelector('span').textContent = fc.connected
    ? `${fc.identity?.variant ?? 'FC'} · ${fc.gps?.num_sat ?? 0} sat` : 'FC déconnectée';

  const btn = $('#fc-connect');
  btn.textContent = fc.busy ? '…' : fc.connected ? 'Déconnecter' : 'Connecter';
  btn.disabled = fc.busy;
  $('#fc-upload').disabled = fc.busy || !fc.connected || !s.waypoints.length || !s.analysis?.inav_item_count
    || !analysisFresh(s) || !s.analysis.terrain_available || s.analysis.blockers.length > 0;
  $('#fc-upload').textContent = fc.uploading ? 'Envoi en cours…' : 'Envoyer la mission vers la FC';
}

async function saveFile(filename, content) {
  const bridge = window.pywebview?.api;
  if (bridge?.save_file) {
    const res = await bridge.save_file(filename, content);
    if (res.saved) toast(`Enregistré : ${res.path}`, 'success');
    else if (res.error) toast(res.error, 'error');
    return;
  }
  const url = URL.createObjectURL(new Blob([content], { type: 'text/plain' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  a.click();
  URL.revokeObjectURL(url);
}

// --- connexion & état (ctx = { store, pollTimer }) ------------------------------------------------
const setFc = (ctx, changes) => ctx.store.set((s) => ({ fc: { ...s.fc, ...changes } }));
const applyStatus = (ctx, st) => setFc(ctx, {
  connected: Boolean(st.connected), port: st.port, identity: st.identity, gps: st.gps, wp_info: st.wp_info,
});

function stopPolling(ctx) {
  clearInterval(ctx.pollTimer);
  ctx.pollTimer = null;
}

async function refreshPorts() {
  try {
    const { ports } = await api('/api/fc/ports');
    const select = $('#fc-port');
    const current = select.value;
    select.replaceChildren(new Option('Détection automatique', ''),
      ...ports.map((p) => new Option(`${p.device} — ${p.chip ?? p.description}${p.likely_fc ? ' ★' : ''}`, p.device)));
    select.value = ports.some((p) => p.device === current) ? current : '';
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function poll(ctx) {
  try {
    const st = await api('/api/fc/status');
    if (!st.busy) applyStatus(ctx, st);
    if (!st.connected) stopPolling(ctx);
  } catch (e) {
    stopPolling(ctx);
    applyStatus(ctx, { connected: false });
    toast(e.message, 'error');
  }
}

async function toggleConnection(ctx) {
  const { fc } = ctx.store.get();
  setFc(ctx, { busy: true });
  try {
    if (fc.connected) {
      stopPolling(ctx);
      applyStatus(ctx, await post('/api/fc/disconnect', {}));
    } else {
      const st = await post('/api/fc/connect', { port: $('#fc-port').value || null });
      applyStatus(ctx, st);
      toast(`Connecté : ${st.identity.variant} ${st.identity.version} sur ${st.port}`, 'success');
      ctx.pollTimer = setInterval(() => poll(ctx), POLL_MS);
    }
  } catch (e) {
    toast(e.message, 'error', 6000);
  } finally {
    setFc(ctx, { busy: false });
  }
}

// --- envoi & export ----------------------------------------------------------------------------------
function reportUpload(r) {
  const applied = Object.entries(r.settings_applied ?? {});
  if (applied.length) toast(`Réglages FC écrits : ${applied.map(([k, v]) => `${k}=${v}`).join(', ')}`, 'success', 6000);
  const unsafe = 'NE PAS VOLER : redémarrez la FC pour effacer la mission non sauvegardée.';
  if (r.mismatches.length) {
    toast(`Relecture : écarts sur les items ${r.mismatches.join(', ')}. ${unsafe}`, 'error', 12000);
  } else if (!r.fc_mission_valid || r.fc_waypoint_count !== r.sent) {
    toast(`La FC signale une mission invalide (${r.fc_waypoint_count}/${r.sent}). ${unsafe}`, 'error', 12000);
  } else {
    toast(`${r.sent} items envoyés et vérifiés${r.saved ? ', sauvegardés en EEPROM' : ''}.`, 'success', 6000);
  }
}

async function upload(ctx) {
  const s = ctx.store.get();
  setFc(ctx, { busy: true, uploading: true });
  try {
    reportUpload(await post('/api/fc/upload', {
      mission: toMissionPayload(s), save: $('#fc-save').checked, verify: true, apply_fw_settings: $('#fc-fwset').checked,
    }));
    await poll(ctx);
  } catch (e) {
    toast(e.message, 'error', 7000);
  } finally {
    setFc(ctx, { busy: false, uploading: false });
  }
}

async function exportMission(ctx, format) {
  const s = ctx.store.get();
  if (!s.waypoints.length) {
    toast('Aucun point à exporter', 'error');
    return;
  }
  try {
    const { filename, content } = await post('/api/mission/export', { mission: toMissionPayload(s), format });
    await saveFile(filename, content);
  } catch (e) {
    toast(e.message, 'error');
  }
}

export function bindFc(store) {
  const ctx = { store, pollTimer: null };
  $('#fc-refresh').addEventListener('click', refreshPorts);
  $('#fc-connect').addEventListener('click', () => toggleConnection(ctx));
  $('#fc-upload').addEventListener('click', () => upload(ctx));
  $('#exp-inav').addEventListener('click', () => exportMission(ctx, 'inav'));
  $('#exp-ardu').addEventListener('click', () => exportMission(ctx, 'ardupilot'));
  refreshPorts();
}
