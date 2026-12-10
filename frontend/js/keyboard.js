// Raccourcis clavier (inactifs pendant la saisie dans un champ).
//   Ctrl+Z / Ctrl+Y (ou Ctrl+Maj+Z) : annuler / rétablir   Suppr : supprimer la sélection
//   Espace : centrer la carte sur la mission                1-6 : outils    Échap / Entrée
//   (onglet Intérieur : Espace / Échap = ARRÊT D'URGENCE, géré par indoor-run.js)

export function bindKeyboard({ store, modes, setMode, removeSelected, finishPolygon, fit }) {
  document.addEventListener('keydown', (e) => {
    if (e.target.closest('input, select, textarea')) return;
    if (document.body.classList.contains('indoor')) return; // raccourcis propres au séquenceur (indoor-run.js)
    const key = e.key.toLowerCase();
    if (e.ctrlKey && key === 'z') { e.preventDefault(); if (e.shiftKey) store.redo(); else store.undo(); return; }
    if (e.ctrlKey && key === 'y') { e.preventDefault(); store.redo(); return; }
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (key === ' ') { e.preventDefault(); fit(); return; }
    if (key === 'escape') { setMode('points'); store.set({ selected: null }); return; }
    if (key === 'enter') { finishPolygon(); return; }
    if (key === 'delete' || key === 'backspace') { e.preventDefault(); removeSelected(); return; }
    const n = Number.parseInt(e.key, 10);
    if (n >= 1 && n <= modes.length) setMode(modes[n - 1]);
  });
}
