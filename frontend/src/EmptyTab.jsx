import React, { useEffect, useRef, useState } from 'react';
import { File, Folder, RefreshCw } from 'lucide-react';
import { API, extractError } from './api';
import RevealButton from './RevealButton';

// File da 0 byte e cartelle senza nulla dentro. Non liberano spazio, ma fanno ordine:
// il programma li mostra soltanto, decide sempre l'utente.
export default function EmptyTab({ revision, dryRun, scanRunning, syncNote, syncNoteAll, onChanged, onError, onDone }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [busyId, setBusyId] = useState(null);
  const [bulk, setBulk] = useState(null);
  const inFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    fetch(`${API}/empty`, { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error(await extractError(response));
        return response.json();
      })
      .then(value => { setItems(value); setError(''); })
      .catch(failure => { if (failure.name !== 'AbortError') setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [revision, retry]);

  const request = (item, action) => action === 'keep'
    ? fetch(`${API}/empty/${item.id}/keep`, { method: 'POST' })
    : fetch(`${API}/empty/${item.id}/trash`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dry_run: dryRun, confirm_real: !dryRun }) });

  const what = item => item.kind === 'FOLDER' ? 'questa cartella vuota' : 'questo file vuoto';

  const handleOne = async (item, action) => {
    if (inFlight.current || scanRunning) return;
    const message = action === 'keep'
      ? `Tenere ${what(item)}?\n${item.path}\nVerra aggiunto alle Eccezioni e non sara piu proposto.`
      : dryRun
        ? `Simulare lo spostamento nel cestino di ${what(item)}?\n${item.path}\nNessun elemento verra spostato.`
        : `Spostare nel cestino ${what(item)}?\n${item.path}\nPrima dello spostamento si controlla che sia ancora vuoto.${syncNote(item.path)}`;
    if (!window.confirm(message)) return;
    inFlight.current = true; setBusyId(item.id);
    try {
      const response = await request(item, action);
      if (!response.ok) throw new Error(await extractError(response));
      setItems(previous => previous.filter(row => row.id !== item.id));
      onChanged();
    } catch (failure) { onError(failure.message); setRetry(value => value + 1); }
    finally { inFlight.current = false; setBusyId(null); }
  };

  const handleAll = async action => {
    if (inFlight.current || scanRunning || !items.length) return;
    const list = [...items];
    const message = action === 'keep'
      ? `Tenere tutti i ${list.length} elementi vuoti?\nVerranno aggiunti alle Eccezioni e non saranno piu proposti.`
      : dryRun
        ? `Simulare lo spostamento nel cestino di tutti i ${list.length} elementi vuoti?\nNessun elemento verra spostato.`
        : `Spostare DAVVERO nel cestino tutti i ${list.length} elementi vuoti?\nOgnuno viene ricontrollato prima dello spostamento.${syncNoteAll(list.map(row => row.path))}`;
    if (!window.confirm(message)) return;
    inFlight.current = true;
    let done = 0, failed = 0, lastError = '';
    try {
      for (const [index, item] of list.entries()) {
        setBulk({ current: index + 1, total: list.length }); setBusyId(item.id);
        try {
          const response = await request(item, action);
          if (!response.ok) throw new Error(await extractError(response));
          done++;
        } catch (failure) { failed++; lastError = failure.message; }
      }
    } finally { inFlight.current = false; setBulk(null); setBusyId(null); }
    onDone(`${action === 'keep' ? 'Tenuti' : dryRun ? 'Simulazioni registrate' : 'Spostati nel cestino'}: ${done}${failed ? `, ${failed} non eseguiti (${lastError})` : ''}.`, failed > 0);
    setRetry(value => value + 1);
    onChanged();
  };

  const folders = items.filter(item => item.kind === 'FOLDER').length;
  const files = items.length - folders;
  const busy = busyId !== null || bulk !== null || scanRunning;

  return (
    <section aria-label="File e cartelle vuoti" className="space-y-4">
      <p className="text-xs text-muted">
        Trovati nell'ultima scansione. Le cartelle scelte per l'analisi, quelle di sistema e i file vuoti che servono ai programmi non vengono proposti.
      </p>
      {error && <div role="alert" className="flex items-center gap-2 text-sm text-red-700">{error}
        <button onClick={() => setRetry(value => value + 1)} title="Riprova" aria-label="Riprova"><RefreshCw size={16} /></button></div>}
      {items.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-line">
          <span className="text-xs text-muted"><span className="font-black text-ink">{folders}</span> cartelle e <span className="font-black text-ink">{files}</span> file vuoti</span>
          <div className="flex flex-wrap items-center gap-2">
            {bulk && <span role="status" className="text-xs text-muted">{bulk.current}/{bulk.total}…</span>}
            <button onClick={() => handleAll('keep')} disabled={busy}
              className="px-3 py-1.5 rounded-lg border border-line text-xs font-bold text-slate-700 hover:bg-slate-200 disabled:opacity-40">Tieni tutti</button>
            <button onClick={() => handleAll('trash')} disabled={busy}
              className="px-3 py-1.5 rounded-lg border border-line text-xs font-bold text-slate-700 hover:bg-red-600 hover:text-white disabled:opacity-40">
              {dryRun ? 'Simula cestino su tutti' : 'Sposta tutti nel cestino'}</button>
          </div>
        </div>
      )}
      {!items.length ? (
        <div className="text-center py-20 text-muted italic font-medium">
          {loading ? 'Caricamento...' : 'Nessun file o cartella vuota. La ricerca avviene a ogni scansione.'}
        </div>
      ) : items.map(item => (
        <div key={item.id} className="p-4 bg-panel border border-line rounded-xl flex flex-col gap-3 lg:flex-row lg:justify-between lg:items-center">
          <div className="flex items-center gap-4 min-w-0">
            <div className="p-2.5 bg-slate-100 text-slate-500 rounded-lg">{item.kind === 'FOLDER' ? <Folder size={20} /> : <File size={20} />}</div>
            <div className="min-w-0">
              <h3 className="font-semibold text-ink break-all">{item.name}</h3>
              <p className="text-xs text-muted">{item.kind === 'FOLDER' ? 'Cartella vuota' : 'File vuoto (0 byte)'}</p>
              <p className="text-xs text-muted break-all mt-1">{item.path}</p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <RevealButton kind="empty" id={item.id} onError={onError} />
            <button onClick={() => handleOne(item, 'trash')} disabled={busy}
              className="px-4 py-2 rounded-lg font-semibold text-sm border border-line text-slate-700 hover:bg-red-50 hover:border-red-200 hover:text-red-700 disabled:opacity-40">
              {busyId === item.id ? '…' : dryRun ? 'Simula cestino' : 'Sposta nel cestino'}</button>
            <button onClick={() => handleOne(item, 'keep')} disabled={busy}
              className="px-5 py-2 rounded-lg font-semibold text-sm bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40">
              {busyId === item.id ? '…' : 'Tieni'}</button>
          </div>
        </div>
      ))}
    </section>
  );
}
