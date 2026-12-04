import React, { useState } from 'react';
import { Copy, CheckCheck, ChevronUp, ChevronDown, Trash2, AlertTriangle, RefreshCw } from 'lucide-react';
import { formatSize } from './fileFilters';
import RevealButton from './RevealButton';
const formatPath = p => p.length > 52 ? '…' + p.slice(-52) : p;
const DuplicateGroup = ({ files, onDelete, deletingId, dryRun, onError, onChoose, choosingId }) => {
  const [expanded, setExpanded] = useState(true);

  const totalSize  = files.reduce((acc, f) => acc + f.size_gb, 0);
  const wastedSize = totalSize - files[0].size_gb;

  return (
    <div className="border border-line rounded-lg overflow-hidden bg-panel hover:border-line transition-colors">

      <button
        onClick={() => setExpanded(v => !v)}
        aria-expanded={expanded}
        className="w-full flex items-center justify-between p-5 text-left group"
      >
        <div className="flex items-center gap-4 min-w-0">
          <div className="shrink-0 w-10 h-10 rounded-lg bg-orange-500/10 border border-orange-500/20 flex items-center justify-center">
            <Copy size={18} className="text-orange-700" />
          </div>
          <div className="min-w-0">
            <p className="font-bold text-ink truncate">{files[0].name}</p>
            <p className="text-[11px] text-muted font-mono mt-0.5 truncate">
              {files.length} copie &nbsp;·&nbsp; {formatSize(totalSize)} totali
            </p>
          </div>
        </div>
        <div className="flex items-center gap-4 shrink-0 ml-4">
          <span className="hidden sm:block text-orange-700 text-xs font-black bg-orange-500/8 border border-orange-500/15 px-3 py-1 rounded-lg">
            {formatSize(wastedSize)} recuperabili
          </span>
          {expanded
            ? <ChevronUp  size={16} className="text-muted group-hover:text-slate-700 transition-colors" />
            : <ChevronDown size={16} className="text-muted group-hover:text-slate-700 transition-colors" />
          }
        </div>
      </button>

      {expanded && (
        <div className="border-t border-line divide-y divide-slate-200/60">
          {files.map((file, idx) => (
            <div
              key={file.id}
              className="flex flex-col items-stretch gap-3 sm:flex-row sm:items-center sm:justify-between px-5 py-3.5 hover:bg-slate-100/30 transition-colors group/row"
            >
              <div className="flex items-center gap-3 min-w-0">
                <label className={`shrink-0 inline-flex items-center gap-1.5 text-[10px] ${(file.is_kept ?? idx === 0) ? 'text-emerald-700 font-semibold' : 'text-muted'}`}>
                  <input type="radio" name={`keep-${files[0].file_hash || files[0].id}`}
                    aria-label={`Conserva ${file.name}: ${file.real_path}`}
                    checked={file.is_kept ?? idx === 0} onChange={() => onChoose(file.id)}
                    disabled={deletingId !== null || choosingId !== null} className="accent-blue-600 w-3.5 h-3.5" />
                  {(file.is_kept ?? idx === 0) ? 'Copia da conservare' : 'Conserva'}
                </label>
                <span
                  className="text-muted text-xs font-mono truncate"
                  title={file.real_path}
                >
                  {formatPath(file.real_path)}
                </span>
              </div>
              <div className="flex items-center justify-end gap-4 shrink-0 sm:ml-3">
                <RevealButton kind="duplicate" id={file.id} onError={onError} />
                <span className="text-muted text-xs">{formatSize(file.size_gb)}</span>
                {!(file.is_kept ?? idx === 0) && (
                  <button
                    onClick={() => onDelete(file.id)}
                    disabled={deletingId !== null || choosingId !== null}
                    title={dryRun ? 'Simula lo spostamento nel cestino' : 'Sposta nel cestino'}
                    className={`flex items-center gap-1.5 text-[11px] font-black uppercase px-3 py-1.5 rounded-lg transition-all
                      ${deletingId === file.id
                        ? 'bg-slate-100 text-muted cursor-not-allowed'
                        : 'bg-slate-100 text-muted hover:bg-red-600 hover:text-white border border-transparent'
                      }`}
                  >
                    <Trash2 size={12} />
                    {deletingId === file.id ? 'Spostamento…' : dryRun ? 'Simula cestino' : 'Sposta nel cestino'}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};


// DuplicatesTab

const DuplicatesTab = ({ duplicates, loading, onDelete, deletingId, dryRun, onError, onChoose, choosingId, onDeleteAll, bulk, scanRunning }) => {
  const groups = Object.entries(duplicates);

  const totalWasted = groups.reduce((acc, [, files]) => (
    acc + files.slice(1).reduce((s, f) => s + f.size_gb, 0)
  ), 0);

  if (loading) return (
    <div className="flex items-center justify-center py-24 text-muted">
      <div className="w-6 h-6 border-2 border-line border-t-blue-500 rounded-full animate-spin mr-3" />
      Analisi duplicati in corso…
    </div>
  );

  if (groups.length === 0) return (
    <div className="text-center py-20 text-muted italic font-medium">
      Nessun duplicato trovato nelle cartelle analizzate sopra la dimensione minima.
    </div>
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 py-3 border-b border-line">
        <div className="flex items-center gap-3">
          <AlertTriangle size={16} className="text-orange-700" />
          <span className="text-slate-700 text-sm">
            <span className="font-black text-ink">{groups.length}</span> gruppi di duplicati trovati
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {bulk && <span role="status" className="text-xs text-muted">{bulk.label} {bulk.current}/{bulk.total}…</span>}
          <span className="text-orange-700 font-black text-sm">
            {formatSize(totalWasted)} recuperabili
          </span>
          {onDeleteAll && (
            <button onClick={onDeleteAll} disabled={bulk != null || deletingId !== null || choosingId !== null || scanRunning}
              title="In ogni gruppo resta la copia scelta da conservare"
              className="px-3 py-1.5 rounded-lg border border-line text-xs font-bold text-slate-700 hover:bg-red-600 hover:text-white disabled:opacity-40">
              {dryRun ? 'Simula cestino su tutte le copie extra' : 'Sposta nel cestino tutte le copie extra'}
            </button>
          )}
        </div>
      </div>
      {groups.map(([hash, files]) => (
        <DuplicateGroup
          key={hash}
          files={files}
          onError={onError}
          onDelete={onDelete}
          onChoose={onChoose}
          choosingId={choosingId}
          deletingId={deletingId}
          dryRun={dryRun}
        />
      ))}
    </div>
  );
};



export default DuplicatesTab;

