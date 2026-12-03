export const initialFilters = { period: 'all', start: '', end: '', type: 'all', min: '', max: '', sort: 'size_desc', mode: 'all' };

const extensions = {
  documents: ['pdf', 'doc', 'docx', 'xls', 'xlsx', 'csv', 'ppt', 'pptx', 'txt', 'md', 'rtf', 'odt', 'ods', 'epub'],
  images: ['jpg', 'jpeg', 'png', 'gif', 'webp', 'avif', 'heic', 'bmp', 'tif', 'tiff', 'svg', 'raw'],
  videos: ['mp4', 'mkv', 'mov', 'avi', 'webm', 'm4v', 'wmv', 'mpeg', 'mpg'],
  archives: ['zip', '7z', 'rar', 'tar', 'gz', 'bz2', 'xz', 'iso'],
};

export function fileCategory(row) {
  if (row.type === 'FOLDER') return 'other';
  const extension = (row.name ?? row.item_name ?? '').split('.').pop().toLowerCase();
  return Object.keys(extensions).find(category => extensions[category].includes(extension)) ?? 'other';
}

export function rowSizeGb(row) {
  return row.file_size_bytes != null ? row.file_size_bytes / 1024 ** 3 : Math.abs(Number(row.size_gb) || 0);
}

export function formatSize(gb = 0) {
  let value = Math.abs(gb) * 1024 ** 3;
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit++; }
  return `${value.toLocaleString('it-IT', { maximumFractionDigits: 2 })} ${units[unit]}`;
}

export function rowDate(row, kind) {
  if (kind === 'duplicate') return row.mtime == null ? null : new Date(row.mtime * 1000);
  const value = kind === 'audit' ? row.timestamp : row.last_used;
  if (!value) return null;
  const normalized = value.replace(' ', 'T');
  return new Date(kind === 'audit' && !/[Zz]|[+-]\d\d:\d\d$/.test(normalized) ? `${normalized}Z` : normalized);
}

export function filterError(filters) {
  if (filters.min !== '' && (!Number.isFinite(Number(filters.min)) || Number(filters.min) < 0)
      || filters.max !== '' && (!Number.isFinite(Number(filters.max)) || Number(filters.max) < 0)) return 'Le dimensioni devono essere numeri positivi.';
  if (filters.min !== '' && filters.max !== '' && Number(filters.min) > Number(filters.max)) return 'La dimensione minima supera quella massima.';
  if (filters.period === 'custom' && (!filters.start || !filters.end)) return 'Seleziona entrambe le date.';
  if (filters.period === 'custom' && filters.start > filters.end) return 'La data iniziale supera quella finale.';
  return '';
}

export function periodBounds(filters, now = new Date()) {
  if (filters.period === 'month') return [new Date(now.getFullYear(), now.getMonth(), 1), new Date(now.getFullYear(), now.getMonth() + 1, 1)];
  if (filters.period === 'year') return [new Date(now.getFullYear(), 0, 1), new Date(now.getFullYear() + 1, 0, 1)];
  if (filters.period === 'custom' && filters.start && filters.end) {
    const end = new Date(`${filters.end}T00:00:00`);
    end.setDate(end.getDate() + 1);
    return [new Date(`${filters.start}T00:00:00`), end];
  }
  return [null, null];
}

export function matchesFilters(row, filters, kind, now = new Date()) {
  if (filterError(filters)) return false;
  if (filters.type !== 'all' && fileCategory(row) !== filters.type) return false;
  if (kind === 'audit' && filters.mode !== 'all' && Boolean(row.dry_run) !== (filters.mode === 'simulated')) return false;
  const mb = rowSizeGb(row) * 1024;
  if (filters.min !== '' && mb < Number(filters.min) || filters.max !== '' && mb > Number(filters.max)) return false;
  const [start, end] = periodBounds(filters, now);
  const date = rowDate(row, kind);
  if (start && (!date || !Number.isFinite(date.getTime()) || date < start || date >= end)) return false;
  return true;
}

export function filterRows(rows, filters, kind, now = new Date()) {
  return rows.filter(row => matchesFilters(row, filters, kind, now)).sort((a, b) => {
    const difference = filters.sort.startsWith('size') ? rowSizeGb(a) - rowSizeGb(b) : (rowDate(a, kind)?.getTime() || 0) - (rowDate(b, kind)?.getTime() || 0);
    return difference * (filters.sort.endsWith('desc') ? -1 : 1) || (a.name ?? a.item_name ?? '').localeCompare(b.name ?? b.item_name ?? '');
  });
}

export function filterDuplicateGroups(groups, filters, now = new Date()) {
  return Object.fromEntries(Object.entries(groups).filter(([, files]) => files.length > 1 && files.some(file => matchesFilters(file, filters, 'duplicate', now)))
    .sort(([, a], [, b]) => {
      const value = files => filters.sort.startsWith('size') ? files.reduce((total, file) => total + rowSizeGb(file), 0) - rowSizeGb(files[0]) : Math.max(...files.map(file => rowDate(file, 'duplicate')?.getTime() || 0));
      return (value(a) - value(b)) * (filters.sort.endsWith('desc') ? -1 : 1);
    }));
}

export function computeStatistics(audit, groups, filters, now = new Date()) {
  const real = audit.filter(row => !row.dry_run && ['DELETE', 'DELETE_DUPLICATE', 'REINSTALL', 'KEEP'].includes(row.action)
    && matchesFilters(row, { ...filters, mode: 'all' }, 'audit', now));
  const moved = real.filter(row => row.moved_to_trash && ['DELETE', 'DELETE_DUPLICATE'].includes(row.action));
  const duplicateFilters = { ...filters, mode: 'all' };
  const selectedGroups = filterDuplicateGroups(groups, duplicateFilters, now);
  const recoverableGb = Object.values(selectedGroups).reduce((total, files) => total + files.slice(1).reduce((sum, row) => sum + rowSizeGb(row), 0), 0);
  let [start, end] = periodBounds(filters, now);
  start ??= new Date(now.getFullYear(), now.getMonth() - 11, 1);
  end ??= new Date(now.getFullYear(), now.getMonth() + 1, 1);
  const months = [];
  if (!filterError(filters)) {
    for (const date = new Date(start.getFullYear(), start.getMonth(), 1); date < end; date.setMonth(date.getMonth() + 1)) {
      const next = new Date(date.getFullYear(), date.getMonth() + 1, 1);
      const operations = real.filter(row => { const timestamp = rowDate(row, 'audit'); return timestamp >= date && timestamp < next; });
      const trashed = operations.filter(row => row.moved_to_trash && ['DELETE', 'DELETE_DUPLICATE'].includes(row.action));
      months.push({ key: `${date.getFullYear()}-${date.getMonth()}`, label: date.toLocaleDateString('it-IT', { month: 'short', year: 'numeric' }), count: operations.length,
        movedCount: trashed.length, movedGb: trashed.reduce((total, row) => total + rowSizeGb(row), 0) });
    }
  }
  return { recoverableGb, groupCount: Object.keys(selectedGroups).length, movedCount: moved.length, movedGb: moved.reduce((total, row) => total + rowSizeGb(row), 0), months };
}
