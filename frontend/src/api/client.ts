export const API_BASE = (import.meta as any).env?.VITE_API_BASE || '';

export function getInitData(): string {
  // Telegram WebApp provides initData (preferred)
  const tg = (window as any).Telegram?.WebApp;
  if (tg?.initData) return tg.initData;

  // Fallbacks for some Telegram clients / debug cases
  try {
    const hash = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : window.location.hash;
    const hashParams = new URLSearchParams(hash);
    const fromHash = hashParams.get('tgWebAppData');
    if (fromHash) return fromHash;
  } catch {}

  try {
    const q = new URLSearchParams(window.location.search);
    const fromQuery = q.get('tgWebAppData');
    if (fromQuery) return fromQuery;
  } catch {}

  return '';
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const initData = getInitData();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string> || {}),
  };
  if (initData) headers['X-Telegram-Init-Data'] = initData;

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || JSON.stringify(data);
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  auth: () => request<any>('/api/auth', { method: 'POST' }),
  activeGames: () => request<any[]>('/api/games/active'),
  getGame: (id: string) => request<any>(`/api/games/${id}`),
  createGame: (payload: any) => request<any>('/api/games', { method: 'POST', body: JSON.stringify(payload) }),
  joinGame: (id: string) => request<any>(`/api/games/${id}/join`, { method: 'POST' }),
  move: (id: string, payload: any) => request<any>(`/api/games/${id}/move`, { method: 'POST', body: JSON.stringify(payload) }),
  resign: (id: string) => request<any>(`/api/games/${id}/resign`, { method: 'POST' }),
  draw: (id: string) => request<any>(`/api/games/${id}/draw`, { method: 'POST' }),
  postpone: (id: string) => request<any>(`/api/games/${id}/postpone`, { method: 'POST' }),
  heartbeat: (id: string) => request<any>(`/api/games/${id}/heartbeat`, { method: 'POST' }),
  matchmakingJoin: (payload: any) => request<any>('/api/matchmaking/join', { method: 'POST', body: JSON.stringify(payload) }),
  matchmakingCancel: () => request<any>('/api/matchmaking/cancel', { method: 'POST' }),
  rating: (pool: string) => request<any>(`/api/rating?pool=${encodeURIComponent(pool)}`),
  me: () => request<any>('/api/stats/me'),
  setLanguage: (lang: string) => request<any>(`/api/settings/language?lang=${encodeURIComponent(lang)}`, { method: 'POST' }),
};

export function wsUrl(gameId: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const base = (import.meta as any).env?.VITE_WS_BASE || `${proto}//${window.location.host}`;
  return `${base}/ws/games/${gameId}`;
}
