import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { API, extractError } from './api';
import { formatSize } from './fileFilters';

export default function StatisticsTab({ revision }) {
  const [period, setPeriod] = useState('1');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [statistics, setStatistics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const validation = period === 'custom' && (!start || !end || start > end)
    ? 'Seleziona un intervallo di date valido.' : '';
  useEffect(() => {
    if (validation) { setLoading(false); return; }
    const controller = new AbortController();
    setLoading(true);
    setError('');
    const params = new URLSearchParams(period === 'custom' ? { start, end } : { months: period });
    fetch(`${API}/statistics?${params}`, { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error(await extractError(response));
        return response.json();
      })
      .then(value => { if (!controller.signal.aborted) setStatistics(value); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [period, start, end, validation, revision, retry]);
  const changePeriod = value => { setPeriod(value); setStatistics(null); };
  const changeDate = (setter, value) => { setter(value); setStatistics(null); };
  const dateLabel = value => new Date(`${value}T12:00:00`).toLocaleDateString('it-IT');
  const field = 'h-9 rounded border border-line bg-field px-2 text-xs text-ink';
  const controls = <div className="flex flex-wrap items-end gap-3 mb-5">
    <label className="text-xs text-muted">Periodo
      <select aria-label="Periodo statistiche" value={period} onChange={event => changePeriod(event.target.value)} className={`${field} block mt-1`}>
        <option value="1">Ultimo mese</option><option value="3">Ultimi 3 mesi</option>
        <option value="12">Ultimi 12 mesi</option><option value="26">Ultimi 26 mesi</option>
        <option value="custom">Personalizzato</option>
      </select>
    </label>
    {period === 'custom' && <>
      <label className="text-xs text-muted">Dal<input aria-label="Statistiche dal" type="date" value={start} onChange={event => changeDate(setStart, event.target.value)} className={`${field} block mt-1`} /></label>
      <label className="text-xs text-muted">Al<input aria-label="Statistiche al" type="date" value={end} onChange={event => changeDate(setEnd, event.target.value)} className={`${field} block mt-1`} /></label>
    </>}
    {statistics && <span className="text-xs text-muted pb-2">{dateLabel(statistics.start)} – {dateLabel(statistics.end)}</span>}
  </div>;
  if (validation || error || !statistics) return <section aria-label="Statistiche" aria-busy={loading}>{controls}
    {validation ? <p role="alert" className="text-sm text-muted">{validation}</p> : error
      ? <div role="alert" className="flex items-center gap-2 text-sm text-red-700">{error}<button onClick={() => setRetry(value => value + 1)} aria-label="Riprova statistiche" title="Riprova"><RefreshCw size={16} /></button></div>
      : <p role="status" className="text-sm text-muted">Caricamento statistiche...</p>}
  </section>;
  const maxCount = Math.max(1, ...statistics.months.map(month => month.count));
  return (
    <section aria-label="Statistiche" aria-busy={loading}>
      {controls}
      <dl className="grid grid-cols-1 sm:grid-cols-3 gap-6 pb-6 border-b border-line">
        <div><dt className="text-sm text-muted">Spazio recuperabile ora dai duplicati</dt><dd className="text-2xl font-bold text-blue-700 mt-2">{formatSize(statistics.recoverableGb)}</dd><dd className="text-xs text-muted mt-1">{statistics.groupCount} {statistics.groupCount === 1 ? 'gruppo' : 'gruppi'}</dd></div>
        <div><dt className="text-sm text-muted">File spostati nel cestino</dt><dd className="text-2xl font-bold text-ink mt-2">{statistics.movedCount}</dd></div>
        <div><dt className="text-sm text-muted">Dimensione dei file spostati</dt><dd className="text-2xl font-bold text-ink mt-2">{formatSize(statistics.movedGb)}</dd></div>
      </dl>
      <div className="flex flex-wrap items-center justify-between gap-2 mt-6 mb-4">
        <h2 className="font-semibold text-slate-800">Operazioni reali per mese</h2>
        <span className="text-xs text-muted">{loading ? 'Aggiornamento...' : 'Periodo selezionato'}</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm min-w-[420px]">
          <thead><tr className="text-left text-xs text-muted border-b border-line"><th className="pb-3 font-medium">Mese</th><th className="pb-3 font-medium">Operazioni</th><th className="pb-3 font-medium text-right">File spostati</th><th className="pb-3 font-medium text-right">Dimensione</th></tr></thead>
          <tbody>{statistics.months.map(month => <tr key={month.key} className="border-b border-slate-100">
            <th scope="row" className="py-3 font-medium text-left whitespace-nowrap">{month.label ?? new Date(month.year, month.month - 1, 1).toLocaleDateString('it-IT', { month: 'short', year: 'numeric' })}</th>
            <td className="py-3 px-3"><div className="flex items-center gap-2"><div className="h-2 w-24 sm:w-40 bg-slate-100 rounded overflow-hidden"><div className="h-full bg-blue-600" style={{ width: `${month.count / maxCount * 100}%` }} /></div><span className="tabular-nums">{month.count}</span></div></td>
            <td className="py-3 text-right tabular-nums">{month.movedCount}</td><td className="py-3 text-right whitespace-nowrap">{formatSize(month.movedGb)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </section>
  );
}
