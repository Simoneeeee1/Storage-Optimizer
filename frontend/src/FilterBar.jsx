import React, { useState } from 'react';
import { RotateCcw, Search, SlidersHorizontal } from 'lucide-react';
import { filterError, initialFilters } from './fileFilters';

export default function FilterBar({ filters, onChange, search, onSearchChange }) {
  const [expanded, setExpanded] = useState(false);
  const update = (key, value) => onChange({ ...filters, [key]: value });
  const field = 'h-9 min-w-0 border border-line rounded bg-panel px-2 text-xs text-slate-700';
  const error = filterError(filters);
  const advancedActive = filters.min !== '' || filters.max !== '' || filters.sort !== 'date_desc';
  return (
    <div aria-label="Filtri log" className="mb-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[140px] flex-1">
          <Search size={15} className="absolute left-2.5 top-3 text-muted" />
          <input aria-label="Cerca nei log" value={search} onChange={event => onSearchChange(event.target.value)} placeholder="Cerca nei log..." className={`${field} w-full pl-8`} />
        </div>
        <select aria-label="Periodo" title="Periodo delle operazioni" value={filters.period} onChange={event => update('period', event.target.value)} className={`${field} w-36`}>
          <option value="all">Tutti i periodi</option><option value="month">Mese corrente</option><option value="year">Anno corrente</option><option value="custom">Personalizzato</option>
        </select>
        <select aria-label="Tipo di file" title="Tipo di file" value={filters.type} onChange={event => update('type', event.target.value)} className={`${field} w-28`}>
          <option value="all">Tutti i tipi</option><option value="documents">Documenti</option><option value="images">Immagini</option><option value="videos">Video</option><option value="archives">Archivi</option><option value="other">Altro</option>
        </select>
        <select aria-label="Modalita delle operazioni" title="Operazioni reali o simulate" value={filters.mode} onChange={event => update('mode', event.target.value)} className={`${field} w-32`}>
          <option value="all">Tutte le azioni</option><option value="simulated">Simulazioni</option><option value="real">Reali</option>
        </select>
        <button onClick={() => setExpanded(value => !value)} aria-label="Altri filtri" aria-expanded={expanded} aria-controls="advanced-log-filters" title="Dimensioni e ordinamento"
          className={`relative w-9 h-9 flex items-center justify-center rounded ${expanded || advancedActive ? 'bg-blue-50 text-blue-700' : 'text-muted hover:bg-slate-100'}`}>
          <SlidersHorizontal size={16} />{advancedActive && <span className="absolute top-1 right-1 w-1.5 h-1.5 bg-blue-600 rounded-full" />}
        </button>
        <button onClick={() => { onChange({ ...initialFilters, sort: 'date_desc' }); onSearchChange(''); }} aria-label="Azzera filtri" title="Azzera filtri" className="w-9 h-9 flex items-center justify-center text-muted hover:bg-slate-100 rounded"><RotateCcw size={16} /></button>
      </div>
      {(expanded || filters.period === 'custom') && <div id="advanced-log-filters" className="flex flex-wrap items-end gap-3 mt-3 pb-3 border-b border-line">
        {filters.period === 'custom' && <>
          <label className="text-xs text-muted">Dal<input aria-label="Data iniziale" type="date" value={filters.start} onChange={event => update('start', event.target.value)} className={`${field} block mt-1`} /></label>
          <label className="text-xs text-muted">Al<input aria-label="Data finale" type="date" value={filters.end} onChange={event => update('end', event.target.value)} className={`${field} block mt-1`} /></label>
        </>}
        {expanded && <>
          <label className="text-xs text-muted">Minimo (MB)<input aria-label="Dimensione minima filtro" type="number" min="0" step="any" value={filters.min} placeholder="0" onChange={event => update('min', event.target.value)} className={`${field} block w-28 mt-1`} /></label>
          <label className="text-xs text-muted">Massimo (MB)<input aria-label="Dimensione massima filtro" type="number" min="0" step="any" value={filters.max} placeholder="Nessuno" onChange={event => update('max', event.target.value)} className={`${field} block w-28 mt-1`} /></label>
          <label className="text-xs text-muted">Ordina<select aria-label="Ordinamento" value={filters.sort} onChange={event => update('sort', event.target.value)} className={`${field} block mt-1`}>
            <option value="date_desc">Piu recenti</option><option value="date_asc">Meno recenti</option><option value="size_desc">Piu grandi</option><option value="size_asc">Piu piccoli</option>
          </select></label>
        </>}
      </div>}
      {error && <p role="alert" className="text-sm text-red-700 mt-2">{error}</p>}
    </div>
  );
}
