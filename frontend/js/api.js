// Client HTTP vers le serveur local (jeton de session obligatoire).

const TOKEN_KEY = 'drone_mission_planner_token';
const token = new URLSearchParams(location.search).get('token') || sessionStorage.getItem(TOKEN_KEY) || '';
if (token) sessionStorage.setItem(TOKEN_KEY, token);

export async function api(path, { method = 'GET', body } = {}) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-App-Token': token },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error('Serveur local injoignable');
  }
  let json;
  try {
    json = await res.json();
  } catch {
    throw new Error(`Réponse invalide du serveur (${res.status})`);
  }
  if (!res.ok || !json.success) throw new Error(json.error || `Erreur ${res.status}`);
  return json.data;
}

export const post = (path, body) => api(path, { method: 'POST', body });
