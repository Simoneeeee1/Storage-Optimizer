"""File vuoti (0 byte) e cartelle vuote nelle cartelle analizzate.

Non liberano spazio, ma fanno ordine. Vengono solo proposti: l'utente decide
se spostarli nel cestino o tenerli (in quel caso diventano un'eccezione).
"""
import logging
import os
import stat

from fastapi import HTTPException

from backend.config import cfg
from backend.file_access import online_only
from backend.protection import ProtectionRules
from backend.scan_control import check_cancelled
from backend.scan_settings import is_folder_link
from backend.trash import move_to_trash

logger = logging.getLogger(__name__)

EMPTY_DDL = """
-- Risultato dell'ultima ricerca: viene ricostruito a ogni scansione.
CREATE TABLE IF NOT EXISTS empty_items (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL,
    path_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK(kind IN ('FILE', 'FOLDER')),
    found_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

# File vuoti che servono comunque ai programmi: non vanno proposti.
NEEDED_EMPTY_NAMES = frozenset({'__init__.py', 'py.typed', 'lock', '.keep', '.gitkeep', 'nomedia', '.nomedia',
                                'desktop.ini', 'thumbs.db', '.ds_store'})
NEEDED_EMPTY_SUFFIXES = ('.lock', '.lck', '.pid')
# Nascosti o di sistema su Windows (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM).
_HIDDEN_OR_SYSTEM = 0x2 | 0x4
_MAX_DEPTH = 40


def _key(path):
    return os.path.normcase(os.path.abspath(path))


def _hidden_or_system(info):
    return bool(getattr(info, 'st_file_attributes', 0) & _HIDDEN_OR_SYSTEM)


def _special_place(path):
    """Cartelle che Windows o l'utente si aspettano di trovare anche se vuote.

    Le cartelle direttamente dentro la cartella utente (Contatti, Ricerche,
    Giochi salvati...) o dentro la radice di un disco non vengono mai proposte.
    """
    parent = os.path.dirname(os.path.abspath(path))
    home = os.path.expanduser('~')
    return _key(parent) == _key(home) or os.path.dirname(parent) == parent


def empty_file(path, info=None):
    try:
        info = info or os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    name = os.path.basename(path).casefold()
    return (stat.S_ISREG(info.st_mode) and info.st_size == 0 and not online_only(info)
            and not _hidden_or_system(info) and name not in NEEDED_EMPTY_NAMES
            and not name.endswith(NEEDED_EMPTY_SUFFIXES))


def empty_folder(path, should_cancel=None, depth=0):
    """Vera solo se la cartella non contiene nulla, o solo altre cartelle vuote.

    Qualsiasi file, anche nascosto (desktop.ini, .DS_Store), o un collegamento
    la rende non vuota. Nel dubbio (permessi, errori) la consideriamo piena.
    """
    if depth > _MAX_DEPTH:
        return False
    try:
        info = os.stat(path, follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode) or os.path.islink(path) or _hidden_or_system(info):
            return False
        with os.scandir(path) as entries:
            for entry in entries:
                check_cancelled(should_cancel)
                if entry.is_symlink() or is_folder_link(entry) or not entry.is_dir(follow_symlinks=False):
                    return False
                if not empty_folder(entry.path, should_cancel, depth + 1):
                    return False
    except OSError:
        return False
    return True


def _candidate_folder(path, rules, should_cancel=None):
    name = os.path.basename(path)
    return (not name.startswith('.') and not _special_place(path) and not rules.matches(path, name)
            and empty_folder(path, should_cancel))


def find_empty(conn, targets, recursive, should_cancel=None, progress=None):
    """Elenco di (percorso, 'FILE'|'FOLDER'). Le cartelle scelte non vengono mai proposte."""
    from backend.scanner import _prune_scan_dirs, normalize
    rules = ProtectionRules(conn)
    found, seen = [], set()

    def add(path, kind):
        key = _key(path)
        if key not in seen:
            seen.add(key)
            found.append((normalize(path), kind))

    def visit(root, files, dirs):
        for name in files:
            check_cancelled(should_cancel)
            if name.startswith('.'):
                continue
            path = os.path.join(root, name)
            if empty_file(path) and not rules.matches(path, name):
                add(path, 'FILE')
        for name in list(dirs):
            path = os.path.join(root, name)
            if _candidate_folder(path, rules, should_cancel):
                add(path, 'FOLDER')
                # Mostriamo solo la cartella vuota piu esterna.
                dirs.remove(name)

    for target in targets:
        check_cancelled(should_cancel)
        if not os.path.isdir(target):
            continue
        if progress:
            progress(phase='empty', current_path=target)
        if recursive:
            for root, dirs, files in os.walk(target):
                check_cancelled(should_cancel)
                _prune_scan_dirs(root, dirs)
                visit(root, files, dirs)
        else:
            try:
                files, dirs = [], []
                with os.scandir(target) as entries:
                    for entry in entries:
                        if entry.is_dir(follow_symlinks=False):
                            dirs.append(entry.name)
                        else:
                            files.append(entry.name)
                _prune_scan_dirs(target, dirs)
                visit(target, files, dirs)
            except OSError as exc:
                logger.warning('Impossibile leggere la cartella %s: %s', target, exc)
    return found


def collect_empty(conn, targets, recursive, should_cancel=None, progress=None):
    found = find_empty(conn, targets, recursive, should_cancel, progress)
    conn.execute('DELETE FROM empty_items')
    conn.executemany('INSERT OR IGNORE INTO empty_items(path, path_key, kind) VALUES (?, ?, ?)',
                     [(path, _key(path), kind) for path, kind in found])
    conn.commit()
    folders = sum(1 for _, kind in found if kind == 'FOLDER')
    logger.info('Elementi vuoti trovati: %s file e %s cartelle. Nessun elemento spostato.', len(found) - folders, folders)
    return len(found)


def list_empty(conn):
    rows = conn.execute('SELECT id, path, kind, found_at FROM empty_items ORDER BY kind DESC, path').fetchall()
    return [{**dict(row), 'name': os.path.basename(row['path']) or row['path']} for row in rows]


def _row(conn, record_id):
    row = conn.execute('SELECT * FROM empty_items WHERE id=?', (record_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail='Elemento non piu in elenco. Aggiorna la vista.')
    return row


def _inside_targets(path):
    actual = _key(os.path.realpath(path))
    for target in cfg.SCAN_TARGETS:
        root = _key(os.path.realpath(target))
        try:
            if actual != root and os.path.commonpath([actual, root]) == root:
                return True
        except ValueError:
            continue
    return False


def _still_empty(row):
    if row['kind'] == 'FILE':
        return empty_file(row['path']) and not os.path.islink(row['path'])
    return empty_folder(row['path'])


def trash_empty(conn, record_id, confirm_real=False):
    # Import qui: audit -> scanner -> init_db importa questo modulo per lo schema.
    from backend.audit import log_action, report_action
    if not cfg.DRY_RUN and not confirm_real:
        raise HTTPException(status_code=422, detail='Conferma lo spostamento reale.')
    row = _row(conn, record_id)
    path = row['path']
    if not _inside_targets(path) or _special_place(path):
        raise HTTPException(status_code=409, detail='Elemento fuori dalle cartelle configurate.')
    if ProtectionRules(conn).matches(path):
        raise HTTPException(status_code=409, detail='Elemento protetto: non viene spostato.')
    if not _still_empty(row):
        conn.execute('DELETE FROM empty_items WHERE id=?', (record_id,))
        conn.commit()
        raise HTTPException(status_code=409, detail='Non e piu vuoto: nessuna operazione eseguita.')
    what = 'Cartella vuota' if row['kind'] == 'FOLDER' else 'File vuoto'
    if not cfg.DRY_RUN:
        # Ultimo controllo subito prima dello spostamento.
        if not _still_empty(row) or not move_to_trash(path):
            raise HTTPException(status_code=503, detail='Spostamento nel cestino non riuscito.')
    # Azione DELETE come le altre, senza impronta: dalla Cronologia non si
    # "applica" una simulazione su un elemento vuoto, si ripete dalla scheda.
    log_action(conn, os.path.basename(path) or path, 'DELETE',
               f'{what}: simulazione cestino' if cfg.DRY_RUN else f'{what}: spostamento nel cestino',
               0.0, path, moved_to_trash=int(not cfg.DRY_RUN), snapshot={})
    conn.execute('DELETE FROM empty_items WHERE id=?', (record_id,))
    conn.commit()
    report_action('DELETE', path)
    return {'status': 'ok', 'dry_run': cfg.DRY_RUN}


def keep_empty(conn, record_id):
    row = _row(conn, record_id)
    path = row['path']
    collation = 'NOCASE' if os.name == 'nt' else 'BINARY'
    if not conn.execute(f'SELECT 1 FROM exceptions WHERE real_path=? COLLATE {collation}', (path,)).fetchone():
        conn.execute('INSERT INTO exceptions(name, type, real_path, label) VALUES (?, ?, ?, ?)',
                     (path, row['kind'], path, os.path.basename(path) or path))
    conn.execute('DELETE FROM empty_items WHERE id=?', (record_id,))
    conn.commit()
    return {'status': 'ok'}
