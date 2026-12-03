import React, { useEffect, useRef, useState } from 'react';
import { X, FolderOpen, Trash2, Plus, ArrowUp, Check } from 'lucide-react';
import { API, extractError } from './api';
import useDialogDismiss from './useDialogDismiss';
const ScanFoldersDialog = ({ onClose, onSaved }) => {
  const dialogRef = useRef(null);
  const [folders, setFolders] = useState([]);
  const [folderProblems, setFolderProblems] = useState({});
  const [minSizeMb, setMinSizeMb] = useState('10.24');
  const [recursive, setRecursive] = useState(false);
  const [path, setPath] = useState('');
  const [browser, setBrowser] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [initialSettings, setInitialSettings] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    dialogRef.current.showModal();
    const controller = new AbortController();
    fetch(`${API}/scan/folders`, { signal: controller.signal })
      .then(async res => {
        if (!res.ok) throw new Error(await extractError(res));
        const data = await res.json();
        setFolders(data.folders);
        setFolderProblems(data.folder_problems ?? {});
        setMinSizeMb(String(data.min_size_mb));
        setRecursive(data.recursive === true);
        setInitialSettings({ folders: data.folders, minimum: data.min_size_mb, recursive: data.recursive === true });
        setError('');
      })
      .catch(err => { if (err.name !== 'AbortError') setError(err.message); })
      .finally(() => setBusy(false));
    return () => controller.abort();
  }, []);

  const browse = async (value = '') => {
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/scan/folders/browse?path=${encodeURIComponent(value)}`);
      if (!res.ok) throw new Error(await extractError(res));
      const data = await res.json();
      setBrowser(data);
      setPath(data.path);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  };

  const addFolder = async () => {
    const value = path.trim();
    if (!value) return;
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/scan/folders/browse?path=${encodeURIComponent(value)}`);
      if (!res.ok) throw new Error(await extractError(res));
      const data = await res.json();
      setFolders(previous => previous.some(folder => folder.toLowerCase() === data.path.toLowerCase()) ? previous : [...previous, data.path]);
      setPath('');
      setBrowser(null);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  };

  const save = async () => {
    setSaving(true);
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`${API}/scan/folders`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ folders, min_size_mb: Number(minSizeMb), recursive }),
      });
      if (!res.ok) throw new Error(await extractError(res));
      onSaved(Number(minSizeMb));
      onClose();
    } catch (err) { setError(err.message); }
    finally { setBusy(false); setSaving(false); }
  };

  const close = () => {
    if (saving) return;
    const dirty = initialSettings && (JSON.stringify(folders) !== JSON.stringify(initialSettings.folders)
      || minSizeMb.trim() === '' || Number(minSizeMb) !== initialSettings.minimum || recursive !== initialSettings.recursive);
    if (dirty && !window.confirm('Scartare le impostazioni di scansione non salvate?')) return;
    onClose();
  };
  const dismiss = useDialogDismiss(close);

  return (
    <dialog ref={dialogRef} {...dismiss} aria-labelledby="scan-folders-title"
      className="m-auto w-[calc(100%-2rem)] max-w-xl max-h-[85vh] overflow-y-auto rounded-lg border border-line bg-panel text-slate-800 p-0 backdrop:bg-black/70">
      <div className="flex items-center justify-between gap-4 px-5 py-4 border-b border-line">
        <h2 id="scan-folders-title" className="text-lg font-bold">Cartelle da analizzare</h2>
        <button onClick={close} disabled={saving} aria-label="Chiudi" title="Chiudi" className="p-2 hover:text-ink disabled:opacity-40"><X size={18} /></button>
      </div>
      <div className="px-5 py-3">
        <div className="flex items-center justify-between gap-4 py-3 border-b border-line">
          <label htmlFor="scan-min-size" className="text-sm">Dimensione minima</label>
          <div className="flex items-center gap-2 shrink-0">
            <input id="scan-min-size" type="number" min="0" step="any" value={minSizeMb}
              disabled={busy} onChange={event => { setMinSizeMb(event.target.value); setError(''); }}
              className="w-28 border border-line bg-field rounded px-3 py-2 text-sm" />
            <span className="text-xs text-muted">MB</span>
          </div>
        </div>
        <label className="flex items-center gap-3 py-3 border-b border-line text-sm">
          <input type="checkbox" checked={recursive} disabled={busy}
            onChange={event => { setRecursive(event.target.checked); setError(''); }}
            className="h-4 w-4 shrink-0 accent-blue-600" />
          Includi sottocartelle nei duplicati e nei file inattivi
        </label>
        <ul className="divide-y divide-slate-200">
          {folders.map((folder, index) => (
            <li key={`${folder}-${index}`} className="flex items-center gap-3 py-3">
              <FolderOpen size={16} className="shrink-0 text-blue-700" />
              <span className="min-w-0 flex-1 break-all text-xs font-mono">
                {folder}
                {folderProblems[folder] && <span className="block mt-1 text-red-700 font-sans">{folderProblems[folder]}</span>}
              </span>
              <button disabled={busy} onClick={() => { setFolders(values => values.filter((_, i) => i !== index)); setError(''); }}
                aria-label={`Rimuovi ${folder}`} title="Rimuovi cartella" className="p-2 shrink-0 text-muted hover:text-red-700 disabled:opacity-40"><Trash2 size={16} /></button>
            </li>
          ))}
        </ul>
        {!folders.length && <p className="text-sm text-muted py-3">Nessuna cartella selezionata.</p>}
        <label htmlFor="scan-folder-path" className="block mt-4 mb-2 text-xs text-muted">Percorso cartella</label>
        <div className="flex gap-2">
          <input id="scan-folder-path" value={path} onChange={event => { setPath(event.target.value); setBrowser(null); setError(''); }}
            onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); browse(path); } }}
            placeholder="C:\\Users\\..." className="min-w-0 flex-1 border border-line bg-field rounded px-3 py-2 text-sm" />
          <button disabled={busy} onClick={() => browse(path)} aria-label="Sfoglia cartelle" title="Sfoglia cartelle"
            className="p-2 border border-line rounded hover:bg-slate-100 disabled:opacity-40"><FolderOpen size={18} /></button>
          <button disabled={busy || !path.trim() || folders.length >= 50} onClick={addFolder} aria-label="Aggiungi cartella" title="Aggiungi cartella"
            className="p-2 border border-line rounded hover:bg-slate-100 disabled:opacity-40"><Plus size={18} /></button>
        </div>
        {browser && (
          <div className="mt-3">
            <div className="flex items-center gap-2 py-2 border-b border-line">
              <button disabled={busy || !browser.parent} onClick={() => browse(browser.parent)} aria-label="Cartella superiore" title="Cartella superiore"
                className="p-2 shrink-0 disabled:opacity-30"><ArrowUp size={16} /></button>
              <span className="text-xs break-all">{browser.path}</span>
            </div>
            <ul aria-label="Sottocartelle" className="max-h-48 overflow-y-auto divide-y divide-slate-200">
              {browser.folders.map(folder => (
                <li key={folder.path}><button disabled={busy} onClick={() => browse(folder.path)}
                  className="w-full flex items-center gap-2 text-left text-sm py-2 px-2 hover:bg-slate-100 disabled:opacity-40">
                  <FolderOpen size={15} className="shrink-0 text-blue-700" /><span className="break-all">{folder.name}</span>
                </button></li>
              ))}
            </ul>
            {!browser.folders.length && <p className="py-3 text-xs text-muted">Nessuna sottocartella.</p>}
            <button disabled={busy || folders.length >= 50} onClick={addFolder} className="mt-2 flex items-center gap-2 text-sm text-blue-700 py-2 disabled:opacity-40">
              <Plus size={16} />Seleziona questa cartella
            </button>
          </div>
        )}
        {busy && <p role="status" className="text-xs text-muted mt-3">Caricamento...</p>}
        {error && <p role="alert" className="text-sm text-red-700 mt-3 break-words">{String(error)}</p>}
      </div>
      <div className="flex justify-end gap-3 px-5 py-4 border-t border-line">
        <button onClick={close} disabled={saving} className="text-sm px-3 py-2 disabled:opacity-40">Annulla</button>
        <button disabled={busy || !folders.length || folders.length > 50 || minSizeMb.trim() === '' || !Number.isFinite(Number(minSizeMb)) || Number(minSizeMb) < 0} onClick={save}
          className="flex items-center gap-2 bg-blue-600 hover:bg-blue-500 rounded px-4 py-2 text-sm text-white disabled:opacity-40"><Check size={16} />Salva cartelle</button>
      </div>
    </dialog>
  );
};


export default ScanFoldersDialog;

