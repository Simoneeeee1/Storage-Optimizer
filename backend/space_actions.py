import os
import stat

from fastapi import HTTPException
from backend.audit import log_action, report_action
from backend.backup import create_database_backup
from backend.config import cfg
from backend.duplicate_choices import is_reference
from backend.file_snapshot import capture_file_snapshot
from backend.protection import ProtectionRules
from backend.trash import move_to_trash
from backend.space_state import action_for
from backend.file_access import file_access


def allowed_path(path):
    actual = os.path.normcase(os.path.realpath(path))
    for target in cfg.SCAN_TARGETS:
        root = os.path.normcase(os.path.realpath(target))
        try:
            if actual != root and os.path.commonpath([actual, root]) == root:
                return True
        except ValueError:
            continue
    return False


def trash_space_file(conn, record_id, confirm_real=False):
    if not cfg.DRY_RUN and not confirm_real:
        raise HTTPException(status_code=422, detail='Conferma lo spostamento reale.')
    conn.execute('BEGIN IMMEDIATE')
    try:
        row = conn.execute("""SELECT f.* FROM space_files f JOIN space_runs r ON r.id=f.run_id
            WHERE f.id=? AND r.state IN ('completed','partial')""", (record_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='Risultato non disponibile. Aggiorna la vista.')
        if not allowed_path(row['path']):
            raise HTTPException(status_code=409, detail='File fuori dalle cartelle configurate.')
        if ProtectionRules(conn).matches(row['path']) or is_reference(conn, row['path']):
            raise HTTPException(status_code=409, detail='File protetto o scelto come copia da conservare.')
        previous = action_for(conn, row, cfg.DRY_RUN)
        if previous:
            conn.rollback()
            return {'status': 'already_processed', 'dry_run': cfg.DRY_RUN}
        access = file_access(row['path'], cfg.SCAN_TARGETS)
        if access.state != 'available':
            raise HTTPException(status_code=409, detail=access.reason)
        try:
            before = os.stat(row['path'], follow_symlinks=False)
        except OSError as exc:
            raise HTTPException(status_code=404, detail='File non disponibile. Ripeti la scansione.') from exc
        if not stat.S_ISREG(before.st_mode) or os.path.islink(row['path']):
            raise HTTPException(status_code=409, detail='Sono ammessi soltanto file singoli, non cartelle o collegamenti.')
        if (before.st_size, before.st_mtime_ns) != (row['size_bytes'], row['mtime_ns']):
            raise HTTPException(status_code=409, detail='Il file e cambiato dalla misurazione. Ripeti la scansione.')
        snapshot = capture_file_snapshot(row['path'])
        if not snapshot or (snapshot['file_size_bytes'], snapshot['file_mtime_ns']) != (row['size_bytes'], row['mtime_ns']):
            raise HTTPException(status_code=409, detail='File modificato o non leggibile. Nessuna operazione eseguita.')
        if not cfg.DRY_RUN:
            create_database_backup(conn, 'space_file_trash')
            after = os.stat(row['path'], follow_symlinks=False)
            if not stat.S_ISREG(after.st_mode) or os.path.islink(row['path']) or (before.st_size, before.st_mtime_ns, before.st_ino, before.st_dev) != (after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev) or not allowed_path(row['path']):
                raise HTTPException(status_code=409, detail='Il file e cambiato durante la conferma.')
            if not move_to_trash(row['path']):
                raise HTTPException(status_code=503, detail='Spostamento nel cestino non riuscito.')
            conn.execute("UPDATE duplicates SET status='DELETED' WHERE real_path=?", (row['path'],))
            conn.execute("UPDATE notifications SET user_action='DELETE' WHERE user_action IS NULL AND item_id IN (SELECT id FROM items WHERE real_path=?)", (row['path'],))
            conn.execute("UPDATE items SET status='DELETED' WHERE real_path=?", (row['path'],))
        source = action_for(conn, row, True) if not cfg.DRY_RUN else None
        log_action(conn, os.path.basename(row['path']), 'DELETE',
                   'Simulazione cestino dalla vista Spazio' if cfg.DRY_RUN else 'Spostato nel cestino dalla vista Spazio',
                   row['size_bytes'] / 1024 ** 3, row['path'], moved_to_trash=int(not cfg.DRY_RUN),
                   source_audit_id=source, snapshot=snapshot)
        audit_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute('''INSERT INTO space_actions(path_key,size_bytes,mtime_ns,dry_run,audit_id) VALUES (?,?,?,?,?)
            ON CONFLICT(path_key,size_bytes,mtime_ns,dry_run) DO UPDATE SET audit_id=excluded.audit_id''',
                     (row['path_key'], row['size_bytes'], row['mtime_ns'], int(cfg.DRY_RUN), audit_id))
        conn.commit()
        report_action('DELETE', row['path'])
        return {'status': 'ok', 'dry_run': cfg.DRY_RUN}
    except Exception:
        conn.rollback()
        raise
