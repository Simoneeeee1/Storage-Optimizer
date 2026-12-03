import React, { useEffect, useRef, useState } from 'react';
import { Check, X } from 'lucide-react';
import { API, extractError } from './api';
import useDialogDismiss from './useDialogDismiss';

export default function BackupSettings({ onClose }) {
  const dialogRef = useRef(null);
  const [info, setInfo] = useState(null);
  const [limit, setLimit] = useState('10');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    dialogRef.current.showModal();
    const controller = new AbortController();
    fetch(`${API}/backups`, { signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error(await extractError(response));
      const data = await response.json();
      setInfo(data);
      setLimit(String(data.keep_last));
    }).catch(err => { if (err.name !== 'AbortError') setError(err.message); });
    return () => controller.abort();
  }, []);
  const save = async () => {
    setBusy(true);
    setError('');
    setSaved(false);
    try {
      const response = await fetch(`${API}/backups/policy`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ keep_last: Number(limit) }),
      });
      if (!response.ok) throw new Error(await extractError(response));
      setInfo(await response.json());
      setSaved(true);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  };
  const close = () => {
    if (busy) return;
    if (info && Number(limit) !== info.keep_last && !window.confirm('Scartare le modifiche ai backup non salvate?')) return;
    onClose();
  };
  const options = [...new Set([0, 10, 20, 50, ...(info ? [info.keep_last] : [])])].sort((a, b) => a - b);
  const dismiss = useDialogDismiss(close);
  return (
    <dialog ref={dialogRef} {...dismiss} aria-labelledby="backup-title"
      className="m-auto w-[calc(100%-2rem)] max-w-md max-h-[85vh] overflow-y-auto rounded-lg border border-line bg-panel text-ink p-0 backdrop:bg-black/70">
      <div className="flex items-center justify-between gap-3 px-5 py-4 border-b border-line">
        <h2 id="backup-title" className="text-lg font-bold">Backup del database</h2>
        <button onClick={close} disabled={busy} aria-label="Chiudi backup" title="Chiudi" className="p-2 disabled:opacity-40"><X size={18} /></button>
      </div>
      <div className="px-5 py-4 text-sm">
      {info ? <dl className="flex flex-wrap gap-x-8 gap-y-3 mb-5">
        <div><dt className="text-xs text-muted">Copie locali</dt><dd className="mt-1 font-semibold">{info.count}</dd></div>
        <div><dt className="text-xs text-muted">Spazio occupato</dt><dd className="mt-1 font-semibold">{(info.size_bytes / 1024 ** 2).toLocaleString('it-IT', { maximumFractionDigits: 1 })} MB</dd></div>
      </dl> : !error && <p role="status" className="text-muted mb-4">Caricamento...</p>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label htmlFor="backup-limit">Conserva</label>
        <select id="backup-limit" disabled={!info || busy} value={limit} onChange={event => { setLimit(event.target.value); setSaved(false); }}
          className="border border-line bg-field rounded px-2 py-2 min-w-0">
          {options.map(value => <option key={value} value={value}>{value ? `Ultimi ${value}` : 'Nessun limite'}</option>)}
        </select>
      </div>
      <p className="mt-4 text-xs text-muted leading-relaxed">Il limite vale dal prossimo backup automatico. Le copie precedenti a questo aggiornamento restano conservate. Il backup contiene il database, non i file personali.</p>
      {saved && <p role="status" className="mt-3 text-xs text-emerald-700">Preferenza salvata.</p>}
      {error && <p role="alert" className="mt-2 text-xs text-red-700 break-words">{error}</p>}
      </div>
      <div className="flex justify-end gap-3 px-5 py-4 border-t border-line text-sm">
        <button onClick={close} disabled={busy} className="px-3 py-2 disabled:opacity-40">Chiudi</button>
        <button onClick={save} disabled={!info || busy || Number(limit) === info.keep_last}
          className="inline-flex items-center gap-2 bg-blue-600 text-white rounded px-4 py-2 disabled:opacity-40" aria-label="Salva limite backup"><Check size={16} />{busy ? 'Salvataggio...' : 'Salva'}</button>
      </div>
    </dialog>
  );
}
