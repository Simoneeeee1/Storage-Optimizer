import React, { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, RefreshCw, RotateCcw, Trash2 } from 'lucide-react';
import FilterBar from './FilterBar';
import { API, extractError } from './api';
import { filterError, formatSize, rowDate } from './fileFilters';

export default function AuditTab({ filters, onFiltersChange, search, onSearchChange, revision, dryRun, scanRunning, applyingId, restoringId, onApply, onRestore }) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ items: [], total: 0, page: 1, pages: 1 });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (filterError(filters)) { setData({ items: [], total: 0, page: 1, pages: 1 }); setLoading(false); setError(''); return; }
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setLoading(true);
      const params = new URLSearchParams({ page, page_size: 25, period: filters.period, file_type: filters.type, mode: filters.mode, sort: filters.sort, search });
      if (filters.period === 'custom') { params.set('start', filters.start); params.set('end', filters.end); }
      if (filters.min !== '') params.set('minimum', filters.min);
      if (filters.max !== '') params.set('maximum', filters.max);
      try {
        const response = await fetch(`${API}/audit/page?${params}`, { signal: controller.signal });
        if (!response.ok) throw new Error(await extractError(response));
        const result = await response.json();
        setData(result);
        if (result.page !== page) setPage(result.page);
        setError('');
      } catch (failure) { if (failure.name !== 'AbortError') setError(failure.message); }
      finally { if (!controller.signal.aborted) setLoading(false); }
    }, 180);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [filters, search, page, revision, retry]);

  return (
    <section aria-label="Storico operazioni">
      <FilterBar filters={filters} onChange={value => { setPage(1); onFiltersChange(value); }} search={search} onSearchChange={value => { setPage(1); onSearchChange(value); }} />
      {error && <div role="alert" className="flex items-center gap-2 mb-3 text-sm text-red-700">{error}<button onClick={() => setRetry(value => value + 1)} title="Riprova" aria-label="Riprova caricamento log"><RefreshCw size={16} /></button></div>}
      <div className="bg-panel rounded-lg border border-line overflow-x-auto" aria-busy={loading}>
        {!data.items.length ? <p className="p-8 text-center text-sm text-muted">{loading ? 'Caricamento...' : 'Nessuna operazione corrisponde ai filtri.'}</p> : <table className="w-full min-w-[740px] text-left text-sm">
          <thead className="text-muted uppercase text-[10px]"><tr>{['Data', 'Elemento', 'Dimensione', 'Azione', 'Motivo', 'Azioni'].map(label => <th key={label} className="p-3">{label}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-200">
            {data.items.map(row => <tr key={row.id} className="hover:bg-field">
              <td className="p-3 text-xs text-muted whitespace-nowrap">{rowDate(row, 'audit')?.toLocaleString('it-IT', { dateStyle: 'short', timeStyle: 'short' }) ?? '-'}</td>
              <td className="p-3 font-semibold text-ink break-all">{row.item_name}</td>
              <td className="p-3 whitespace-nowrap text-muted" title={row.file_size_bytes == null && !row.size_gb ? 'Dimensione storica non disponibile' : undefined}>
                {row.file_size_bytes == null && !row.size_gb ? 'N/D' : formatSize(row.file_size_bytes != null ? row.file_size_bytes / 1024 ** 3 : Math.abs(row.size_gb || 0))}</td>
              <td className="p-3 text-xs"><span className={row.dry_run ? 'text-amber-700' : row.moved_to_trash ? 'text-blue-700' : 'text-muted'}>
                {['DELETE', 'DELETE_DUPLICATE'].includes(row.action) ? row.dry_run ? 'Cestino simulato' : row.moved_to_trash ? 'Spostato nel cestino' : 'File gia assente' : row.action === 'REINSTALL' ? 'Ripristinato' : row.action === 'KEEP' ? 'Mantenuto' : 'Rilevato'}
              </span></td>
              <td className="p-3 text-xs text-muted">{row.reason}</td>
              <td className="p-3 text-right">
                {row.can_apply && <button onClick={() => onApply(row)} disabled={dryRun || scanRunning || applyingId !== null || restoringId !== null}
                  title={dryRun ? 'Attiva la modalita reale' : 'Sposta davvero nel cestino'} aria-label={`Sposta davvero nel cestino: ${row.item_name}`}
                  className="inline-flex items-center gap-2 px-2 py-1.5 text-xs text-blue-700 hover:bg-blue-50 rounded disabled:opacity-40 whitespace-nowrap"><Trash2 size={14} />{applyingId === row.id ? 'Spostamento...' : 'Sposta davvero'}</button>}
                {row.can_restore && <button onClick={() => onRestore(row)} disabled={scanRunning || applyingId !== null || restoringId !== null}
                  title="Ripristina dal cestino nella posizione originale" aria-label={`Ripristina dal cestino: ${row.item_name}`}
                  className="inline-flex items-center gap-2 px-2 py-1.5 text-xs text-blue-700 hover:bg-blue-50 rounded disabled:opacity-40 whitespace-nowrap">
                  <RotateCcw size={15} className={restoringId === row.id ? 'animate-spin' : ''} />{restoringId === row.id ? 'Ripristino...' : 'Ripristina'}</button>}
                {row.applied_audit_id && <span className="text-xs text-emerald-700 whitespace-nowrap">{row.dry_run ? 'Gia eseguita' : 'Ripristinato'}</span>}
              </td>
            </tr>)}
          </tbody>
        </table>}
      </div>
      <div className="flex flex-wrap justify-between items-center gap-3 mt-3 text-xs text-muted">
        <span>{data.total} operazioni{loading ? ' · Aggiornamento...' : ''}</span>
        <div className="flex items-center gap-2">
          <button onClick={() => setPage(value => Math.max(1, value - 1))} disabled={page <= 1 || loading} aria-label="Pagina precedente" title="Pagina precedente" className="p-2 disabled:opacity-30"><ChevronLeft size={16} /></button>
          <span className="min-w-20 text-center">{data.page} / {data.pages}</span>
          <button onClick={() => setPage(value => value + 1)} disabled={page >= data.pages || loading} aria-label="Pagina successiva" title="Pagina successiva" className="p-2 disabled:opacity-30"><ChevronRight size={16} /></button>
        </div>
      </div>
    </section>
  );
}
