import os
from datetime import datetime, timezone

from fastapi import HTTPException

from backend.audit import log_action, report_action
from backend.backup import create_database_backup
from backend.config import cfg
from backend.file_snapshot import capture_file_snapshot
from backend.scanner import is_independent_copy
from backend.trash import move_to_trash
from backend.protection import ProtectionRules
from backend.duplicate_choices import is_reference
from backend.file_access import file_access
from backend.inactivity import inactive_file_metadata, file_signature, verify_file_unchanged

DECISIONS = ('DELETE', 'DELETE_DUPLICATE', 'REINSTALL', 'KEEP')


def expected_snapshot(conn, row):
    if row["file_hash"]:
        return {key: row[key] for key in ('file_hash', 'file_size_bytes', 'file_mtime_ns')}
    if row["action"] == 'DELETE_DUPLICATE':
        duplicate = conn.execute("SELECT file_hash, mtime FROM duplicates WHERE real_path = ?", (row["real_path"],)).fetchone()
        timestamp = datetime.fromisoformat(row["timestamp"]).replace(tzinfo=timezone.utc).timestamp()
        if duplicate and duplicate["mtime"] is not None and duplicate["mtime"] <= timestamp + 1:
            return {"file_hash": duplicate["file_hash"], "legacy_mtime": duplicate["mtime"]}
    return None


def annotate_simulations(conn, rows):
    if not rows:
        return []
    if len(rows) > 200:
        return [entry for offset in range(0, len(rows), 200)
                for entry in annotate_simulations(conn, rows[offset:offset + 200])]
    paths = list({row['real_path'] for row in rows})
    placeholders = ','.join('?' for _ in paths)
    latest = {row["real_path"]: row["id"] for row in conn.execute("""
        SELECT real_path, MAX(id) AS id FROM audit_logs
        WHERE action IN ('DELETE', 'DELETE_DUPLICATE', 'REINSTALL', 'KEEP')
    """ + f' AND real_path IN ({placeholders}) GROUP BY real_path', paths)}
    identifiers = [row['id'] for row in rows]
    id_placeholders = ','.join('?' for _ in identifiers)
    applied = {row["source_audit_id"]: row["id"] for row in conn.execute(f'SELECT id, source_audit_id FROM audit_logs WHERE source_audit_id IN ({id_placeholders})', identifiers)}
    result = []
    rules = ProtectionRules(conn)
    for raw in rows:
        row = dict(raw)
        row["applied_audit_id"] = applied.get(row["id"])
        row['can_restore'] = bool(not row['dry_run'] and row['moved_to_trash'] and row['action'] in ('DELETE', 'DELETE_DUPLICATE')
                                  and latest.get(row['real_path']) == row['id'] and not row['applied_audit_id'])
        row["can_apply"] = bool(row["dry_run"] and row["action"] in ('DELETE', 'DELETE_DUPLICATE')
                                and latest.get(row["real_path"]) == row["id"] and not row["applied_audit_id"]
                                and expected_snapshot(conn, row))
        if rules.matches(row['real_path'], row['item_name']) or is_reference(conn, row['real_path']):
            row['can_apply'] = False
        result.append(row)
    return result


def apply_simulation(conn, audit_id):
    if cfg.DRY_RUN:
        raise HTTPException(status_code=409, detail="Attiva la modalita reale prima di spostare il file.")
    conn.execute("BEGIN IMMEDIATE")
    try:
        previous = conn.execute("SELECT id FROM audit_logs WHERE source_audit_id = ?", (audit_id,)).fetchone()
        if previous:
            conn.rollback()
            return {"status": "already_processed", "audit_id": previous["id"], "dry_run": False}
        row = conn.execute("SELECT * FROM audit_logs WHERE id = ?", (audit_id,)).fetchone()
        if not row or not row["dry_run"] or row["action"] not in ('DELETE', 'DELETE_DUPLICATE'):
            raise HTTPException(status_code=404, detail="Simulazione non trovata.")
        latest = conn.execute("""SELECT MAX(id) FROM audit_logs WHERE real_path = ?
            AND action IN ('DELETE', 'DELETE_DUPLICATE', 'REINSTALL', 'KEEP')""", (row["real_path"],)).fetchone()[0]
        if latest != audit_id:
            raise HTTPException(status_code=409, detail="Questo elemento e gia stato gestito o ha una simulazione piu recente.")
        expected = expected_snapshot(conn, row)
        access = file_access(row['real_path'], cfg.SCAN_TARGETS)
        if access.state != 'available':
            raise HTTPException(status_code=409, detail=access.reason)
        if ProtectionRules(conn).matches(row['real_path'], row['item_name']) or is_reference(conn, row['real_path']):
            raise HTTPException(status_code=409, detail='Questo file e protetto dalle eccezioni.')
        # Le azioni dalla vista Spazio sono scelte esplicite, non proposte
        # basate sull'inattivita. Le vecchie simulazioni senza origine certa
        # seguono invece il controllo piu prudente.
        from_space = conn.execute('SELECT 1 FROM space_actions WHERE audit_id=?', (audit_id,)).fetchone()
        if row['action'] == 'DELETE' and not from_space:
            try:
                inactive_file_metadata(row['real_path'])
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        actual = capture_file_snapshot(row["real_path"])
        if not expected or not actual:
            raise HTTPException(status_code=409, detail="File non disponibile o dati insufficienti. Ripeti la scansione e la simulazione.")
        if (actual["file_hash"] != expected["file_hash"]
                or expected.get("file_size_bytes") is not None and actual["file_size_bytes"] != expected["file_size_bytes"]
                or expected.get("file_mtime_ns") is not None and actual["file_mtime_ns"] != expected["file_mtime_ns"]
                or expected.get("legacy_mtime") is not None and abs(os.path.getmtime(row["real_path"]) - expected["legacy_mtime"]) > 0.001):
            raise HTTPException(status_code=409, detail="Il file e cambiato dopo la simulazione. Ripeti la scansione.")
        if row["action"] == 'DELETE_DUPLICATE':
            copies = conn.execute("SELECT real_path FROM duplicates WHERE file_hash = ? AND real_path != ?",
                                  (actual["file_hash"], row["real_path"])).fetchall()
            if not any(is_independent_copy(copy["real_path"], row["real_path"], actual["file_hash"]) for copy in copies):
                raise HTTPException(status_code=409, detail="Nessun'altra copia identica presente sul disco. Il file viene conservato.")
        try:
            signature = file_signature(row['real_path'])
            if (signature[2], signature[3]) != (actual['file_size_bytes'], actual['file_mtime_ns']):
                raise ValueError('Il file e cambiato durante il controllo.')
            create_database_backup(conn, "apply_simulation")
            verify_file_unchanged(row['real_path'], signature)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not move_to_trash(row["real_path"]):
            raise HTTPException(status_code=500, detail="Impossibile spostare il file nel cestino.")
        conn.execute("UPDATE duplicates SET status = 'DELETED' WHERE real_path = ?", (row["real_path"],))
        conn.execute("UPDATE notifications SET user_action = 'DELETE' WHERE item_id IN (SELECT id FROM items WHERE real_path = ?) AND user_action IS NULL", (row["real_path"],))
        conn.execute("UPDATE items SET status = 'DELETED' WHERE real_path = ?", (row["real_path"],))
        log_action(conn, row["item_name"], row["action"], "Spostato nel cestino dalla simulazione", actual["file_size_bytes"] / 1024 ** 3,
                   row["real_path"], moved_to_trash=1, source_audit_id=audit_id, snapshot=actual)
        conn.commit()
        report_action(row['action'], row['real_path'], dry_run=False)
        return {"status": "ok", "dry_run": False}
    except Exception:
        conn.rollback()
        raise
