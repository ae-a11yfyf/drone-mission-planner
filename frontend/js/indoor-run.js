// Exécution du séquenceur : simulation à blanc (curseur animé) ou vol réel (backend + homme mort).
// Arrêt d'urgence : barre Espace / Échap (même dans un champ) ou bouton rouge.
// `ctx` = { store, views, run, mode } ; run = null | { kind: 'dry' | 'live', raf?, timer?, pending?, t }.

import { api, post } from './api.js';
import { sequencePayload } from './indoor.js';
import { $, $$, toast } from './util.js';

const HEARTBEAT_MS = 200; // le backend coupe tout après 1,5 s sans signal

function startAllowed(ctx, plan) {
  if (ctx.run || !plan?.flyable) return false;
  return ctx.mode !== 'live' || ($('#run-confirm').checked && ctx.store.get().fc.connected);
}

function renderFacts(ctx, plan, stateText) {
  const running = Boolean(ctx.run);
  const facts = [
    ['Mode', ctx.mode === 'live' ? 'Vol réel (MSP_SET_RAW_RC)' : 'Simulation à blanc (aucune commande envoyée)'],
    ['Durée prévue', plan ? `${plan.total_s.toFixed(1)} s` : '—'],
    ['État', stateText ?? (running ? 'En cours…' : plan?.flyable ? 'Prêt' : 'Séquence à corriger')],
  ];
  if (ctx.mode === 'live' && !ctx.store.get().fc.connected) facts.push(['FC', 'non connectée (carte 4)']);
  $('#run-facts').replaceChildren(...facts.flatMap(([k, v]) => [
    Object.assign(document.createElement('dt'), { textContent: k }),
    Object.assign(document.createElement('dd'), { textContent: v }),
  ]));
}

function updateUi(ctx, stateText) {
  const running = Boolean(ctx.run);
  const live = ctx.mode === 'live';
  document.body.classList.toggle('running', running);
  document.body.classList.toggle('live', live);
  $$('#run-mode [data-run]').forEach((b) => {
    b.classList.toggle('active', b.dataset.run === ctx.mode);
    b.disabled = running;
  });
  const { plan } = ctx.store.get().indoor;
  const start = $('#run-start');
  start.textContent = live ? 'Lancer le vol réel' : 'Lancer la simulation';
  start.classList.toggle('danger', live);
  start.disabled = !startAllowed(ctx, plan);
  $('#run-stop').disabled = !running;
  renderFacts(ctx, plan, stateText);
}

function finish(ctx, message, kind = 'info') {
  if (ctx.run?.raf) cancelAnimationFrame(ctx.run.raf);
  if (ctx.run?.timer) clearInterval(ctx.run.timer);
  const wasLive = ctx.run?.kind === 'live';
  ctx.run = null;
  if (wasLive) $('#run-confirm').checked = false; // reconfirmer la zone avant chaque nouveau vol réel
  updateUi(ctx, message);
  if (message) toast(message, kind, 6000);
}

function emergency(ctx, reason = "Arrêt d'urgence") {
  if (ctx.mode === 'live' || ctx.run?.kind === 'live') {
    // Toujours envoyé en mode réel, même sans vol connu de l'interface (démarrage en cours, état désynchronisé).
    post('/api/indoor/stop', {}).catch(() => {}); // le backend coupe aussi seul (homme mort)
    if (ctx.run) finish(ctx, `${reason} : gaz coupés (1000 µs), désarmement envoyé.`, 'error');
    return;
  }
  if (ctx.run) finish(ctx, `${reason} : simulation stoppée.`);
}

// --- simulation à blanc ------------------------------------------------------------------------------
function startDry(ctx) {
  const { plan } = ctx.store.get().indoor;
  const origin = performance.now();
  const run = { kind: 'dry', t: 0 };
  ctx.run = run;
  const frame = (now) => {
    if (ctx.run !== run) return;
    run.t = (now - origin) / 1000;
    ctx.views.setCursor(Math.min(run.t, plan.total_s));
    if (run.t >= plan.total_s) {
      finish(ctx, 'Simulation terminée : séquence complète, moteurs coupés.', 'success');
      return;
    }
    run.raf = requestAnimationFrame(frame);
  };
  run.raf = requestAnimationFrame(frame);
  updateUi(ctx);
}

// --- vol réel ------------------------------------------------------------------------------------------
async function heartbeat(ctx) {
  try {
    const st = await post('/api/indoor/heartbeat', {});
    if (!ctx.run) return;
    ctx.views.setCursor(st.t ?? 0);
    if (st.running) return;
    if (st.completed) finish(ctx, 'Vol terminé : atterrissage et désarmement effectués.', 'success');
    else finish(ctx, `Vol interrompu : ${st.stopped_reason ?? 'raison inconnue'}.`, 'error');
  } catch (e) {
    emergency(ctx, `Liaison avec le serveur local perdue (${e.message})`);
  }
}

async function startLive(ctx) {
  // « En cours » AVANT l'appel réseau : bouton Lancer désactivé (pas de double démarrage) et
  // Espace/Échap envoient bien /stop même si /start n'a pas encore répondu.
  const attempt = { kind: 'live', pending: true, t: 0 };
  ctx.run = attempt;
  updateUi(ctx, 'Démarrage…');
  try {
    await post('/api/indoor/start', { ...sequencePayload(ctx.store.get().indoor), confirm_clear_area: true });
  } catch (e) {
    if (ctx.run === attempt) finish(ctx, null);
    toast(e.message, 'error', 8000);
    return;
  }
  if (ctx.run !== attempt) { // arrêt demandé pendant le démarrage : on coupe à nouveau
    post('/api/indoor/stop', {}).catch(() => {});
    return;
  }
  attempt.pending = false;
  attempt.timer = setInterval(() => heartbeat(ctx), HEARTBEAT_MS);
  updateUi(ctx);
}

// --- liaisons --------------------------------------------------------------------------------------------
function bindControls(ctx) {
  $$('#run-mode [data-run]').forEach((b) => b.addEventListener('click', () => {
    ctx.mode = b.dataset.run;
    $('#run-confirm').checked = false; // la confirmation doit être redonnée à chaque passage en vol réel
    updateUi(ctx);
  }));
  $('#run-confirm').addEventListener('change', () => updateUi(ctx));
  $('#run-start').addEventListener('click', () => {
    if (ctx.run) return;
    if (ctx.mode === 'live') startLive(ctx); else startDry(ctx);
  });
  $('#run-stop').addEventListener('click', () => emergency(ctx));
}

function bindSafetyTriggers(ctx) {
  // Barre Espace / Échap : prioritaires sur tout le reste, même pendant la saisie.
  window.addEventListener('keydown', (e) => {
    if (ctx.store.get().workspace !== 'indoor' || (e.key !== ' ' && e.key !== 'Escape')) return;
    if (!ctx.run && ctx.mode !== 'live' && e.target.closest?.('input, select, textarea')) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    emergency(ctx, e.key === ' ' ? "Arrêt d'urgence (barre Espace)" : "Arrêt d'urgence (Échap)");
  }, true);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && ctx.run?.kind === 'live') emergency(ctx, 'Fenêtre masquée pendant le vol');
  });
  ctx.store.subscribe((s, prev) => {
    if (prev.workspace === 'indoor' && s.workspace !== 'indoor') emergency(ctx, "Changement d'onglet");
    if (!ctx.run && (s.indoor.plan !== prev.indoor.plan || s.fc.connected !== prev.fc.connected)) updateUi(ctx);
  });
}

export function bindIndoorRun(store, views) {
  const ctx = { store, views, run: null, mode: 'dry' };
  bindControls(ctx);
  bindSafetyTriggers(ctx);
  api('/api/indoor/status')
    .then((st) => { if (st.running) toast('Une séquence réelle est déjà en cours côté serveur.', 'error'); })
    .catch(() => {});
  updateUi(ctx);
}
