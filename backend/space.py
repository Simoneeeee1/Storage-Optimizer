import hashlib
import json
import logging
import os
import shutil
import time
from collections import Counter
from datetime import datetime, timezone

from backend.config import cfg
from backend.scan_control import check_cancelled
from backend.protection import ProtectionRules
from backend.duplicate_choices import is_reference
from backend.space_state import action_for
from backend.file_access import file_access

LARGE_FILE_BYTES = 500 * 1024 ** 2
# Sotto questa soglia i file entrano solo nei totali per cartella: salvarli uno
# per uno faceva crescere il DB di decine di MB a ogni misurazione (e ogni
# backup prima di una pulizia reale ne copiava l'intero peso).
SPACE_MIN_FILE_BYTES = 1024 ** 2
logger = logging.getLogger(__name__)
SPACE_DDL = """
-- Ogni misurazione ha un proprio stato: una run parziale non sostituisce
-- il riferimento completo usato per calcolare le novita.
CREATE TABLE IF NOT EXISTS space_runs (
    id INTEGER PRIMARY KEY, scope TEXT NOT NULL, roots TEXT NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT, state TEXT NOT NULL DEFAULT 'running',
    errors INTEGER NOT NULL DEFAULT 0, baseline_id INTEGER, duration_seconds REAL,
    new_large INTEGER NOT NULL DEFAULT 0, modified_large INTEGER NOT NULL DEFAULT 0,
    new_groups INTEGER NOT NULL DEFAULT 0
);
-- Dimensioni in byte interi: niente arrotondamenti nei confronti.
-- path_key normalizza il percorso; run_id separa i due inventari confrontati.
CREATE TABLE IF NOT EXISTS space_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES space_runs(id) ON DELETE CASCADE,
    path TEXT NOT NULL, path_key TEXT NOT NULL, root TEXT NOT NULL, size_bytes INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL, change TEXT,
    UNIQUE(run_id, path_key)
);
CREATE INDEX IF NOT EXISTS idx_space_files_size ON space_files(run_id, size_bytes DESC);
CREATE INDEX IF NOT EXISTS idx_space_files_root ON space_files(run_id, root, size_bytes DESC);
-- Memorizziamo i gruppi presenti, senza ricopiare il contenuto dei file.
-- Totali per cartella, compresi i file piccoli non salvati singolarmente.
CREATE TABLE IF NOT EXISTS space_roots (
    run_id INTEGER NOT NULL REFERENCES space_runs(id) ON DELETE CASCADE,
    root TEXT NOT NULL, size_bytes INTEGER NOT NULL, file_count INTEGER NOT NULL,
    PRIMARY KEY(run_id, root)
);
CREATE TABLE IF NOT EXISTS space_groups (
    run_id INTEGER NOT NULL REFERENCES space_runs(id) ON DELETE CASCADE,
    file_hash TEXT NOT NULL, PRIMARY KEY(run_id, file_hash)
);
-- Stesso file e stessa impronta non devono generare due spostamenti.
-- La simulazione resta separata dall'operazione reale.
CREATE TABLE IF NOT EXISTS space_actions (
    path_key TEXT NOT NULL, size_bytes INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
    dry_run INTEGER NOT NULL, audit_id INTEGER NOT NULL REFERENCES audit_logs(id),
    PRIMARY KEY(path_key,size_bytes,mtime_ns,dry_run)
);
"""


def normalized(path):
    return os.path.normcase(os.path.abspath(path))


def scan_scope(conn, targets):
    candidates = sorted(set(os.path.abspath(path) for path in targets), key=lambda path: (len(path), path))
    roots = []
    for path in candidates:
        covered = False
        for root in roots:
            try:
                if os.path.commonpath([normalized(path), normalized(root)]) == normalized(root):
                    covered = True
                    break
            except ValueError:
                continue
        if not covered:
            roots.append(path)
    exceptions = [tuple(row) for row in conn.execute('SELECT name, type, real_path FROM exceptions ORDER BY id')]
    scope = json.dumps([sorted(candidates), cfg.RECURSIVE, cfg.MIN_SIZE_GB, exceptions], sort_keys=True)
    return roots, hashlib.sha256(scope.encode()).hexdigest()


def collect_space(conn, targets, progress=None, should_cancel=None):
    """Raccoglie solo metadati, a lotti: non apre il contenuto dei file.

    Conserviamo due misurazioni complete per il confronto e l'ultimo tentativo.
    Le chiavi esterne rimuovono le righe figlie quando scade una vecchia run.
    """
    roots, scope = scan_scope(conn, targets)
    started = time.monotonic()
    logger.info('Misurazione spazio avviata: includo le sottocartelle e leggo soltanto i metadati, non il contenuto dei file.')
    previous = conn.execute("SELECT id FROM space_runs WHERE scope = ? AND state = 'completed' ORDER BY id DESC LIMIT 1", (scope,)).fetchone()
    cursor = conn.execute('INSERT INTO space_runs(scope, roots, started_at) VALUES (?, ?, ?)',
                          (scope, json.dumps(roots), datetime.now(timezone.utc).isoformat()))
    run_id = cursor.lastrowid
    conn.commit()
    errors = 0
    count = 0
    pending = []
    totals = {root: [0, 0] for root in roots}

    def unreadable(error):
        nonlocal errors
        errors += 1

    try:
        for root in roots:
            check_cancelled(should_cancel)
            if progress:
                progress(phase='space', current_path=root, indexed=count)
            for current, dirs, files in os.walk(root, onerror=unreadable, followlinks=False):
                check_cancelled(should_cancel)
                dirs[:] = [name for name in dirs if not name.startswith('.') and not os.path.islink(os.path.join(current, name))
                           and not (hasattr(os.path, 'isjunction') and os.path.isjunction(os.path.join(current, name)))]
                for name in files:
                    check_cancelled(should_cancel)
                    if name.startswith('.'):
                        continue
                    path = os.path.join(current, name)
                    if os.path.islink(path):
                        continue
                    try:
                        stat = os.stat(path, follow_symlinks=False)
                    except OSError:
                        errors += 1
                        continue
                    totals[root][0] += stat.st_size
                    totals[root][1] += 1
                    count += 1
                    if stat.st_size < SPACE_MIN_FILE_BYTES:
                        continue
                    pending.append((run_id, os.path.abspath(path), normalized(path), root, stat.st_size, stat.st_mtime_ns))
                    if len(pending) >= 500:
                        conn.executemany('INSERT OR IGNORE INTO space_files(run_id,path,path_key,root,size_bytes,mtime_ns) VALUES (?,?,?,?,?,?)', pending)
                        conn.commit()
                        pending.clear()
                        if progress:
                            progress(phase='space', current_path=current, indexed=count)
        conn.executemany('INSERT OR IGNORE INTO space_files(run_id,path,path_key,root,size_bytes,mtime_ns) VALUES (?,?,?,?,?,?)', pending)
        conn.executemany('INSERT INTO space_roots(run_id,root,size_bytes,file_count) VALUES (?,?,?,?)',
                         [(run_id, root, size, files) for root, (size, files) in totals.items()])
        check_cancelled(should_cancel)
        # Contiamo solo i gruppi effettivamente presenti in questo inventario.
        collation = 'NOCASE' if os.name == 'nt' else 'BINARY'
        duplicate_counts = Counter()
        rules = ProtectionRules(conn)
        for duplicate in conn.execute(f"""SELECT d.file_hash, f.path FROM duplicates d
            JOIN space_files f ON f.path = d.real_path COLLATE {collation} AND f.run_id = ?
            WHERE d.status = 'ACTIVE' AND f.size_bytes >= ?
              AND ABS(d.mtime * 1000000000 - f.mtime_ns) < 1000""",
              (run_id, int(cfg.MIN_SIZE_GB * 1024 ** 3))):
            path = normalized(duplicate['path'])
            if rules.matches(path):
                continue
            for target in targets:
                target = normalized(target)
                try:
                    eligible = os.path.dirname(path) == target or (cfg.RECURSIVE and os.path.commonpath([path, target]) == target)
                except ValueError:
                    eligible = False
                if eligible:
                    duplicate_counts[duplicate['file_hash']] += 1
                    break
        conn.executemany('INSERT INTO space_groups(run_id,file_hash) VALUES (?,?)',
                         [(run_id, digest) for digest, count in duplicate_counts.items() if count > 1])
        baseline = previous['id'] if previous and not errors else None
        new_large = modified_large = new_groups = 0
        if baseline:
            conn.execute("""UPDATE space_files SET change = CASE
                WHEN NOT EXISTS (SELECT 1 FROM space_files p WHERE p.run_id=? AND p.path_key=space_files.path_key) THEN 'new'
                WHEN EXISTS (SELECT 1 FROM space_files p WHERE p.run_id=? AND p.path_key=space_files.path_key
                  AND (p.size_bytes != space_files.size_bytes OR p.mtime_ns != space_files.mtime_ns)) THEN 'modified'
                ELSE NULL END WHERE run_id=?""", (baseline, baseline, run_id))
            new_large = conn.execute("SELECT COUNT(*) FROM space_files WHERE run_id=? AND change='new' AND size_bytes>=?", (run_id, LARGE_FILE_BYTES)).fetchone()[0]
            modified_large = conn.execute("SELECT COUNT(*) FROM space_files WHERE run_id=? AND change='modified' AND size_bytes>=?", (run_id, LARGE_FILE_BYTES)).fetchone()[0]
            new_groups = conn.execute("""SELECT COUNT(*) FROM space_groups g WHERE run_id=? AND NOT EXISTS
                (SELECT 1 FROM space_groups p WHERE p.run_id=? AND p.file_hash=g.file_hash)""", (run_id, baseline)).fetchone()[0]
        conn.execute("""UPDATE space_runs SET finished_at=?, state=?, errors=?, baseline_id=?,
            duration_seconds=?, new_large=?, modified_large=?, new_groups=? WHERE id=?""",
            (datetime.now(timezone.utc).isoformat(), 'partial' if errors else 'completed', errors, baseline,
             round(time.monotonic() - started, 2), new_large, modified_large, new_groups, run_id))
        # Lo storico tecnico resta limitato; il log delle operazioni non viene toccato.
        conn.execute("""DELETE FROM space_runs WHERE id != ? AND id NOT IN
            (SELECT id FROM space_runs WHERE state='completed' ORDER BY id DESC LIMIT 2)""", (run_id,))
        conn.commit()
        logger.log(logging.WARNING if errors else logging.INFO,
                   'Misurazione spazio %s: %s file registrati in %.2f secondi; %s percorsi non leggibili.%s',
                   'parziale' if errors else 'completata', count, time.monotonic() - started, errors,
                   ' Conservo l\'ultimo rapporto completo, se disponibile.' if errors else '')
        if progress:
            progress(indexed=count)
    except BaseException:
        conn.rollback()
        conn.execute('DELETE FROM space_runs WHERE id=?', (run_id,))
        conn.commit()
        raise
    return run_id


def space_report(conn, page=1, root=None, changes=False):
    roots, scope = scan_scope(conn, cfg.SCAN_TARGETS)
    run = conn.execute("SELECT * FROM space_runs WHERE roots=? AND state IN ('completed','partial') ORDER BY id DESC LIMIT 1", (json.dumps(roots),)).fetchone()
    latest_attempt = dict(run) if run and run['state'] == 'partial' else None
    if latest_attempt:
        complete = conn.execute("SELECT * FROM space_runs WHERE roots=? AND state='completed' ORDER BY id DESC LIMIT 1", (json.dumps(roots),)).fetchone()
        if complete:
            run = complete
    disks = []
    devices = set()
    for path in roots:
        try:
            device = os.stat(path).st_dev
            if device in devices:
                continue
            usage = shutil.disk_usage(path)
            devices.add(device)
            disks.append({'path': path, 'free_bytes': usage.free, 'total_bytes': usage.total})
        except OSError:
            continue
    if not run:
        return {'run': None, 'folders': [], 'files': [], 'total': 0, 'page': 1, 'pages': 1, 'disks': disks}
    run = dict(run)
    run['reference_stale'] = run['scope'] != scope
    if run['reference_stale']:
        run['baseline_id'] = None
        run['new_large'] = run['modified_large'] = run['new_groups'] = 0
    args = [run['id']]
    where = 'run_id=?'
    if root:
        where += ' AND root=?'
        args.append(os.path.abspath(root))
    if changes:
        collation = 'NOCASE' if os.name == 'nt' else 'BINARY'
        where += f""" AND (change IS NOT NULL OR path COLLATE {collation} IN
            (SELECT d.real_path FROM duplicates d JOIN space_groups g ON g.file_hash=d.file_hash AND g.run_id=?
             WHERE NOT EXISTS (SELECT 1 FROM space_groups p WHERE p.run_id=? AND p.file_hash=g.file_hash)))"""
        args.extend((run['id'], run['baseline_id'] or -1))
        if not run['baseline_id']:
            where += ' AND 0'
    count = conn.execute('SELECT COUNT(*) FROM space_files WHERE '+where, args).fetchone()[0]
    pages = max(1, (count + 24) // 25)
    page = min(page, pages)
    files = [dict(row) for row in conn.execute('SELECT id, path, path_key, root, size_bytes, mtime_ns, change FROM space_files WHERE '+where+' ORDER BY size_bytes DESC, path LIMIT 25 OFFSET ?', [*args, (page - 1) * 25])]
    rules = ProtectionRules(conn)
    for item in files:
        item['name'] = os.path.basename(item['path'])
        access = file_access(item['path'], cfg.SCAN_TARGETS)
        item['available'] = access.state == 'available'
        item['availability_reason'] = access.reason
        item['protected'] = rules.matches(item['path']) or is_reference(conn, item['path'])
        item['action_state'] = 'trashed' if action_for(conn, item, False) else 'simulated' if action_for(conn, item, True) else None
        item.pop('path_key')
        if run['reference_stale']:
            item['change'] = None
    folders = [dict(row) for row in conn.execute('SELECT root AS path, size_bytes, file_count AS count FROM space_roots WHERE run_id=? ORDER BY size_bytes DESC', (run['id'],))]
    if not folders:
        folders = [dict(row) for row in conn.execute('SELECT root AS path, SUM(size_bytes) AS size_bytes, COUNT(*) AS count FROM space_files WHERE run_id=? GROUP BY root ORDER BY size_bytes DESC', (run['id'],))]
    indexed_roots = {item['path'] for item in folders}
    folders.extend({'path': path, 'size_bytes': 0, 'count': 0} for path in roots if path not in indexed_roots)
    rules = ProtectionRules(conn)
    for folder in folders:
        folder['protected'] = rules.matches(folder['path'], consider_contents=False)
    run['file_count'] = sum(item['count'] for item in folders)
    run['size_bytes'] = sum(item['size_bytes'] for item in folders)
    run.pop('scope')
    run.pop('roots')
    return {'run': run, 'latest_attempt': latest_attempt, 'folders': folders, 'files': files, 'total': count, 'page': page, 'pages': pages, 'disks': disks}
