// Store immuable minimal avec historique (annuler / rétablir) sur la géométrie de mission.

const HISTORY_LIMIT = 100;
const TRACKED_KEYS = ['home', 'waypoints', 'pois', 'survey'];

const snapshot = (state) => Object.fromEntries(TRACKED_KEYS.map((k) => [k, state[k]]));

export function createStore(initial) {
  let state = Object.freeze({ ...initial });
  let past = [];
  let future = [];
  const listeners = new Set();

  const emit = (prev) => listeners.forEach((fn) => fn(state, prev));

  function set(patch, { history = false } = {}) {
    const changes = typeof patch === 'function' ? patch(state) : patch;
    if (!changes) return;
    if (history) {
      past = [...past.slice(-(HISTORY_LIMIT - 1)), snapshot(state)];
      future = [];
    }
    const prev = state;
    state = Object.freeze({ ...state, ...changes });
    emit(prev);
  }

  function travel(from, to) {
    if (!from.length) return [from, to];
    const target = from[from.length - 1];
    const prev = state;
    const nextTo = [...to, snapshot(state)];
    state = Object.freeze({ ...state, ...target, selected: null });
    emit(prev);
    return [from.slice(0, -1), nextTo];
  }

  return {
    get: () => state,
    set,
    undo() { [past, future] = travel(past, future); },
    redo() { [future, past] = travel(future, past); },
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}
