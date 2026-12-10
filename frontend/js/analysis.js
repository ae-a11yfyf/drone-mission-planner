// Analyse de mission côté serveur (relief, profil, batterie), relancée à chaque modification.

import { post } from './api.js';
import { analysisInputs, missionChanged, toMissionPayload } from './mission.js';
import { debounce } from './util.js';

const DEBOUNCE_MS = 250;

export function bindAnalysis(store) {
  let seq = 0;

  const run = debounce(async () => {
    const s = store.get();
    const id = ++seq;
    if (!s.waypoints.length) {
      store.set({ analysis: null, analysisStatus: 'idle' });
      return;
    }
    store.set({ analysisStatus: 'loading' });
    try {
      const analysis = await post('/api/mission/analyze', toMissionPayload(s));
      if (id === seq) store.set({ analysis, analysisFor: analysisInputs(s), analysisStatus: 'ok', analysisError: null });
    } catch (e) {
      if (id === seq) store.set({ analysisStatus: 'error', analysisError: e.message });
    }
  }, DEBOUNCE_MS);

  store.subscribe((s, prev) => {
    if (missionChanged(s, prev)) run();
  });
}
