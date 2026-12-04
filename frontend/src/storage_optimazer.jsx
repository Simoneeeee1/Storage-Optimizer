import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import {
  ShieldCheck, Clock, Database, History,
  Search, Plus, Trash2, Copy,
  RefreshCw, X, FolderOpen, BarChart3, Square
} from 'lucide-react';
import AuditTab from './AuditTab';
import DuplicatesTab from './DuplicatesTab';
import ScanFoldersDialog from './ScanFoldersDialog';
import BackupSettings from './BackupSettings';
import useStorageData from './useStorageData';
import RevealButton from './RevealButton';
import SpaceTab from './SpaceTab';
import ExceptionForm from './ExceptionForm';
import { API, extractError } from './api';
import StatisticsTab from './StatisticsTab';
import { initialFilters, filterRows, filterDuplicateGroups, formatSize } from './fileFilters';




// Utilities

const formatDate = (ts) => {
  // Senza una data non mostriamo per errore l'inizio dell'epoca Unix.
  if (!ts) return '—';
  return new Date(ts).toLocaleDateString('it-IT');
};

const formatPath = (p) => p.length > 52 ? '…' + p.slice(-52) : p;

/**
 * Formatta il tempo rimanente ricevuto dal backend.
 * Se il backend cambia formato (es. secondi interi),
 * basta aggiornare questa funzione senza toccare il resto del componente.
 * Attualmente il backend restituisce una stringa tipo "3h".
 */
function formatRemainingTime(value) {
  if (!value && value !== 0) return '—';
  return String(value); // es. "3h" già formattato dal backend
}


// Toast

const Toast = ({ toasts }) => (
  <div role="status" aria-live="polite" className="fixed bottom-6 right-4 max-w-[calc(100%-2rem)] z-50 flex flex-col gap-2 pointer-events-none">
    {toasts.map(t => (
      <div
        key={t.id}
        className={`flex items-center gap-3 px-4 py-3 rounded-lg shadow-sm border text-sm font-semibold break-words min-w-0
          transition-all duration-300 animate-slide-in
          ${t.type === 'success'
            ? 'bg-emerald-50 border-emerald-300 text-emerald-700'
            : t.type === 'error'
            ? 'bg-red-50 border-red-300 text-red-700'
            : 'bg-slate-100 border-slate-400 text-slate-800'
          }`}
      >
        <span>{t.type === 'success' ? '✓' : t.type === 'error' ? '✕' : 'ℹ'}</span>
        <span className="min-w-0 break-words">{t.message}</span>
      </div>
    ))}
  </div>
);

const useToast = () => {
  const [toasts, setToasts] = useState([]);
  const counter = useRef(0);

  const addToast = useCallback((message, type = 'success', duration = 3500) => {
    const id = ++counter.current;
    setToasts(prev => [...prev, { id, message, type }]);
    setTimeout(() => setToasts(prev => prev.filter(t => t.id !== id)), duration);
  }, []);

  return { toasts, addToast };
};


// DuplicateGroup

// App

const App = () => {
  const [activeTab, setActiveTab]                 = useState('notifications');
  const [totalSaved, setTotalSaved]               = useState(0);
  const [keptCount, setKeptCount]                 = useState(0);
  const [dryRun, setDryRun]                       = useState(true);
  const [modeBusy, setModeBusy]                   = useState(false);
  const [modeLoaded, setModeLoaded]               = useState(false);
  const [auditFilters, setAuditFilters]           = useState({ ...initialFilters, sort: 'date_desc' });
  const [applyingAuditId, setApplyingAuditId]     = useState(null);
  const [restoringAuditId, setRestoringAuditId]   = useState(null);
  const auditActionInFlight = useRef(false);
  const [deletingDupId, setDeletingDupId]         = useState(null);
  const duplicateActionInFlight = useRef(false);
  const [choosingDupId, setChoosingDupId] = useState(null);
  const [scanRunning, setScanRunning]             = useState(false);
  const [scanProgress, setScanProgress]           = useState(null);
  const [scanCooldown, setScanCooldown]           = useState(false);
  const [showScanFolders, setShowScanFolders]     = useState(false);
  const [showBackups, setShowBackups] = useState(false);
  const [scanMinSizeMb, setScanMinSizeMb]         = useState(10.24);

  // Una richiesta alla volta evita doppie conferme sulla stessa notifica.
  const [actioningNotifId, setActioningNotifId]   = useState(null);
  const [proposalSort, setProposalSort] = useState('size_desc');
  const [proposalType, setProposalType] = useState('all');
  // Operazione su tutti gli elementi: una richiesta alla volta, con avanzamento visibile.
  const [bulk, setBulk] = useState(null);

  const [auditSearch, setAuditSearch]             = useState('');
  const [searchTerm, setSearchTerm]               = useState('');

  const { toasts, addToast } = useToast();


  const { notifications, exceptions, duplicates, setDuplicates, loadingDuplicates,
    status, revision, connectionError, fetchData, fetchDuplicates, invalidateDuplicates } = useStorageData();

  useEffect(() => {
    if (!status) return;
    setTotalSaved(status.total_saved ?? 0);
    setKeptCount(status.kept_count ?? 0);
    setDryRun(status.dry_run ?? true);
    setModeLoaded(true);
    setScanRunning(status.scan_running ?? false);
    setScanProgress(status.scan_progress ?? null);
    setScanMinSizeMb(status.scan_min_size_mb ?? 10.24);
  }, [status]);

  // Cartelle sincronizzate (OneDrive e simili): lo spostamento nel cestino arriva anche online.
  const syncProviderFor = path => {
    const value = (path || '').toLowerCase();
    const hit = (status?.sync?.prefixes ?? []).find(({ path: root }) => {
      const base = root.toLowerCase().replace(/[\\/]+$/, '');
      return value === base || value.startsWith(base + '\\') || value.startsWith(base + '/');
    });
    return hit?.provider ?? null;
  };
  const syncNote = path => {
    const provider = syncProviderFor(path);
    return provider ? `\n\nAttenzione: il file e in una cartella sincronizzata con ${provider}. Spostarlo nel cestino lo elimina anche online e dagli altri dispositivi collegati.` : '';
  };
  const syncNoteAll = paths => {
    const providers = paths.map(syncProviderFor).filter(Boolean);
    return providers.length ? `\n\nAttenzione: ${providers.length} di questi file sono in cartelle sincronizzate con ${[...new Set(providers)].join(', ')}. Spostarli nel cestino li elimina anche online e dagli altri dispositivi collegati.` : '';
  };

  const handleCancelScan = async () => {
    try {
      const response = await fetch(`${API}/scan/cancel`, { method: 'POST' });
      if (!response.ok) throw new Error(await extractError(response));
      await fetchData();
    } catch (error) { addToast(error.message, 'error'); }
  };

  // Handlers
  const handleApplySimulation = async row => {
    if (auditActionInFlight.current || dryRun || scanRunning) return;
    if (!window.confirm(`Spostare davvero nel cestino ${row.item_name}?\n${row.real_path}`)) return;
    auditActionInFlight.current = true;
    setApplyingAuditId(row.id);
    try {
      const res = await fetch(`${API}/audit/${row.id}/apply`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm_real: true }),
      });
      if (!res.ok) throw new Error(await extractError(res));
      const data = await res.json();
      addToast(data.status === 'already_processed' ? 'Operazione gia eseguita.' : 'File spostato nel cestino.');
      await fetchData();
      await fetchDuplicates();
    } catch (err) { addToast(err.message, 'error'); }
    finally { setApplyingAuditId(null); auditActionInFlight.current = false; }
  };
  const handleModeChange = async () => {
    if (modeBusy || scanRunning || !modeLoaded) return;
    const nextDryRun = !dryRun;
    if (!nextDryRun && !window.confirm('Attivare la modalita reale? Le prossime operazioni sposteranno i file nel cestino. Gli elementi gestiti solo in simulazione saranno riproposti.')) return;
    setModeBusy(true);
    try {
      const res = await fetch(`${API}/mode`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dry_run: nextDryRun, confirm_real: !nextDryRun }),
      });
      if (!res.ok) throw new Error(await extractError(res));
      const data = await res.json();
      setDryRun(data.dry_run);
      addToast(data.dry_run ? 'Simulazione attiva.' : 'Modalita reale attiva.');
      await fetchData();
      await fetchDuplicates();
    } catch (err) { addToast(err.message, 'error'); }
    finally { setModeBusy(false); }
  };

  // Lo stato resta occupato fino alla risposta, non solo fino al primo click.
  const handleKeep = async (id) => {
    if (actioningNotifId) return;
    setActioningNotifId(id);
    try {
      const res = await fetch(`${API}/keep/${id}`, { method: 'POST' });
      if (!res.ok) throw new Error(await extractError(res));
      addToast('Elemento mantenuto.');
      fetchData();
    } catch (err) {
      addToast(err.message, 'error');
    } finally {
      setActioningNotifId(null);
    }
  };

  const handleDelete = async (id) => {
    if (actioningNotifId) return;
    const proposal = notifications.find(row => row.id === id);
    if (!proposal) return;
    if (!dryRun && !window.confirm(`Spostare nel cestino questo file?\n${proposal.name}\n${proposal.real_path}\n${formatSize(proposal.size_gb)}${syncNote(proposal.real_path)}`)) return;
    setActioningNotifId(id);
    try {
      const res = await fetch(`${API}/delete/${id}?dry_run=${dryRun}`, { method: 'POST' });
      if (!res.ok) throw new Error(await extractError(res));
      const result = await res.json();
      addToast(result.dry_run ? 'Simulazione registrata: nessun file spostato.' : 'Elemento spostato nel cestino.');
      fetchData();
    } catch (err) {
      addToast(err.message, 'error');
    } finally {
      setActioningNotifId(null);
    }
  };

  const handleReinstall = async row => {
    if (auditActionInFlight.current || scanRunning) return;
    if (!window.confirm(`Ripristinare davvero questo file dal cestino?\n${row.item_name}\n${row.real_path}\nIl file torna nella posizione originale. La modalita generale non cambia.`)) return;
    auditActionInFlight.current = true;
    setRestoringAuditId(row.id);
    try {
      const res = await fetch(`${API}/reinstall/${row.id}`, { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm_real: true }) });
      if (!res.ok) throw new Error(await extractError(res));
      const result = await res.json();
      addToast(result.status === 'already_processed' ? 'File gia ripristinato.' : 'File ripristinato dal cestino.');
      await fetchData();
      await fetchDuplicates();
    } catch (err) {
      // HTTP 501 = non supportato su questo SO; messaggio esplicito
      addToast(err.message, 'error', 5000);
    } finally {
      setRestoringAuditId(null);
      auditActionInFlight.current = false;
    }
  };

  const handleRemoveException = async (id) => {
    const exception = exceptions.find(row => row.id === id);
    if (!window.confirm(`Togliere la protezione a questo elemento?\n${exception?.name ?? ''}\n${exception?.real_path ?? ''}\nDalla prossima scansione potra essere proposto per la pulizia.`)) return;
    try {
      const res = await fetch(`${API}/exceptions/${id}`, { method: 'DELETE' });
      if (!res.ok) throw new Error(await extractError(res));
      addToast('Eccezione rimossa.', 'info');
      fetchData();
    } catch (err) {
      addToast(err.message, 'error');
    }
  };

  const handleChooseDuplicate = async id => {
    if (duplicateActionInFlight.current || scanRunning) return;
    duplicateActionInFlight.current = true; setChoosingDupId(id);
    try {
      const response = await fetch(`${API}/duplicates/${id}/keep`, { method: 'PUT' });
      if (!response.ok) throw new Error(await extractError(response));
      await fetchDuplicates();
      await fetchData();
      addToast('Copia da conservare aggiornata.');
    } catch (failure) { addToast(failure.message, 'error'); }
    finally { duplicateActionInFlight.current = false; setChoosingDupId(null); }
  };

  const handleDeleteDuplicate = async (dupId) => {
    if (duplicateActionInFlight.current) return;
    const copy = Object.values(duplicates).flat().find(file => file.id === dupId);
    if (!dryRun && !window.confirm(`Spostare nel cestino questa copia duplicata?\n${copy?.name ?? ''}\n${copy?.real_path ?? ''}\n${copy ? formatSize(copy.size_gb) : ''}\nLa copia scelta da conservare resta al suo posto.${syncNote(copy?.real_path)}`)) return;
    duplicateActionInFlight.current = true;
    invalidateDuplicates();
    setDeletingDupId(dupId);
    try {
      const res = await fetch(`${API}/duplicates/delete/${dupId}?dry_run=${dryRun}`, { method: 'POST' });
      if (!res.ok) throw new Error(await extractError(res));
      const result = await res.json();

      // Aggiornamento ottimistico — solo se il backend ha confermato
      setDuplicates(prev => {
        const updated = {};
        for (const [hash, files] of Object.entries(prev)) {
          const remaining = files.filter(f => f.id !== dupId);
          if (remaining.length > 1) updated[hash] = remaining;
        }
        return updated;
      });

      addToast(result.status === 'already_processed' ? 'Copia gia gestita.' : result.dry_run
        ? 'Simulazione registrata: nessun file spostato.' : 'Copia duplicata spostata nel cestino.');
      fetchData();
    } catch (err) {
      addToast(err.message, 'error');
    } finally {
      // Ricarichiamo i duplicati dal server anche dopo un errore,
      // così lo stato locale non diverge dal DB in caso di errore silenzioso
      // o di trigger trg_duplicate_orphan che marca ORPHAN l'ultimo file.
      await fetchDuplicates();
      setDeletingDupId(null);
      duplicateActionInFlight.current = false;
    }
  };

  // Ogni elemento passa dagli stessi controlli del singolo clic: il backend
  // ricontrolla inattivita, protezioni e copie prima di ogni spostamento.
  const runBulk = async (label, items, request) => {
    let done = 0, failed = 0, lastError = '';
    for (const [index, item] of items.entries()) {
      setBulk({ label, current: index + 1, total: items.length });
      try {
        const res = await request(item);
        if (!res.ok) throw new Error(await extractError(res));
        done++;
      } catch (err) { failed++; lastError = err.message; }
    }
    setBulk(null);
    return { done, failed, lastError };
  };

  const reportBulk = (verb, { done, failed, lastError }) => addToast(
    `${verb}: ${done} completati${failed ? `, ${failed} non eseguiti (${lastError})` : ''}.`,
    failed ? 'error' : 'success', failed ? 8000 : 4000);

  const handleBulkProposals = async action => {
    if (bulk || actioningNotifId || scanRunning) return;
    const items = [...filteredNotifications];
    if (!items.length) return;
    const total = formatSize(items.reduce((sum, row) => sum + (row.size_gb || 0), 0));
    const message = action === 'keep'
      ? `Mantenere tutti i ${items.length} file proposti (${total})?\nVerranno aggiunti alle Eccezioni e non saranno piu proposti. Puoi toglierli dalla scheda Eccezioni.`
      : dryRun
        ? `Simulare lo spostamento nel cestino di tutti i ${items.length} file proposti (${total})?\nNessun file viene spostato.`
        : `Spostare DAVVERO nel cestino tutti i ${items.length} file proposti (${total})?\nOgni file viene ricontrollato prima dello spostamento. Potrai recuperarli dal cestino finche non lo svuoti.${syncNoteAll(items.map(row => row.real_path))}`;
    if (!window.confirm(message)) return;
    if (action !== 'keep' && !dryRun && !window.confirm(`Ultima conferma: spostare nel cestino ${items.length} file (${total})?`)) return;
    let result;
    try {
      result = await runBulk(action === 'keep' ? 'Mantengo' : dryRun ? 'Simulo' : 'Sposto nel cestino', items, row => {
        setActioningNotifId(row.id);
        return fetch(action === 'keep' ? `${API}/keep/${row.id}` : `${API}/delete/${row.id}?dry_run=${dryRun}`, { method: 'POST' });
      });
    } finally { setActioningNotifId(null); setBulk(null); }
    reportBulk(action === 'keep' ? 'Mantenuti' : dryRun ? 'Simulazioni registrate' : 'Spostati nel cestino', result);
    await fetchData();
    await fetchDuplicates();
  };

  const handleBulkDuplicates = async () => {
    if (bulk || duplicateActionInFlight.current || scanRunning) return;
    // Solo le copie extra: in ogni gruppo la copia da conservare resta dov'e.
    const items = Object.values(filteredDuplicates).flatMap(files => files.filter(file => !file.is_kept));
    if (!items.length) return;
    const total = formatSize(items.reduce((sum, file) => sum + (file.size_gb || 0), 0));
    const groups = Object.keys(filteredDuplicates).length;
    const message = dryRun
      ? `Simulare lo spostamento nel cestino di tutte le ${items.length} copie extra (${total}, ${groups} gruppi)?\nNessun file viene spostato.`
      : `Spostare DAVVERO nel cestino tutte le ${items.length} copie extra (${total}, ${groups} gruppi)?\nIn ogni gruppo la copia scelta da conservare resta al suo posto. Prima di ogni spostamento si verifica che un'altra copia identica esista davvero.${syncNoteAll(items.map(file => file.real_path))}`;
    if (!window.confirm(message)) return;
    if (!dryRun && !window.confirm(`Ultima conferma: spostare nel cestino ${items.length} copie (${total})?`)) return;
    duplicateActionInFlight.current = true;
    invalidateDuplicates();
    let result;
    try {
      result = await runBulk(dryRun ? 'Simulo' : 'Sposto nel cestino', items, file => {
        setDeletingDupId(file.id);
        return fetch(`${API}/duplicates/delete/${file.id}?dry_run=${dryRun}`, { method: 'POST' });
      });
    } finally { setDeletingDupId(null); setBulk(null); duplicateActionInFlight.current = false; }
    reportBulk(dryRun ? 'Simulazioni registrate' : 'Copie spostate nel cestino', result);
    await fetchDuplicates();
    await fetchData();
  };

  const handleTriggerScan = async () => {
    if (scanRunning || scanCooldown) return;
    setScanCooldown(true);
    try {
      const res  = await fetch(`${API}/scan/trigger`, { method: 'POST' });
      if (!res.ok) throw new Error(await extractError(res));
      const data = await res.json();
      if (data.status === 'already_running') {
        addToast('Uno scan è già in corso.', 'info');
      } else {
        setScanRunning(true);
        addToast('Scansione avviata. I risultati saranno disponibili a breve.');
        await fetchData();
      }
    } catch (err) {
      addToast(err.message, 'error');
    } finally {
      // Cooldown 5s per evitare spam
      setTimeout(() => setScanCooldown(false), 5000);
    }
  };


  // Dati derivati
  const filteredNotifications = useMemo(() => filterRows(notifications, { ...initialFilters, sort: proposalSort, type: proposalType }, 'notification'), [notifications, proposalSort, proposalType]);
  // Gruppi con piu spazio recuperabile in cima.
  const filteredDuplicates = useMemo(() => filterDuplicateGroups(duplicates, initialFilters), [duplicates]);

  const filteredExceptions = exceptions.filter(ex =>
    ex.name.toLowerCase().includes(searchTerm.toLowerCase())
  );

  const duplicateCount = Object.keys(duplicates).length;

  const tabs = [
    { id: 'notifications', label: 'Proposte', icon: Clock,      count: notifications.length },
    { id: 'duplicates',    label: 'Duplicati', icon: Copy,        count: duplicateCount },
    { id: 'audit',         label: 'Cronologia', icon: History },
    { id: 'exceptions',    label: 'Eccezioni', icon: ShieldCheck },
    { id: 'statistics', label: 'Statistiche', icon: BarChart3 },
    { id: 'space', label: 'Spazio', icon: Database },
  ];


  // Render

  return (
    <div className="min-h-screen bg-canvas py-6 text-slate-800 font-sans">
      <Toast toasts={toasts} />
      {showScanFolders && <ScanFoldersDialog onClose={() => setShowScanFolders(false)}
        onSaved={minimum => { setScanMinSizeMb(minimum); addToast('Impostazioni scansione salvate.'); }} />}
      {showBackups && <BackupSettings onClose={() => setShowBackups(false)} />}

      <div className="max-w-5xl mx-auto bg-panel rounded-lg border border-line shadow-sm overflow-hidden">

        {/* HEADER */}
        <div className="px-6 py-5 border-b border-line flex flex-col gap-4 sm:flex-row sm:justify-between sm:items-center bg-panel">
          <div className="flex min-w-0 items-center gap-3">
            <img src="/storage-optimizer.svg" width="40" height="40" alt="" className="shrink-0" />
            <div className="min-w-0">
              <h1 className="text-xl sm:text-2xl font-bold text-ink">Storage Optimizer</h1>
              <p className="text-muted text-sm">Gestione dei file sul disco</p>
            </div>
          </div>

          <div className="flex min-w-0 flex-wrap items-center gap-3 sm:justify-end">
            <div role="group" aria-label="Impostazioni" className="flex shrink-0 items-center gap-1">
            <button onClick={() => setShowScanFolders(true)} disabled={scanRunning}
              aria-label="Cartelle da analizzare" title="Cartelle da analizzare"
              className="shrink-0 p-2 border border-line rounded-lg text-slate-700 hover:bg-slate-200 disabled:opacity-40">
              <FolderOpen size={18} />
            </button>
            <button onClick={() => setShowBackups(true)} aria-label="Backup del database" title="Backup del database"
              className="p-2 border border-line rounded-lg text-slate-700 hover:bg-slate-200"><Database size={18} /></button>
            </div>
            <label className="flex items-center gap-2 text-xs text-muted cursor-pointer" title="Cambia modalita di esecuzione">
              <input type="checkbox" role="switch" aria-label="Modalita reale" checked={!dryRun}
                disabled={connectionError || modeBusy || scanRunning || !modeLoaded || deletingDupId !== null || actioningNotifId !== null || applyingAuditId !== null || restoringAuditId !== null || choosingDupId !== null || bulk !== null}
                onChange={handleModeChange} className="mode-switch" />
              <span className="w-20">{modeBusy ? 'Salvataggio...' : dryRun ? 'Simulazione' : 'Reale'}</span>
            </label>
            <button
              onClick={handleTriggerScan}
              disabled={connectionError || !modeLoaded || scanRunning || scanCooldown}
              title="Avvia una scansione immediata"
              className={`flex items-center gap-2 px-4 py-2 rounded-lg border text-xs font-black uppercase transition-all
                ${scanRunning
                  ? 'bg-blue-500/10 border-blue-500/30 text-blue-700 cursor-not-allowed'
                  : scanCooldown
                  ? 'bg-slate-100 border-line text-muted cursor-not-allowed'
                  : 'bg-blue-600 border-blue-600 text-white hover:bg-blue-700 hover:border-blue-700'
                }`}
            >
              <RefreshCw size={14} className={scanRunning ? 'animate-spin' : ''} />
              {scanRunning ? 'Scansione…' : 'Scansiona ora'}
            </button>

            {scanRunning && <button onClick={handleCancelScan} disabled={scanProgress?.phase === 'cancelling'}
              aria-label="Interrompi scansione" title="Interrompi scansione"
              className="p-2 border border-line rounded-lg text-red-700 disabled:opacity-40"><Square size={16} /></button>}

            {duplicateCount > 0 && (
              <div className="bg-orange-500/10 border border-orange-500/20 px-4 py-2 rounded-lg">
                <span className="text-orange-700 font-bold">{duplicateCount}</span>
                <span className="text-muted text-xs tracking-normal ml-1">DUPLICATI</span>
              </div>
            )}
            {keptCount > 0 && (
              <div
                className="bg-emerald-500/10 border border-emerald-500/20 px-4 py-2 rounded-lg"
                title="Elementi che hai scelto di mantenere — aggiunti automaticamente alla whitelist"
              >
                <span className="text-emerald-700 font-bold">{keptCount}</span>
                <span className="text-muted text-xs tracking-normal ml-1">MANTENUTI</span>
              </div>
            )}
            <div title="Totale storico degli spostamenti reali, non spazio libero attuale" className="bg-blue-500/10 border border-blue-500/20 px-4 py-2 rounded-lg">
              <span className="text-blue-700 font-bold">{totalSaved}</span>
              <span className="text-muted text-xs tracking-normal ml-1">GB SPOSTATI</span>
            </div>
            {status?.trash?.bytes > 0 && (
              <div title="Spazio occupato dal cestino di sistema, anche da file di altri programmi. Si libera solo svuotando il cestino."
                className="bg-amber-500/10 border border-amber-500/20 px-4 py-2 rounded-lg">
                <span className="text-amber-800 font-bold">{formatSize(status.trash.bytes / 1024 ** 3)}</span>
                <span className="text-muted text-xs tracking-normal ml-1">NEL CESTINO</span>
              </div>
            )}
          </div>
        </div>

        {/* Barra avanzamento scan */}
        {scanRunning && (
          <div className="h-0.5 bg-slate-100 overflow-hidden">
            <div className="h-full bg-gradient-to-r from-blue-600 via-blue-400 to-blue-600 animate-scan-bar" />
          </div>
        )}
        {(scanRunning || scanProgress?.phase === 'completed' || scanProgress?.phase === 'cancelled' || scanProgress?.error) && (
          <p role="status" className="px-8 pt-3 text-xs text-muted break-words">
            {scanProgress?.error
              ? `Scansione interrotta: ${scanProgress.error}`
              : `${scanProgress?.phase === 'space' ? 'Misurazione spazio' : scanProgress?.phase === 'duplicates' ? 'Ricerca duplicati' : scanProgress?.phase === 'cancelling' ? 'Interruzione in corso' : scanRunning ? 'Scansione' : scanProgress?.phase === 'cancelled' ? 'Scansione interrotta' : 'Scansione completata'}: ${scanProgress?.phase === 'space' ? scanProgress?.indexed ?? 0 : scanProgress?.scanned ?? 0} elementi esaminati, ${scanProgress?.found ?? 0} nuovi candidati`}
            {scanRunning && scanProgress?.current_path && <span className="block mt-1">{scanProgress.current_path}</span>}
            {!scanRunning && scanProgress?.indexed > 0 && <span> · {scanProgress.indexed.toLocaleString('it-IT')} file misurati</span>}
          </p>
        )}

        <div className="px-6 pt-4 flex flex-wrap gap-x-6 gap-y-2 text-xs text-muted">
          <span>File inattivi da {status?.file_threshold_days ?? 120} giorni · {status?.auto_delete_expired ? 'Pulizia automatica attiva' : 'Cestino su conferma'}</span>
          <span title={status?.schedule?.timezone}>Scansione automatica: ogni giorno alle 01:00 (ora italiana)</span>
        </div>
        {connectionError && <p role="alert" className="px-6 pt-3 text-sm text-red-700">Alcuni dati non sono aggiornati. Riprovo automaticamente.</p>}
        {!!Object.keys(status?.folder_warnings ?? {}).length && <div role="status" className="px-6 pt-3 text-xs text-amber-800 break-all">
          {Object.entries(status.folder_warnings).map(([path, reason]) => <p key={path}>{path}: {reason} I dati precedenti vengono conservati.</p>)}
        </div>}
        {!!Object.keys(status?.sync?.folders ?? {}).length && <div role="status" className="px-6 pt-3 text-xs text-amber-800 break-all">
          {Object.entries(status.sync.folders).map(([path, info]) => <p key={path}>{path}: {info.inside ? `cartella sincronizzata con ${info.provider}` : `contiene una cartella sincronizzata con ${info.provider}`}. In modalita reale, spostare un file nel cestino lo elimina anche online e dagli altri dispositivi collegati.</p>)}
        </div>}

        {/* NAVIGATION */}
        <div role="tablist" aria-label="Sezioni" className="grid grid-cols-3 sm:grid-cols-6 p-2 bg-panel gap-1.5 mx-4 sm:mx-6 my-6 border-y border-line">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              id={`tab-${tab.id}`}
              role="tab"
              aria-selected={activeTab === tab.id}
              aria-controls={`panel-${tab.id}`}
              tabIndex={activeTab === tab.id ? 0 : -1}
              aria-label={tab.label}
              title={tab.label}
              onClick={() => setActiveTab(tab.id)}
              onKeyDown={event => {
                const index = tabs.findIndex(value => value.id === tab.id);
                const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
                  : event.key === 'ArrowRight' ? (index + 1) % tabs.length
                  : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length : null;
                if (next === null) return;
                event.preventDefault();
                setActiveTab(tabs[next].id);
                document.getElementById(`tab-${tabs[next].id}`)?.focus();
              }}
              className={`min-w-0 h-16 sm:h-12 flex flex-wrap items-center justify-center gap-1.5 px-1 rounded font-bold text-xs transition
                ${activeTab === tab.id
                  ? 'bg-blue-50 text-blue-700'
                  : 'text-muted hover:text-slate-700'
                }
                ${tab.id === 'duplicates' && duplicateCount > 0 && activeTab !== 'duplicates'
                  ? 'text-orange-700 hover:text-orange-700'
                  : ''
                }`}
            >
              <tab.icon size={16} className="shrink-0" />
              <span>{tab.label}</span>
              {tab.count !== undefined && (
                <span className={`text-[10px] px-1.5 py-0.5 rounded font-black
                  ${tab.id === 'duplicates' && tab.count > 0
                    ? 'bg-orange-500/20 text-orange-700'
                    : 'bg-slate-200 text-muted'
                  }`}>
                  {tab.count}
                </span>
              )}
            </button>
          ))}
        </div>

        {/* CONTENT */}
        <div role="tabpanel" id={`panel-${activeTab}`} aria-labelledby={`tab-${activeTab}`} className="p-4 sm:p-6 min-h-[300px]">
          {activeTab === 'statistics' && <StatisticsTab revision={revision} />}
          {activeTab === 'space' && <SpaceTab revision={revision} dryRun={dryRun} scanRunning={scanRunning} syncNote={syncNote}
            onChanged={() => { fetchData(); fetchDuplicates(); }} onError={message => addToast(message, 'error')} />}

          {/* TAB: NOTIFICHE */}
          {activeTab === 'notifications' && (
            <div className="space-y-4">
              {notifications.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-line">
                  <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
                    <span><span className="font-black text-ink">{filteredNotifications.length}</span> proposte · {formatSize(filteredNotifications.reduce((sum, row) => sum + (row.size_gb || 0), 0))}</span>
                    <label className="flex items-center gap-2">Ordina
                      <select value={proposalSort} onChange={event => setProposalSort(event.target.value)}
                        className="border border-line bg-field rounded px-2 py-1 text-xs text-slate-700">
                        <option value="size_desc">Piu pesanti prima</option>
                        <option value="date_asc">Non usati da piu tempo prima</option>
                      </select>
                    </label>
                    <label className="flex items-center gap-2">Tipo
                      <select value={proposalType} onChange={event => setProposalType(event.target.value)}
                        className="border border-line bg-field rounded px-2 py-1 text-xs text-slate-700">
                        <option value="all">Tutti</option>
                        <option value="videos">Video</option>
                        <option value="archives">Archivi e immagini disco</option>
                        <option value="images">Immagini</option>
                        <option value="documents">Documenti</option>
                        <option value="other">Altro</option>
                      </select>
                    </label>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {bulk && <span role="status" className="text-xs text-muted">{bulk.label} {bulk.current}/{bulk.total}…</span>}
                    <button onClick={() => handleBulkProposals('keep')} disabled={bulk !== null || actioningNotifId !== null || scanRunning}
                      className="px-3 py-1.5 rounded-lg border border-line text-xs font-bold text-slate-700 hover:bg-slate-200 disabled:opacity-40">
                      Mantieni tutti
                    </button>
                    <button onClick={() => handleBulkProposals('delete')} disabled={bulk !== null || actioningNotifId !== null || scanRunning}
                      className="px-3 py-1.5 rounded-lg border border-line text-xs font-bold text-slate-700 hover:bg-red-600 hover:text-white disabled:opacity-40">
                      {dryRun ? 'Simula cestino su tutti' : 'Sposta tutti nel cestino'}
                    </button>
                  </div>
                </div>
              )}
              {filteredNotifications.length === 0 ? (
                <div className="text-center py-20 text-muted italic font-medium">
                  {notifications.length ? 'Nessuna proposta di questo tipo.' : `Nessun elemento da proporre: almeno ${scanMinSizeMb.toLocaleString('it-IT', { maximumFractionDigits: 2 })} MB e ${status?.file_threshold_days ?? 120} giorni di inattivita.`}
                </div>
              ) : (
                filteredNotifications.map(n => (
                  <div
                    key={n.id}
                    className="p-5 bg-panel border border-line rounded-lg flex flex-col gap-4 lg:flex-row lg:justify-between lg:items-center hover:border-blue-500/50 transition group"
                  >
                    <div className="flex items-center gap-4 min-w-0">
                      <div className="p-3 bg-blue-500/10 text-blue-600 rounded-lg group-hover:bg-blue-500 group-hover:text-white transition">
                        <Database size={24} />
                      </div>
                      <div className="min-w-0">
                        <h3 className="font-bold text-lg text-ink break-all">{n.name}</h3>
                        <p className="text-xs text-muted uppercase font-semibold">{n.type} · {formatSize(n.size_gb)}</p>
                        <p className="text-xs text-muted break-all mt-1">{n.real_path}</p>
                        <p className="text-xs text-muted mt-1">Ultimo utilizzo rilevato: {n.last_used ? new Date(n.last_used.replace(' ', 'T')).toLocaleDateString('it-IT') : 'Non disponibile'}</p>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-3">
                      <RevealButton kind="notification" id={n.id} onError={message => addToast(message, 'error')} />
                      {status?.auto_delete_expired && <span className="text-amber-700 font-mono text-sm bg-amber-400/5 px-3 py-1 rounded-lg border border-amber-400/10">
                        SCADE IN: {formatRemainingTime(n.remaining_time)}
                      </span>}
                      <button
                        onClick={() => handleDelete(n.id)}
                        disabled={actioningNotifId === n.id}
                        className={`px-4 py-2 rounded-lg font-black text-xs uppercase transition-all
                          ${actioningNotifId === n.id
                            ? 'bg-slate-200 text-muted cursor-not-allowed'
                            : 'bg-slate-100 text-slate-700 hover:bg-red-600 hover:text-white'
                          }`}
                      >
                        {actioningNotifId === n.id ? '…' : dryRun ? 'Simula cestino' : 'Sposta nel cestino'}
                      </button>
                      <button
                        onClick={() => handleKeep(n.id)}
                        disabled={actioningNotifId === n.id}
                        className={`px-6 py-2 rounded-lg font-black text-xs uppercase shadow-xl transition-all
                          ${actioningNotifId === n.id
                            ? 'bg-slate-200 text-muted cursor-not-allowed'
                            : 'bg-blue-600 text-white hover:bg-blue-600 hover:text-white'
                          }`}
                      >
                        {actioningNotifId === n.id ? '…' : 'Mantieni'}
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {/* TAB: DUPLICATI */}
          {activeTab === 'duplicates' && (
            <DuplicatesTab
              duplicates={filteredDuplicates}
              onError={message => addToast(message, 'error')}
              loading={loadingDuplicates}
              onDelete={handleDeleteDuplicate}
              onChoose={handleChooseDuplicate}
              onDeleteAll={handleBulkDuplicates}
              bulk={bulk}
              scanRunning={scanRunning}
              choosingId={choosingDupId}
              dryRun={dryRun}
              deletingId={deletingDupId}
            />
          )}

          {activeTab === 'audit' && <AuditTab filters={auditFilters} onFiltersChange={setAuditFilters}
            search={auditSearch} onSearchChange={setAuditSearch} revision={revision}
            dryRun={dryRun} scanRunning={scanRunning} applyingId={applyingAuditId} restoringId={restoringAuditId}
            onApply={handleApplySimulation} onRestore={handleReinstall} />}

          {/* TAB: ECCEZIONI */}
          {activeTab === 'exceptions' && (
            <div className="space-y-6">
              <div className="flex flex-col gap-3">

                {/* Filtro ricerca */}
                <div className="relative">
                  <Search className="absolute left-3 top-3 text-muted" size={18} />
                  <input
                    type="text"
                    placeholder="Filtra eccezioni attive..."
                    className="w-full bg-field border border-line rounded-lg py-2.5 pl-10 pr-4 focus:outline-none focus:border-blue-500 transition"
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                  />
                </div>

                <ExceptionForm onSaved={() => { addToast('Eccezione salvata.'); fetchData(); fetchDuplicates(); }}
                  onError={message => addToast(message, 'error')} />
              </div>

              <div className="bg-field rounded-lg border border-line overflow-x-auto">
                <table className="w-full min-w-[560px] text-left text-sm">
                  <thead className="bg-panel text-muted uppercase text-[10px] tracking-normal">
                    <tr>
                      <th className="p-4">Risorsa Protetta</th>
                      <th className="p-4">Tipologia</th>
                      <th className="p-4">Data Protezione</th>
                      <th className="p-4 text-right">Azione</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredExceptions.length === 0 ? (
                      <tr>
                        <td colSpan="4" className="p-10 text-center text-muted italic font-medium">
                          Nessuna eccezione configurata.
                        </td>
                      </tr>
                    ) : (
                      filteredExceptions.map(ex => (
                        <tr key={ex.id} className="hover:bg-panel transition">
                          <td className="p-4 font-bold text-ink">
                            <div className="flex items-center gap-2">
                              <ShieldCheck size={14} className="text-emerald-600" />
                              <div>
                                <div>{ex.name}</div>
                                {ex.real_path && (
                                  <div className="text-[10px] text-muted font-mono font-normal mt-0.5" title={ex.real_path}>
                                    {formatPath(ex.real_path)}
                                  </div>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="p-4 text-muted text-[10px] font-bold uppercase tracking-tighter">{ex.type}</td>
                          <td className="p-4 text-muted text-xs">{formatDate(ex.added_at)}</td>
                          <td className="p-4 text-right">
                            <button
                              onClick={() => handleRemoveException(ex.id)}
                              className="p-2 text-muted hover:text-red-600 transition-all"
                              aria-label={`Rimuovi eccezione ${ex.name}`}
                            >
                              <Trash2 size={16} />
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

        </div>
      </div>

      {/* Animazioni CSS */}
      <style>{`
        @keyframes slide-in {
          from { opacity: 0; transform: translateY(8px); }
          to   { opacity: 1; transform: translateY(0); }
        }
        .animate-slide-in { animation: slide-in 0.2s ease-out; }

        @keyframes scan-bar {
          0%   { transform: translateX(-100%); }
          100% { transform: translateX(200%); }
        }
        .animate-scan-bar {
          width: 50%;
          animation: scan-bar 1.4s ease-in-out infinite;
        }
      `}</style>
    </div>
  );
};

export default App;
