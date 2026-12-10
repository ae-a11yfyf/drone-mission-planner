// Double vue du séquenceur : dessus (XY, m) + profil de hauteur (Z/temps), timeline et curseur partagé.

import { $ } from './util.js';

const C = {
  grid: '#EFEAE3', gridMajor: '#E2DBD1', axis: '#B8AE9F', text: '#9A9E99', path: '#2563EB', casing: '#FFFFFF',
  home: '#1F6E58', step: '#FFFFFF', selected: '#2563EB', danger: '#DC2626', drone: '#1D4ED8', ink: '#1F2421',
};
const MONO = '"JetBrains Mono", "Cascadia Mono", Consolas, monospace';
const PAD_M = 0.6;
const NICE_STEPS = [0.25, 0.5, 1, 2, 5, 10];
const KIND_CLASS = { takeoff: 'k-takeoff', land: 'k-land', move: 'k-move', yaw: 'k-yaw', altitude: 'k-altitude', hover: 'k-hover' };

/** Pose interpolée à l'instant t (recherche dichotomique dans les échantillons). */
function poseAt(samples, t) {
  if (!samples?.length) return null;
  if (t <= samples[0].t) return samples[0];
  const last = samples[samples.length - 1];
  if (t >= last.t) return last;
  let lo = 0;
  let hi = samples.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (samples[mid].t <= t) lo = mid; else hi = mid;
  }
  const a = samples[lo];
  const b = samples[hi];
  const k = (t - a.t) / (b.t - a.t || 1);
  const mix = (f) => a[f] + (b[f] - a[f]) * k;
  return { t, seg: a.seg, x: mix('x'), y: mix('y'), z: mix('z'), yaw_deg: mix('yaw_deg') };
}

function fitCanvas(canvas) {
  const { clientWidth: w, clientHeight: h } = canvas;
  const dpr = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h };
}

function triangle(ctx, x, y, yawDeg, size, fill, stroke) {
  const a = (yawDeg * Math.PI) / 180;
  const pt = (r, ang) => [x + r * Math.sin(a + ang), y - r * Math.cos(a + ang)];
  ctx.beginPath();
  ctx.moveTo(...pt(size, 0));
  ctx.lineTo(...pt(size * 0.75, 2.5));
  ctx.lineTo(...pt(size * 0.3, Math.PI));
  ctx.lineTo(...pt(size * 0.75, -2.5));
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
  ctx.strokeStyle = stroke;
  ctx.lineWidth = 1.5;
  ctx.stroke();
}

/** Transformation mètres → pixels (échelle identique en x et y, trajectoire + origine centrées). */
function viewTransform(samples, w, h) {
  const xs = [0, ...samples.map((s) => s.x)];
  const ys = [0, ...samples.map((s) => s.y)];
  const [x0, x1, y0, y1] = [Math.min(...xs) - PAD_M, Math.max(...xs) + PAD_M, Math.min(...ys) - PAD_M, Math.max(...ys) + PAD_M];
  const scale = Math.min(w / (x1 - x0), h / (y1 - y0));
  const cx = w / 2 - ((x0 + x1) / 2) * scale;
  const cy = h / 2 + ((y0 + y1) / 2) * scale;
  return { scale, cx, cy, sx: (x) => cx + x * scale, sy: (y) => cy - y * scale };
}

function drawGrid(ctx, w, h, v) {
  const step = NICE_STEPS.find((s) => s * v.scale >= 28) ?? 10;
  const isMajor = (g) => Math.abs(g / (step * 2) - Math.round(g / (step * 2))) < 1e-6;
  ctx.font = `10px ${MONO}`;
  ctx.fillStyle = C.text;
  for (let gx = Math.ceil((-v.cx / v.scale) / step) * step; v.sx(gx) <= w; gx += step) {
    ctx.strokeStyle = isMajor(gx) ? C.gridMajor : C.grid;
    ctx.beginPath(); ctx.moveTo(v.sx(gx), 0); ctx.lineTo(v.sx(gx), h); ctx.stroke();
    if (isMajor(gx)) ctx.fillText(`${+gx.toFixed(2)} m`, v.sx(gx) + 3, h - 4);
  }
  for (let gy = Math.floor((v.cy / v.scale) / step) * step; v.sy(gy) <= h; gy -= step) {
    ctx.strokeStyle = isMajor(gy) ? C.gridMajor : C.grid;
    ctx.beginPath(); ctx.moveTo(0, v.sy(gy)); ctx.lineTo(w, v.sy(gy)); ctx.stroke();
    if (isMajor(gy)) ctx.fillText(`${+gy.toFixed(2)} m`, 4, v.sy(gy) - 3);
  }
}

function drawPathAndHome(ctx, samples, v) {
  if (samples.length) {
    [[C.casing, 6], [C.path, 2.5]].forEach(([color, width]) => {
      ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = 'round';
      ctx.beginPath();
      samples.forEach((s, i) => (i ? ctx.lineTo(v.sx(s.x), v.sy(s.y)) : ctx.moveTo(v.sx(s.x), v.sy(s.y))));
      ctx.stroke();
    });
  }
  // Point de décollage (0, 0)
  ctx.fillStyle = C.home;
  ctx.fillRect(v.sx(0) - 7, v.sy(0) - 7, 14, 14);
  ctx.fillStyle = '#fff'; ctx.font = `bold 9px ${MONO}`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText('0', v.sx(0), v.sy(0) + 0.5);
  ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
}

// Fin de chaque bloc : orientation du nez. Un seul repère par position (cap final ; une rotation
// sur place remplace la flèche du déplacement qui la précède), le bloc sélectionné en bleu plein.
function drawHeadings(ctx, segments, selected, v) {
  const marks = new Map();
  segments.forEach((seg) => {
    if (seg.step_index < 0) return;
    const key = `${seg.end.x.toFixed(2)},${seg.end.y.toFixed(2)}`;
    const prev = marks.get(key);
    marks.set(key, { seg, selected: seg.step_index === selected || Boolean(prev?.selected) });
  });
  marks.forEach(({ seg, selected: isSel }) => {
    triangle(ctx, v.sx(seg.end.x), v.sy(seg.end.y), seg.end.yaw_deg, isSel ? 13 : 10, isSel ? C.selected : C.step, C.path);
  });
}

function drawTop(canvas, plan, selected, pose) {
  const { ctx, w, h } = fitCanvas(canvas);
  ctx.clearRect(0, 0, w, h);
  const samples = plan?.samples ?? [];
  const v = viewTransform(samples, w, h);
  drawGrid(ctx, w, h, v);
  drawPathAndHome(ctx, samples, v);
  drawHeadings(ctx, plan?.segments ?? [], selected, v);
  if (pose) triangle(ctx, v.sx(pose.x), v.sy(pose.y), pose.yaw_deg, 15, C.drone, '#fff');
}

function profileChart(canvas) {
  return new Chart(canvas, {
    type: 'line',
    data: { datasets: [
      { label: 'Hauteur', data: [], borderColor: C.path, backgroundColor: 'rgba(37,99,235,0.08)', fill: 'start', borderWidth: 2.5, pointRadius: 0 },
      { label: 'Plafond', data: [], borderColor: C.danger, borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0, fill: false },
      { label: 'Curseur', data: [], borderColor: C.drone, borderWidth: 1.5, pointRadius: [0, 5], pointBackgroundColor: C.drone, fill: false },
    ] },
    options: {
      animation: false, responsive: true, maintainAspectRatio: false, parsing: false,
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      scales: {
        x: { type: 'linear', min: 0, border: { display: false }, grid: { color: C.grid },
          ticks: { color: C.text, font: { family: MONO, size: 10 }, callback: (v) => `${+Number(v).toFixed(1)} s` } },
        y: { min: 0, border: { display: false }, grid: { color: C.grid },
          ticks: { color: C.text, font: { family: MONO, size: 10 }, callback: (v) => `${v} m` } },
      },
    },
  });
}

function renderTimeline(plan, selected, steps) {
  const track = $('#tl-track');
  track.replaceChildren(...(plan?.segments ?? []).map((seg) => {
    const el = document.createElement('div');
    const kind = seg.step_index < 0 ? 'k-system' : (KIND_CLASS[steps[seg.step_index]?.type] ?? '');
    el.className = `tl-block ${kind}${seg.step_index === selected && selected >= 0 ? ' sel' : ''}`;
    el.style.flexGrow = String(Math.max(seg.duration, 0.05));
    el.dataset.step = String(seg.step_index);
    el.title = `${seg.label} — ${seg.duration.toFixed(2)} s`;
    el.append(Object.assign(document.createElement('b'), { textContent: seg.label }),
      Object.assign(document.createElement('span'), { textContent: `${seg.duration.toFixed(1)} s` }));
    return el;
  }));
  $('#tl-total').textContent = plan ? `${plan.total_s.toFixed(1)} s au total` : '';
}

const readout = (t, pose, seg) => `t ${t.toFixed(1)} s · z ${pose.z.toFixed(2)} m · cap ${pose.yaw_deg.toFixed(0)}° · `
  + `R${seg.rc.roll} P${seg.rc.pitch} Y${seg.rc.yaw} T${seg.rc.throttle} · ${seg.rc.armed ? 'ARMÉ' : 'désarmé'}`;

export function createIndoorViews({ onSelectStep }) {
  const top = $('#iv-top');
  const chart = profileChart($('#iv-profile'));
  let plan = null;
  let selectedIndex = null;
  let cursorT = 0;

  const redrawTop = () => drawTop(top, plan, selectedIndex, plan ? poseAt(plan.samples, cursorT) : null);
  new ResizeObserver(redrawTop).observe(top);
  document.fonts?.load(`10px ${MONO}`).then(() => { chart.update('none'); redrawTop(); }).catch(() => {});
  $('#tl-track').addEventListener('click', (e) => {
    const step = Number(e.target.closest('.tl-block')?.dataset.step);
    if (step >= 0) onSelectStep(step);
  });

  function setCursor(t) {
    cursorT = t;
    redrawTop();
    const pose = plan ? poseAt(plan.samples, t) : null;
    chart.data.datasets[2].data = pose ? [{ x: t, y: 0 }, { x: t, y: pose.z }] : [];
    chart.update('none');
    $('#tl-cursor').style.left = plan?.total_s ? `${Math.min(100, (t / plan.total_s) * 100)}%` : '0';
    $('#tl-readout').textContent = pose ? readout(t, pose, plan.segments[pose.seg]) : '';
  }

  return {
    update(nextPlan, ind) {
      plan = nextPlan;
      selectedIndex = ind.steps.findIndex((s) => s.id === ind.selected);
      const samples = plan?.samples ?? [];
      const total = plan?.total_s ?? 1;
      chart.data.datasets[0].data = samples.map((s) => ({ x: s.t, y: s.z }));
      chart.data.datasets[1].data = [{ x: 0, y: ind.ceiling_m }, { x: total, y: ind.ceiling_m }];
      chart.options.scales.x.max = total;
      chart.options.scales.y.max = Math.ceil(Math.max(ind.ceiling_m * 1.15, ...samples.map((s) => s.z + 0.2)) * 2) / 2;
      renderTimeline(plan, selectedIndex, ind.steps);
      setCursor(Math.min(cursorT, total));
    },
    setCursor,
  };
}
