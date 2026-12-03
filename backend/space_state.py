import os


def current_action(conn, row, audit_id):
    collation = 'NOCASE' if os.name == 'nt' else 'BINARY'
    restored = conn.execute(f"""SELECT 1 FROM audit_logs WHERE real_path=? COLLATE {collation}
        AND id>? AND action='REINSTALL'""", (row['path'], audit_id)).fetchone()
    return None if restored else audit_id


def action_for(conn, row, dry_run):
    previous = conn.execute("""SELECT audit_id FROM space_actions
        WHERE path_key=? AND size_bytes=? AND mtime_ns=? AND dry_run=?""",
        (row['path_key'], row['size_bytes'], row['mtime_ns'], int(dry_run))).fetchone()
    if previous:
        return current_action(conn, row, previous['audit_id'])
    if not dry_run:
        applied = conn.execute("""SELECT a.id FROM space_actions s JOIN audit_logs a ON a.source_audit_id=s.audit_id
            WHERE s.path_key=? AND s.size_bytes=? AND s.mtime_ns=? AND s.dry_run=1 AND a.dry_run=0""",
            (row['path_key'], row['size_bytes'], row['mtime_ns'])).fetchone()
        if applied:
            return current_action(conn, row, applied['id'])
    return None
