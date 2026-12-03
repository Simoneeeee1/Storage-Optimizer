import React, { useState } from 'react';
import { FolderOpen, Plus } from 'lucide-react';
import { API, extractError } from './api';

export default function ExceptionForm({ onSaved, onError }) {
  const [type, setType] = useState('FILE');
  const [path, setPath] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [picking, setPicking] = useState(false);
  const browse = async () => {
    if (picking) return;
    setPicking(true);
    try {
      const response = await fetch(`${API}/exceptions/pick`, { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ type }) });
      if (!response.ok) throw new Error(await extractError(response));
      const result = await response.json();
      if (result.path) setPath(result.path);
    } catch (failure) { onError(failure.message); }
    finally { setPicking(false); }
  };
  const submit = async event => {
    event.preventDefault();
    if (busy || picking || !path.trim()) return;
    setBusy(true);
    try {
      const response = await fetch(`${API}/exceptions`, { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ type, real_path: path.trim(), name: name.trim() || null }) });
      if (!response.ok) throw new Error(await extractError(response));
      setPath(''); setName('');
      onSaved();
    } catch (failure) { onError(failure.message); }
    finally { setBusy(false); }
  };
  return <form onSubmit={submit} aria-label="Nuova eccezione" className="space-y-2">
    <div className="flex flex-wrap gap-2">
      <select aria-label="Tipo eccezione" value={type} onChange={event => { setType(event.target.value); setPath(''); }}
        disabled={busy || picking} className="h-10 rounded border border-line bg-field px-2 text-sm">
        <option value="FILE">File</option><option value="FOLDER">Cartella</option>
      </select>
      <input aria-label="Percorso completo eccezione" required value={path} onChange={event => setPath(event.target.value)}
        placeholder="Percorso completo" disabled={busy || picking}
        className="flex-1 min-w-[160px] h-10 rounded border border-line bg-field px-3 text-sm" />
      <button type="button" onClick={browse} disabled={busy || picking} title="Sfoglia file e cartelle" aria-label="Sfoglia"
        className="h-10 w-10 shrink-0 flex items-center justify-center rounded border border-line text-blue-700 disabled:opacity-40"><FolderOpen size={18} className={picking ? 'animate-pulse' : ''} /></button>
      <button type="submit" disabled={busy || picking || !path.trim()} className="inline-flex h-10 items-center gap-2 rounded bg-blue-600 px-3 text-xs font-semibold text-white disabled:opacity-40"><Plus size={16} />{busy ? 'Salvataggio...' : 'Aggiungi'}</button>
    </div>
    <input aria-label="Nome eccezione" value={name} maxLength={255} onChange={event => setName(event.target.value)}
      placeholder="Nome facoltativo" disabled={busy || picking} className="w-full h-9 rounded border border-line bg-field px-3 text-xs text-muted" />
    {picking && <p role="status" className="text-xs text-muted">Selezione aperta in una finestra di sistema...</p>}
  </form>;
}
