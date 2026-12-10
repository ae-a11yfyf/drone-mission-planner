// Coupe altimétrique interactive (Chart.js) : sol sable, trajectoire bleue → rouge sous la marge.
// `view` = { profile, wpIndexSet } : données courantes lues par les rappels du graphique.

import { fmtDistance } from './util.js';

const C = {
  ground: '#B8AE9F', groundFill: 'rgba(184,174,159,0.30)', drone: '#2563EB', danger: '#DC2626',
  margin: 'rgba(220,38,38,0.40)', grid: 'rgba(31,36,33,0.06)', text: '#6B706C', title: '#1F2421',
};
const MONO = '"JetBrains Mono", "Cascadia Mono", Consolas, monospace';
const TICK_FONT = { family: MONO, size: 10.5 };

function datasets(view) {
  // Rouge : sous la marge de sécurité, ou pente trop raide pour une aile volante.
  const bad = (i) => view.profile?.danger[i] || view.profile?.steep?.[i];
  return [
    { label: 'Sol', data: [], borderColor: C.ground, backgroundColor: C.groundFill, fill: 'start', borderWidth: 1.5, pointRadius: 0, order: 3 },
    { label: 'Marge', data: [], borderColor: C.margin, borderDash: [4, 4], borderWidth: 1, pointRadius: 0, fill: false, order: 2 },
    {
      label: 'Drone', data: [], borderColor: C.drone, borderWidth: 2.5, fill: false, order: 1,
      pointRadius: (ctx) => (view.wpIndexSet.has(ctx.dataIndex) ? 3.5 : 0),
      pointBackgroundColor: '#fff', pointBorderColor: C.drone,
      segment: { borderColor: (ctx) => (bad(ctx.p0DataIndex) || bad(ctx.p1DataIndex) ? C.danger : C.drone) },
    },
  ];
}

function tooltip(view) {
  return {
    backgroundColor: '#FFFFFF', borderColor: '#E5DFD6', borderWidth: 1, titleColor: C.title, bodyColor: C.text,
    titleFont: { family: MONO, weight: '600' }, bodyFont: { family: MONO }, padding: 10, cornerRadius: 8,
    callbacks: {
      title: (items) => fmtDistance(items[0]?.parsed.x),
      label: (item) => `${item.dataset.label} : ${Math.round(item.parsed.y)} m`,
      afterBody: (items) => {
        const i = items[0]?.dataIndex;
        if (!view.profile || i == null) return '';
        return `Hauteur sol : ${Math.round(view.profile.drone_m[i] - view.profile.terrain_m[i])} m`;
      },
    },
  };
}

function options(view, onHover) {
  return {
    animation: false,
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: 'index', intersect: false },
    scales: {
      x: { type: 'linear', border: { display: false }, grid: { color: C.grid },
        ticks: { color: C.text, font: TICK_FONT, maxTicksLimit: 10, callback: (v) => fmtDistance(v) } },
      y: { border: { display: false }, grid: { color: C.grid },
        ticks: { color: C.text, font: TICK_FONT, callback: (v) => `${v} m` } },
    },
    plugins: { legend: { display: false }, tooltip: tooltip(view) },
    onHover: (_e, elements) => {
      const i = elements[0]?.index;
      if (view.profile && i != null) onHover(view.profile.lat[i], view.profile.lon[i]);
    },
  };
}

export function createProfile(canvas, { onHover, onLeave }) {
  const view = { profile: null, wpIndexSet: new Set() };
  const chart = new Chart(canvas, { type: 'line', data: { datasets: datasets(view) }, options: options(view, onHover) });
  canvas.addEventListener('mouseleave', onLeave);
  // Le canvas ne se redessine pas seul : on le rafraîchit une fois les polices embarquées chargées.
  document.fonts.load(`10px ${MONO}`).then(() => chart.update('none')).catch(() => {});

  return {
    update(analysis, margin) {
      const p = analysis?.profile ?? null;
      view.profile = p;
      view.wpIndexSet = new Set(p?.wp_index ?? []);
      canvas.parentElement.classList.toggle('empty', !p);
      const xy = (ys) => (p ? p.distance_m.map((x, i) => ({ x, y: ys[i] })) : []);
      chart.data.datasets[0].data = xy(p?.terrain_m);
      chart.data.datasets[1].data = xy(p?.terrain_m.map((t) => t + margin));
      chart.data.datasets[2].data = xy(p?.drone_m);
      chart.update('none');
    },
  };
}
