// Navigation carte réservée au clic droit (ou molette) maintenu : le clic gauche reste
// exclusivement dédié à l'édition (placer, dessiner, déplacer un point).

const PAN_BUTTONS = new Set([1, 2]); // 1 = molette, 2 = droit

export function enableButtonPan(map) {
  const el = map.getContainer();
  let pan = null; // { id, x, y }

  // Pas de menu contextuel natif sur la carte.
  el.addEventListener('contextmenu', (e) => e.preventDefault());

  // Empêche Leaflet (glisser de marqueur) et l'auto-défilement molette de réagir à ces boutons.
  el.addEventListener('mousedown', (e) => {
    if (!PAN_BUTTONS.has(e.button)) return;
    e.preventDefault();
    e.stopPropagation();
  }, true);

  el.addEventListener('pointerdown', (e) => {
    if (e.pointerType !== 'mouse' || !PAN_BUTTONS.has(e.button)) return;
    e.preventDefault();
    e.stopPropagation();
    pan = { id: e.pointerId, x: e.clientX, y: e.clientY };
    el.setPointerCapture(e.pointerId);
    el.classList.add('panning');
  }, true);

  el.addEventListener('pointermove', (e) => {
    if (!pan || e.pointerId !== pan.id) return;
    e.stopPropagation();
    map.panBy([pan.x - e.clientX, pan.y - e.clientY], { animate: false });
    pan = { ...pan, x: e.clientX, y: e.clientY };
  }, true);

  const end = (e) => {
    if (!pan || e.pointerId !== pan.id) return;
    if (el.hasPointerCapture(pan.id)) el.releasePointerCapture(pan.id);
    pan = null;
    el.classList.remove('panning');
  };
  el.addEventListener('pointerup', end, true);
  el.addEventListener('pointercancel', end, true);
}
