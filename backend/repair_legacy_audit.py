import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime

from backend.config import cfg
from backend.init_db import get_connection


def validate_pairs(conn, pairs):
    removed = []
    fields = ('item_name', 'action', 'reason', 'size_gb', 'real_path', 'dry_run', 'moved_to_trash',
              'file_size_bytes', 'file_mtime_ns', 'file_hash', 'source_audit_id')
    old_ids = [old for old, _ in pairs]
    if len(set(old_ids)) != len(old_ids) or any(keep in old_ids or old >= keep for old, keep in pairs):
        raise ValueError('Coppie di identificativi non valide.')
    for old_id, keep_id in pairs:
        old = conn.execute('SELECT * FROM audit_logs WHERE id=?', (old_id,)).fetchone()
        if not old:
            continue
        keep = conn.execute('SELECT * FROM audit_logs WHERE id=?', (keep_id,)).fetchone()
        if not keep or any(old[field] != keep[field] for field in fields):
            raise ValueError('Le registrazioni non sono identiche.')
        if old['action'] != 'DELETE_DUPLICATE' or old['dry_run'] != 1 or old['moved_to_trash'] or old['source_audit_id'] is not None:
            raise ValueError('Sono ammesse soltanto vecchie simulazioni duplicate, mai operazioni reali.')
        if old['file_hash'] is not None or old['file_size_bytes'] is not None:
            raise ValueError('La registrazione non appartiene al vecchio formato.')
        seconds = (datetime.fromisoformat(keep['timestamp']) - datetime.fromisoformat(old['timestamp'])).total_seconds()
        if not 0 <= seconds <= 120:
            raise ValueError('Le registrazioni sono troppo distanti per questa riparazione.')
        if conn.execute('SELECT 1 FROM audit_logs WHERE source_audit_id=?', (old_id,)).fetchone() or conn.execute('SELECT 1 FROM space_actions WHERE audit_id=?', (old_id,)).fetchone():
            raise ValueError('La registrazione e utilizzata da altre operazioni.')
        removed.append(dict(old))
    return removed


def repair(conn, pairs, apply=False):
    removed = validate_pairs(conn, pairs)
    if not apply or not removed:
        return {'removed_ids': [row['id'] for row in removed], 'applied': False}
    cfg.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    path = cfg.BACKUP_DIR / ('before_legacy_audit_repair_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.db')
    with closing(sqlite3.connect(path)) as target:
        conn.backup(target)
    conn.execute('BEGIN IMMEDIATE')
    try:
        removed = validate_pairs(conn, pairs)
        for row in removed:
            conn.execute('DELETE FROM audit_logs WHERE id=?', (row['id'],))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {'removed_ids': [row['id'] for row in removed], 'applied': True, 'backup': str(path)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--pair', action='append', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    conn = get_connection()
    try:
        pairs = [tuple(map(int, pair.split(':'))) for pair in args.pair]
        if any(len(pair) != 2 for pair in pairs):
            raise ValueError('Formato atteso: --pair ID_VECCHIO:ID_DA_CONSERVARE')
        print(json.dumps(repair(conn, pairs, args.apply), indent=2))
    finally:
        conn.close()
