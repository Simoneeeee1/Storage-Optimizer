// In sviluppo (Vite su 5173) il backend e su un'altra porta; compilata, l'interfaccia e servita dal backend stesso.
export const API = import.meta.env.DEV ? 'http://127.0.0.1:8000/api' : '/api';

export async function extractError(response) {
  try {
    const data = await response.json();
    return typeof data.detail === 'string' ? data.detail : `Errore ${response.status}`;
  } catch { return `Errore ${response.status}`; }
}
