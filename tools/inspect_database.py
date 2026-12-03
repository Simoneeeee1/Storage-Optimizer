"""Controllo manuale del DB in sola lettura: non avvia scansioni o pulizie."""
import json
import sqlite3

from backend.config import cfg


def inspect():
    connection = sqlite3.connect(cfg.DB_PATH.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        queries = {
            'lookup_percorso': ('SELECT * FROM items WHERE real_path=?', ('example',)),
            'lookup_duplicati': ('SELECT * FROM duplicates WHERE file_hash=?', ('example',)),
            'cronologia': ('SELECT * FROM audit_logs ORDER BY timestamp DESC,id DESC LIMIT 25', ()),
            'statistiche': ("SELECT * FROM audit_logs WHERE dry_run=0 AND timestamp>=?", ('2026-01-01',)),
            'file_grandi': ('SELECT path,size_bytes FROM space_files WHERE run_id=? ORDER BY size_bytes DESC LIMIT 25', (1,)),
        }
        return {
            'schema': connection.execute('PRAGMA user_version').fetchone()[0],
            'integrity': connection.execute('PRAGMA integrity_check').fetchone()[0],
            'foreign_key_errors': connection.execute('PRAGMA foreign_key_check').fetchall(),
            'size_bytes': cfg.DB_PATH.stat().st_size,
            'counts': {table: connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                       for table in ('items', 'duplicates', 'audit_logs', 'space_runs', 'space_files', 'managed_backups')},
            'indexes': [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL ORDER BY name")],
            'query_plans': {name: [row[3] for row in connection.execute('EXPLAIN QUERY PLAN ' + sql, params)]
                            for name, (sql, params) in queries.items()},
        }
    finally:
        connection.close()


if __name__ == '__main__':
    print(json.dumps(inspect(), indent=2))
