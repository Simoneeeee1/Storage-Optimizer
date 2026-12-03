import calendar
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from backend.config import cfg
from backend.simulations import annotate_simulations

EXTENSIONS = {
    'documents': ('pdf', 'doc', 'docx', 'xls', 'xlsx', 'csv', 'ppt', 'pptx', 'txt', 'md', 'rtf', 'odt', 'ods', 'epub'),
    'images': ('jpg', 'jpeg', 'png', 'gif', 'webp', 'avif', 'heic', 'bmp', 'tif', 'tiff', 'svg', 'raw'),
    'videos': ('mp4', 'mkv', 'mov', 'avi', 'webm', 'm4v', 'wmv', 'mpeg', 'mpg'),
    'archives': ('zip', '7z', 'rar', 'tar', 'gz', 'bz2', 'xz', 'iso'),
}
SIZE = 'COALESCE(file_size_bytes, ABS(size_gb) * 1073741824, 0)'
SORTS = {'date_desc': 'timestamp DESC, id DESC', 'date_asc': 'timestamp ASC, id ASC',
         'size_desc': f'{SIZE} DESC, id DESC', 'size_asc': f'{SIZE} ASC, id ASC'}


def utc_boundary(day):
    return datetime.combine(day, time.min, ZoneInfo(cfg.SCAN_TIMEZONE)).astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def audit_page(conn, page=1, page_size=25, period='all', start=None, end=None,
               file_type='all', minimum=None, maximum=None, mode='all', sort='date_desc', search='', now=None):
    if period not in ('all', 'month', 'year', 'custom') or file_type not in (*EXTENSIONS, 'all', 'other') or mode not in ('all', 'real', 'simulated') or sort not in SORTS:
        raise ValueError('Filtro non valido.')
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError('La dimensione minima supera quella massima.')
    today = (now or datetime.now(ZoneInfo(cfg.SCAN_TIMEZONE))).date()
    if period == 'month':
        start = today.replace(day=1)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    elif period == 'year':
        start, end = date(today.year, 1, 1), date(today.year, 12, 31)
    elif period == 'custom':
        if not start or not end or start > end:
            raise ValueError('Seleziona un intervallo di date valido.')
    clauses, parameters = [], []
    if period != 'all':
        clauses.extend(('timestamp >= ?', 'timestamp < ?'))
        parameters.extend((utc_boundary(start), utc_boundary(end + timedelta(days=1))))
    if minimum is not None:
        clauses.append(f'{SIZE} >= ?')
        parameters.append(minimum * 1024 ** 2)
    if maximum is not None:
        clauses.append(f'{SIZE} <= ?')
        parameters.append(maximum * 1024 ** 2)
    if mode != 'all':
        clauses.append('dry_run = ?')
        parameters.append(int(mode == 'simulated'))
    if search.strip():
        pattern = '%' + search.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        clauses.append("(item_name LIKE ? ESCAPE '\\' OR action LIKE ? ESCAPE '\\' OR reason LIKE ? ESCAPE '\\')")
        parameters.extend((pattern,) * 3)
    if file_type != 'all':
        extensions = EXTENSIONS.get(file_type, tuple(extension for values in EXTENSIONS.values() for extension in values))
        checks = ' OR '.join("LOWER(COALESCE(item_name, '')) LIKE ?" for _ in extensions)
        clauses.append(f'NOT ({checks})' if file_type == 'other' else f'({checks})')
        parameters.extend(f'%.{extension}' for extension in extensions)
    where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
    total = conn.execute('SELECT COUNT(*) FROM audit_logs' + where, parameters).fetchone()[0]
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    rows = conn.execute('SELECT * FROM audit_logs' + where + f' ORDER BY {SORTS[sort]} LIMIT ? OFFSET ?',
                        [*parameters, page_size, (page - 1) * page_size]).fetchall()
    return {'items': annotate_simulations(conn, rows), 'total': total, 'page': page, 'pages': pages, 'page_size': page_size}


def real_statistics(conn, now=None, month_count=12, start=None, end=None):
    now = now or datetime.now(ZoneInfo(cfg.SCAN_TIMEZONE))
    if (start is None) != (end is None):
        raise ValueError('Seleziona entrambe le date.')
    if start is None:
        if month_count not in (1, 3, 12, 26):
            raise ValueError('Periodo non valido.')
        end = now.date()
        # Include oggi e risali di N mesi dalla fine esclusiva del periodo.
        following = end + timedelta(days=1)
        index = following.year * 12 + following.month - 1 - month_count
        year, month = divmod(index, 12)
        start = date(year, month + 1, min(following.day, calendar.monthrange(year, month + 1)[1]))
    if start > end:
        raise ValueError('La data iniziale supera quella finale.')
    first_index = start.year * 12 + start.month - 1
    last_index = end.year * 12 + end.month - 1
    if last_index - first_index >= 120:
        raise ValueError('Seleziona un intervallo di massimo 10 anni.')
    lower, upper = utc_boundary(start), utc_boundary(end + timedelta(days=1))
    size_gb = f'({SIZE} / 1073741824.0)'
    # Un file ripristinato dal cestino non conta piu come spazio recuperato.
    moved = ("action IN ('DELETE', 'DELETE_DUPLICATE') AND moved_to_trash = 1 AND NOT EXISTS "
             "(SELECT 1 FROM audit_logs r WHERE r.source_audit_id = audit_logs.id AND r.action = 'REINSTALL')")
    totals = conn.execute(f"""SELECT COUNT(*) AS count, COALESCE(SUM({size_gb}), 0) AS gb
        FROM audit_logs WHERE dry_run = 0 AND {moved} AND timestamp >= ? AND timestamp < ?""",
        (lower, upper)).fetchone()
    months = []
    for month_index in range(first_index, last_index + 1):
        year, month = divmod(month_index, 12)
        first = date(year, month + 1, 1)
        next_index = month_index + 1
        following = date(next_index // 12, next_index % 12 + 1, 1)
        row = conn.execute(f"""SELECT COUNT(*) AS count,
            COALESCE(SUM(CASE WHEN {moved} THEN 1 ELSE 0 END), 0) AS moved_count,
            COALESCE(SUM(CASE WHEN {moved} THEN {size_gb} ELSE 0 END), 0) AS moved_gb
            FROM audit_logs WHERE dry_run = 0 AND timestamp >= ? AND timestamp < ?
              AND action IN ('DELETE', 'DELETE_DUPLICATE', 'KEEP', 'REINSTALL')""",
            (max(lower, utc_boundary(first)), min(upper, utc_boundary(following)))).fetchone()
        months.append({'key': first.strftime('%Y-%m'), 'year': year, 'month': month + 1, 'count': row['count'],
                       'movedCount': row['moved_count'], 'movedGb': row['moved_gb']})
    return {'movedCount': totals['count'], 'movedGb': totals['gb'], 'months': months,
            'start': start.isoformat(), 'end': end.isoformat()}
