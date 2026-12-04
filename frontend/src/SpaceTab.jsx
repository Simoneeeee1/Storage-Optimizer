import React, { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, File, FolderOpen, RefreshCw, ShieldCheck, ShieldPlus, Trash2 } from 'lucide-react';
import { API, extractError } from './api';
import { formatSize } from './fileFilters';
import RevealButton from './RevealButton';

const bytes = value => formatSize((value || 0) / 1024 ** 3);
const dateTime = value => new Date(value).toLocaleString('it-IT', { dateStyle: 'short', timeStyle: 'short' });

export default function SpaceTab({ revision, onError, dryRun, scanRunning, onChanged, syncNote }) {
  const [view, setView] = useState('folders');
  const [root, setRoot] = useState('');
  const [changes, setChanges] = useState(false);
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [loading, setLoading] = useState(true);
  const [protecting, setProtecting] = useState(null);
  const [trashing, setTrashing] = useState(null);
  const inFlight = useRef(false);
  const trash = async file => {
    if (inFlight.current || scanRunning) return;
    const message = dryRun
      ? `Simulare lo spostamento nel cestino?\n${file.name}\n${file.path}\n${bytes(file.size_bytes)}\nNessun file verra modificato.`
      : `Spostare questo file nel cestino?\n${file.name}\n${file.path}\n${bytes(file.size_bytes)}\nPotrebbe essere l'unica copia disponibile.${syncNote ? syncNote(file.path) : ''}`;
    if (!window.confirm(message)) return;
    inFlight.current = true; setTrashing(file.id);
    try {
      const response = await fetch(`${API}/space/${file.id}/trash`, { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ dry_run: dryRun, confirm_real: !dryRun }) });
      if (!response.ok) throw new Error(await extractError(response));
      setRetry(value => value + 1);
      onChanged();
    } catch (failure) { onError(failure.message); }
    finally { inFlight.current = false; setTrashing(null); }
  };
  const protect = async folder => {
    if (protecting || !window.confirm(`Proteggere questa cartella e tutto il suo contenuto dalla pulizia?\n${folder.path}`)) return;
    setProtecting(folder.path);
    try {
      const response = await fetch(`${API}/exceptions`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ type: 'FOLDER', real_path: folder.path }) });
      if (!response.ok) throw new Error(await extractError(response));
      setRetry(value => value + 1);
    } catch (failure) { onError(failure.message); }
    finally { setProtecting(null); }
  };
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    const params = new URLSearchParams({ page, changes });
    if (root) params.set('root', root);
    fetch(`${API}/space?${params}`, { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error(await extractError(response));
        return response.json();
      }).then(value => {
        if (controller.signal.aborted) return;
        setData(value); setError('');
        if (page !== value.page) setPage(value.page);
      }).catch(failure => { if (!controller.signal.aborted) setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [revision, root, changes, page, retry]);
  const run = data?.run;
  const chooseView = value => { setView(value); setRoot(''); setChanges(false); setPage(1); };
  const maxFolder = Math.max(1, ...(data?.folders ?? []).map(folder => folder.size_bytes));
  return <section aria-label="Spazio nelle cartelle analizzate" aria-busy={loading}>
    <div className="flex flex-wrap justify-between gap-3 items-center mb-5">
      <h2 className="font-semibold text-ink" title="Dimensioni logiche dei file leggibili, incluse le sottocartelle. File nascosti e collegamenti esclusi.">Spazio nelle cartelle analizzate</h2>
      <div className="flex border border-line rounded overflow-hidden" role="group" aria-label="Vista spazio">
        {[['folders', 'Cartelle', FolderOpen], ['files', 'File piu grandi', File]].map(([value, label, Icon]) =>
          <button key={value} onClick={() => chooseView(value)} aria-pressed={view === value}
            className={`flex items-center gap-2 px-3 h-9 text-xs ${view === value ? 'bg-blue-50 text-blue-700' : 'text-muted hover:bg-field'}`}><Icon size={15} />{label}</button>)}
      </div>
    </div>
    {error && <div role="alert" className="flex items-center gap-2 mb-4 text-sm text-red-700">{error}<button onClick={() => setRetry(value => value + 1)} title="Riprova" aria-label="Riprova spazio"><RefreshCw size={16} /></button></div>}
    {!!data?.disks.length && <dl className="flex flex-wrap gap-x-8 gap-y-3 border-b border-line pb-4 mb-5">
      {data.disks.map(disk => <div key={disk.path}><dt className="text-xs text-muted break-all">Spazio libero sul disco · {disk.path}</dt>
        <dd className="mt-1 text-lg font-semibold text-ink">{bytes(disk.free_bytes)} <span className="text-xs font-normal text-muted">su {bytes(disk.total_bytes)}</span></dd></div>)}
    </dl>}
    {!run ? <p role="status" className="py-10 text-sm text-muted text-center">{loading ? 'Caricamento...' : 'Nessuna misurazione disponibile per queste cartelle.'}</p> : <>
      <div className="flex flex-wrap justify-between gap-2 mb-4 text-xs text-muted">
        <span>{bytes(run.size_bytes)} · {run.file_count.toLocaleString('it-IT')} file · {dateTime(run.finished_at)}</span>
        <span>{run.duration_seconds.toLocaleString('it-IT')} s{loading ? ' · Aggiornamento...' : ''}</span>
      </div>
      {run.errors > 0 && <p role="status" className="text-sm text-amber-800 mb-4">Misurazione parziale: {run.errors} percorsi non leggibili. Confronto delle novita non disponibile.</p>}
      {data.latest_attempt && !run.errors && <p role="status" className="text-sm text-amber-800 mb-4">Ultima scansione parziale: {data.latest_attempt.errors} percorsi non leggibili. Sono mostrati gli ultimi dati completi.</p>}
      <div className="flex flex-wrap items-center justify-between gap-3 py-3 mb-4 border-y border-line">
        <p className="text-xs text-muted">{run.baseline_id
          ? `${run.new_large} nuovi file da 500 MB · ${run.modified_large} file grandi modificati · ${run.new_groups} nuovi gruppi di duplicati`
          : run.errors ? 'Ultima misurazione incompleta' : run.reference_stale ? 'Impostazioni cambiate: il confronto ripartira dalla prossima scansione' : 'Prima misurazione: riferimento creato per le prossime scansioni'}</p>
        {!!run.baseline_id && <button onClick={() => { setChanges(value => !value); setView('files'); setPage(1); }}
          aria-pressed={changes} className="inline-flex items-center gap-2 text-xs text-blue-700 py-1">
          {changes ? 'Mostra tutti' : 'Mostra novita'}<ArrowRight size={14} /></button>}
      </div>
      {root && <button onClick={() => { setRoot(''); setView('folders'); setPage(1); }} className="flex items-center gap-2 mb-4 text-xs text-blue-700 text-left break-all"><ArrowLeft size={15} className="shrink-0" />{root}</button>}
      {view === 'folders' ? <div className="divide-y divide-line">
        {data.folders.map(folder => <div key={folder.path} className="flex items-center gap-2 py-3 hover:bg-field">
          <button onClick={() => { setRoot(folder.path); setView('files'); setChanges(false); setPage(1); }}
          className="flex-1 min-w-0 flex items-center gap-3 py-1 text-left">
          <FolderOpen size={19} className="text-blue-700 shrink-0" />
          <span className="flex-1 min-w-0"><span className="block text-sm font-medium text-ink break-all">{folder.path}</span>
            <span className="block h-1.5 bg-line mt-2 max-w-sm rounded overflow-hidden"><span className="block h-full bg-blue-600" style={{ width: `${folder.size_bytes / maxFolder * 100}%` }} /></span>
            <span className="block mt-1 text-xs text-muted">{folder.count.toLocaleString('it-IT')} file</span></span>
          <span className="text-sm font-semibold text-ink whitespace-nowrap">{bytes(folder.size_bytes)}</span><ArrowRight size={15} className="text-muted shrink-0" />
          </button>
          <button onClick={() => protect(folder)} disabled={folder.protected || protecting !== null}
            title={folder.protected ? 'Cartella protetta nelle eccezioni' : 'Proteggi cartella'}
            aria-label={folder.protected ? 'Cartella protetta' : 'Proteggi cartella'}
            className="w-9 h-9 shrink-0 flex items-center justify-center rounded text-blue-700 disabled:text-emerald-700">
            {folder.protected ? <ShieldCheck size={17} /> : <ShieldPlus size={17} />}
          </button>
        </div>)}
      </div> : <>
        {!data.files.length ? <p className="py-10 text-center text-sm text-muted">{loading ? 'Caricamento...' : changes ? 'Nessuna novita nel confronto disponibile.' : 'Nessun file rilevato.'}</p> :
          <ul className="divide-y divide-line">{data.files.map(file => <li key={file.id} className="flex items-center gap-3 py-3">
            <File size={17} className="text-muted shrink-0 hidden sm:block" />
            <div className="min-w-0 flex-1"><p className="text-sm font-medium text-ink break-all">{file.name}</p>
              <p className="text-xs text-muted break-all mt-1">{file.path}</p>
              {file.change && <span className="text-xs text-blue-700">{file.change === 'new' ? 'Nuovo' : 'Modificato'}</span>}</div>
            <div className="shrink-0 text-right"><p className="text-xs sm:text-sm font-semibold text-ink whitespace-nowrap">{bytes(file.size_bytes)}</p>
              <div className="flex items-center justify-end">
                <RevealButton kind="space" id={file.id} onError={onError} />
                <button onClick={() => trash(file)}
                  disabled={scanRunning || trashing !== null || file.available === false || file.protected || file.action_state === 'trashed' || (dryRun && file.action_state === 'simulated')}
                  title={file.available === false ? file.availability_reason : file.protected ? 'File protetto o copia da conservare' : dryRun ? 'Simula cestino' : 'Sposta nel cestino'}
                  aria-label={dryRun ? `Simula cestino: ${file.name}` : `Sposta nel cestino: ${file.name}`}
                  className="w-9 h-9 flex items-center justify-center rounded text-muted hover:bg-red-50 hover:text-red-700 disabled:opacity-30"><Trash2 size={16} className={trashing === file.id ? 'animate-pulse' : ''} /></button>
              </div>
              {file.action_state && <span className="text-[10px] text-muted">{file.action_state === 'trashed' ? 'Spostato' : 'Simulato'}</span>}
            </div>
          </li>)}</ul>}
        <div className="flex justify-between items-center gap-3 mt-4 text-xs text-muted">
          <span>{data.total.toLocaleString('it-IT')} file</span><div className="flex items-center gap-2">
            <button disabled={page <= 1 || loading} onClick={() => setPage(value => value - 1)} title="Pagina precedente" aria-label="Pagina precedente file" className="p-2 disabled:opacity-30"><ChevronLeft size={16} /></button>
            <span>{data.page} / {data.pages}</span>
            <button disabled={page >= data.pages || loading} onClick={() => setPage(value => value + 1)} title="Pagina successiva" aria-label="Pagina successiva file" className="p-2 disabled:opacity-30"><ChevronRight size={16} /></button>
          </div></div>
      </>}
    </>}
  </section>;
}
