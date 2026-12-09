import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import {
  ShieldCheck, Clock, Database, History,
  Search, Plus, Trash2, Copy,
  RefreshCw, X, FolderOpen, BarChart3, Square, FolderX, HardDrive, FileText
} from 'lucide-react';
import AuditTab from './AuditTab';
import DuplicatesTab from './DuplicatesTab';
import ScanFoldersDialog from './ScanFoldersDialog';
import BackupSettings from './BackupSettings';
import useStorageData from './useStorageData';
import RevealButton from './RevealButton';
import SpaceTab from './SpaceTab';
import EmptyTab from './EmptyTab';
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

  const emptyCount = status?.empty_count ?? 0;

  // Sezioni raggruppate per cosa serve all'utente: decidere, capire il disco, controllare.
  const navGroups = [
    { label: 'Da decidere', items: [
      { id: 'notifications', label: 'Proposte', icon: Clock, count: notifications.length,
        description: 'File non usati da molto tempo. Decidi tu se tenerli o spostarli nel cestino.' },
      { id: 'duplicates', label: 'Duplicati', icon: Copy, count: duplicateCount,
        description: 'Copie identiche dello stesso file. Ne tieni una, le altre possono andare nel cestino.' },
      { id: 'empty', label: 'Vuoti', icon: FolderX, count: emptyCount,
        description: 'File da 0 byte e cartelle senza nulla dentro. Non liberano spazio, ma fanno ordine.' },
    ] },
    { label: 'Il tuo disco', items: [
      { id: 'space', label: 'Spazio', icon: HardDrive,
        description: 'Cosa occupa piu spazio nelle cartelle analizzate e cosa e cambiato dall\'ultima volta.' },
      { id: 'statistics', label: 'Statistiche', icon: BarChart3,
        description: 'Quanto spazio e stato liberato nel tempo.' },
    ] },
    { label: 'Registro', items: [
      { id: 'audit', label: 'Cronologia', icon: History,
        description: 'Tutte le operazioni, simulate e reali. Da qui puoi anche ripristinare dal cestino.' },
      { id: 'exceptions', label: 'Eccezioni', icon: ShieldCheck, count: exceptions.length,
        description: 'File e cartelle che il programma non proporra mai.' },
    ] },
  ];
  const tabs = navGroups.flatMap(group => group.items);
  const currentTab = tabs.find(tab => tab.id === activeTab) ?? tabs[0];
  const toDecide = notifications.length + duplicateCount + emptyCount;

  const modeLocked = connectionError || modeBusy || scanRunning || !modeLoaded || deletingDupId !== null || actioningNotifId !== null
    || applyingAuditId !== null || restoringAuditId !== null || choosingDupId !== null || bulk !== null;
  const modeSwitch = (
    <label className="flex items-center gap-2 cursor-pointer" title="Cambia modalita di esecuzione">
      <input type="checkbox" role="switch" aria-label="Modalita reale" checked={!dryRun} disabled={modeLocked}
        onChange={handleModeChange} className="mode-switch" />
      <span className={`text-sm font-semibold ${dryRun ? 'text-ink' : 'text-red-700'}`}>{modeBusy ? 'Salvataggio...' : dryRun ? 'Simulazione' : 'Reale'}</span>
    </label>
  );
  const settingsButtons = (
    <>
      <button onClick={() => setShowScanFolders(true)} disabled={scanRunning} title="Cartelle da analizzare"
        className="w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100 disabled:opacity-40">
        <FolderOpen size={17} className="shrink-0" /><span>Cartelle da analizzare</span>
      </button>
      <button onClick={() => setShowBackups(true)} title="Backup del database"
        className="w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100">
        <Database size={17} className="shrink-0" /><span>Backup</span>
      </button>
    </>
  );
  const scanLabel = scanProgress?.phase === 'space' ? 'Misurazione spazio' : scanProgress?.phase === 'empty' ? 'Ricerca file e cartelle vuoti'
    : scanProgress?.phase === 'duplicates' ? 'Ricerca duplicati' : scanProgress?.phase === 'cancelling' ? 'Interruzione in corso'
    : scanRunning ? 'Scansione' : scanProgress?.phase === 'cancelled' ? 'Scansione interrotta' : 'Scansione completata';
  const showScanStatus = scanRunning || scanProgress?.phase === 'completed' || scanProgress?.phase === 'cancelled' || scanProgress?.error;
  const stats = [
    { label: 'Da decidere', target: [['notifications', notifications.length], ['duplicates', duplicateCount], ['empty', emptyCount]].find(([, count]) => count > 0)?.[0] ?? 'notifications',
      value: toDecide.toLocaleString('it-IT'), hint: 'Proposte, gruppi di duplicati ed elementi vuoti in attesa di una scelta' },
    { label: 'Spostati nel cestino', target: 'audit', value: `${totalSaved} GB`, hint: 'Totale storico degli spostamenti reali, non spazio libero attuale' },
    { label: 'Ora nel cestino', target: 'audit', value: status?.trash ? formatSize((status.trash.bytes || 0) / 1024 ** 3) : '—',
      hint: 'Spazio occupato dal cestino di sistema, anche da file di altri programmi. Si libera solo svuotando il cestino.', warn: status?.trash?.bytes > 0 },
    { label: 'Mantenuti', target: 'exceptions', value: keptCount.toLocaleString('it-IT'), hint: 'Elementi che hai scelto di tenere: sono tra le Eccezioni' },
  ];


  // Render

  return (
    <div className="min-h-screen bg-canvas text-ink font-sans md:flex">
      <Toast toasts={toasts} />
      {showScanFolders && <ScanFoldersDialog onClose={() => setShowScanFolders(false)}
        onSaved={minimum => { setScanMinSizeMb(minimum); addToast('Impostazioni scansione salvate.'); }} />}
      {showBackups && <BackupSettings onClose={() => setShowBackups(false)} />}

      {/* BARRA LATERALE */}
      <aside className="bg-panel border-b md:border-b-0 md:border-r border-line md:w-60 md:shrink-0 md:h-screen md:sticky md:top-0 flex flex-col">
        <div className="flex items-center gap-3 px-5 h-16 shrink-0">
          <img src="/storage-optimizer.svg" width="32" height="32" alt="" className="shrink-0" />
          <div className="min-w-0">
            <p className="font-bold text-ink leading-tight">Storage Optimizer</p>
            <p className="text-[11px] text-muted">Ordine sul disco, senza rischi</p>
          </div>
        </div>

        <nav role="tablist" aria-label="Sezioni" aria-orientation="vertical"
          className="flex md:flex-col gap-1 md:gap-0 px-3 pb-3 md:pb-2 overflow-x-auto md:overflow-y-auto md:flex-1">
          {navGroups.map(group => (
            <div key={group.label} className="flex md:flex-col gap-1 md:gap-0.5 md:mb-5">
              <p className="hidden md:block px-3 pb-1.5 text-[11px] font-semibold uppercase text-muted">{group.label}</p>
              {group.items.map(tab => {
                const active = activeTab === tab.id;
                return (
                  <button key={tab.id} id={`tab-${tab.id}`} role="tab" aria-selected={active} aria-controls={`panel-${tab.id}`}
                    tabIndex={active ? 0 : -1} onClick={() => setActiveTab(tab.id)}
                    onKeyDown={event => {
                      const index = tabs.findIndex(value => value.id === tab.id);
                      const forward = ['ArrowDown', 'ArrowRight'].includes(event.key), back = ['ArrowUp', 'ArrowLeft'].includes(event.key);
                      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
                        : forward ? (index + 1) % tabs.length : back ? (index + tabs.length - 1) % tabs.length : null;
                      if (next === null) return;
                      event.preventDefault();
                      setActiveTab(tabs[next].id);
                      document.getElementById(`tab-${tabs[next].id}`)?.focus();
                    }}
                    className={`shrink-0 md:w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition
                      ${active ? 'bg-blue-50 text-blue-700 font-semibold' : 'text-slate-600 hover:bg-slate-100 hover:text-ink'}`}>
                    <tab.icon size={17} className="shrink-0" />
                    <span className="whitespace-nowrap">{tab.label}</span>
                    {tab.count > 0 && (
                      <span className={`ml-auto min-w-6 text-center text-[11px] px-1.5 py-0.5 rounded-full font-semibold
                        ${active ? 'bg-blue-100 text-blue-700' : 'bg-slate-100 text-muted'}`}>{tab.count.toLocaleString('it-IT')}</span>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="hidden md:block border-t border-line p-3 space-y-0.5 shrink-0">
          {settingsButtons}
          <div className={`mt-2 rounded-lg border px-3 py-2.5 ${dryRun ? 'bg-field border-line' : 'bg-red-50 border-red-200'}`}>
            {modeSwitch}
            <p className="text-[11px] text-muted mt-1.5 leading-snug">
              {dryRun ? 'Nessun file viene spostato: le operazioni sono solo provate.' : 'Le operazioni spostano davvero i file nel cestino.'}
            </p>
          </div>
        </div>
      </aside>

      {/* CONTENUTO */}
      <main className="flex-1 min-w-0">
        <header className="sticky top-0 z-20 bg-canvas/90 backdrop-blur border-b border-line">
          <div className="max-w-5xl mx-auto px-5 sm:px-8 py-3 min-h-16 flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <h1 className="text-lg font-bold text-ink">{currentTab.label}</h1>
              <p className="text-xs text-muted">{currentTab.description}</p>
            </div>
            <div className="flex items-center gap-2">
              <div className="md:hidden flex items-center gap-1 mr-1">
                <button onClick={() => setShowScanFolders(true)} disabled={scanRunning} aria-label="Cartelle da analizzare" title="Cartelle da analizzare"
                  className="p-2 rounded-lg text-slate-600 hover:bg-slate-200 disabled:opacity-40"><FolderOpen size={18} /></button>
                <button onClick={() => setShowBackups(true)} aria-label="Backup del database" title="Backup del database"
                  className="p-2 rounded-lg text-slate-600 hover:bg-slate-200"><Database size={18} /></button>
                <div className="ml-1">{modeSwitch}</div>
              </div>
              {scanRunning && <button onClick={handleCancelScan} disabled={scanProgress?.phase === 'cancelling'}
                aria-label="Interrompi scansione" title="Interrompi scansione"
                className="p-2 rounded-lg border border-line bg-panel text-red-700 hover:bg-red-50 disabled:opacity-40"><Square size={16} /></button>}
              <button onClick={handleTriggerScan} disabled={connectionError || !modeLoaded || scanRunning || scanCooldown}
                title="Avvia una scansione immediata"
                className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-semibold transition
                  ${scanRunning ? 'bg-blue-50 text-blue-700 cursor-not-allowed'
                    : scanCooldown ? 'bg-slate-200 text-muted cursor-not-allowed'
                    : 'bg-blue-600 text-white hover:bg-blue-700 shadow-sm'}`}>
                <RefreshCw size={15} className={scanRunning ? 'animate-spin' : ''} />
                {scanRunning ? 'Scansione…' : 'Scansiona ora'}
              </button>
            </div>
          </div>
          {scanRunning && (
            <div className="h-0.5 bg-slate-200 overflow-hidden">
              <div className="h-full bg-gradient-to-r from-blue-600 via-blue-400 to-blue-600 animate-scan-bar" />
            </div>
          )}
        </header>

        <div className="max-w-5xl mx-auto px-5 sm:px-8 py-6 space-y-5">
          {/* Numeri principali */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            {stats.map(stat => (
              <button key={stat.label} type="button" title={`${stat.hint}. Clic per aprire ${tabs.find(tab => tab.id === stat.target)?.label}.`}
                onClick={() => setActiveTab(stat.target)}
                className="text-left bg-panel border border-line rounded-xl px-4 py-3 hover:border-blue-300 hover:shadow-sm transition">
                <p className="text-xs text-muted">{stat.label}</p>
                <p className={`text-xl font-bold mt-0.5 ${stat.warn ? 'text-amber-700' : 'text-ink'}`}>{stat.value}</p>
              </button>
            ))}
          </div>

          {/* Avvisi */}
          {showScanStatus && (
            <div role="status" className={`rounded-xl border px-4 py-3 text-sm break-words
              ${scanProgress?.error ? 'bg-red-50 border-red-200 text-red-800' : 'bg-panel border-line text-slate-700'}`}>
              {scanProgress?.error
                ? `Scansione interrotta: ${scanProgress.error}`
                : <><span className="font-semibold">{scanLabel}</span>: {(scanProgress?.phase === 'space' ? scanProgress?.indexed ?? 0 : scanProgress?.scanned ?? 0).toLocaleString('it-IT')} elementi esaminati, {(scanProgress?.found ?? 0).toLocaleString('it-IT')} nuovi candidati
                  {!scanRunning && scanProgress?.indexed > 0 && <> · {scanProgress.indexed.toLocaleString('it-IT')} file misurati</>}</>}
              {scanRunning && scanProgress?.current_path && <span className="block mt-1 text-xs text-muted truncate">{scanProgress.current_path}</span>}
            </div>
          )}
          {connectionError && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">Alcuni dati non sono aggiornati. Riprovo automaticamente.</p>}
          {(!!Object.keys(status?.folder_warnings ?? {}).length || !!Object.keys(status?.sync?.folders ?? {}).length) && (
            <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900 space-y-1 break-all">
              {Object.entries(status?.folder_warnings ?? {}).map(([path, reason]) => <p key={`w-${path}`}><span className="font-semibold">{path}</span>: {reason} I dati precedenti vengono conservati.</p>)}
              {Object.entries(status?.sync?.folders ?? {}).map(([path, info]) => <p key={`s-${path}`}><span className="font-semibold">{path}</span>: {info.inside ? `cartella sincronizzata con ${info.provider}` : `contiene una cartella sincronizzata con ${info.provider}`}. In modalita reale, spostare un file nel cestino lo elimina anche online e dagli altri dispositivi collegati.</p>)}
            </div>
          )}

        <div role="tabpanel" id={`panel-${activeTab}`} aria-labelledby={`tab-${activeTab}`} className="min-h-[300px]">
          {activeTab === 'statistics' && <StatisticsTab revision={revision} />}
          {activeTab === 'empty' && <EmptyTab revision={revision} dryRun={dryRun} scanRunning={scanRunning} syncNote={syncNote} syncNoteAll={syncNoteAll}
            onChanged={fetchData} onError={message => addToast(message, 'error')} onDone={(message, failed) => addToast(message, failed ? 'error' : 'success', failed ? 8000 : 4000)} />}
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
                    className="p-4 bg-panel border border-line rounded-xl flex flex-col gap-4 lg:flex-row lg:justify-between lg:items-center hover:border-blue-300 transition"
                  >
                    <div className="flex items-center gap-4 min-w-0">
                      <div className="p-2.5 bg-blue-50 text-blue-600 rounded-lg">
                        <FileText size={20} />
                      </div>
                      <div className="min-w-0">
                        <h3 className="font-semibold text-ink break-all">{n.name}</h3>
                        <p className="text-xs text-muted">{formatSize(n.size_gb)}</p>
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
                        className={`px-4 py-2 rounded-lg font-semibold text-sm transition
                          ${actioningNotifId === n.id
                            ? 'bg-slate-100 text-muted cursor-not-allowed'
                            : 'border border-line text-slate-700 hover:bg-red-50 hover:border-red-200 hover:text-red-700'
                          }`}
                      >
                        {actioningNotifId === n.id ? '…' : dryRun ? 'Simula cestino' : 'Sposta nel cestino'}
                      </button>
                      <button
                        onClick={() => handleKeep(n.id)}
                        disabled={actioningNotifId === n.id}
                        className={`px-5 py-2 rounded-lg font-semibold text-sm transition
                          ${actioningNotifId === n.id
                            ? 'bg-slate-100 text-muted cursor-not-allowed'
                            : 'bg-blue-600 text-white hover:bg-blue-700'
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

          <p className="pt-4 border-t border-line text-xs text-muted">
            Proposte per i file non usati da {status?.file_threshold_days ?? 120} giorni · {status?.auto_delete_expired ? 'Pulizia automatica attiva' : 'Cestino solo su conferma'} · <span title={status?.schedule?.timezone}>Scansione automatica ogni giorno alle 01:00 (ora italiana)</span>
          </p>
        </div>
      </main>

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
