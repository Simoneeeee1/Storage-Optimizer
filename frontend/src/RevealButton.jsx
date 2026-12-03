import React, { useState } from 'react';
import { FolderOpen } from 'lucide-react';
import { API, extractError } from './api';

export default function RevealButton({ kind, id, onError }) {
  const [busy, setBusy] = useState(false);
  const reveal = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const response = await fetch(`${API}/reveal/${kind}/${id}`, { method: 'POST' });
      if (!response.ok) throw new Error(await extractError(response));
    } catch (error) { onError(error.message); }
    finally { setBusy(false); }
  };
  return <button onClick={reveal} disabled={busy} title="Mostra nella cartella" aria-label="Mostra nella cartella"
    className="inline-flex items-center justify-center w-9 h-9 shrink-0 rounded text-muted hover:bg-blue-50 hover:text-blue-700 disabled:opacity-40">
    <FolderOpen size={17} className={busy ? 'animate-pulse' : ''} />
  </button>;
}
