import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from backend.config import cfg

logger = logging.getLogger(__name__)
_backup_lock = threading.Lock()

BACKUP_DDL = """
-- Zero significa nessun limite; la scelta si salva sul singolo computer.
CREATE TABLE IF NOT EXISTS backup_policy (
    id INTEGER PRIMARY KEY CHECK(id=1), keep_last INTEGER NOT NULL
);
-- Registriamo solo le nuove copie automatiche. Le copie precedenti restano
-- fuori dalla rotazione; dimensione e data proteggono quelle modificate a mano.
CREATE TABLE IF NOT EXISTS managed_backups (
    backup_id INTEGER PRIMARY KEY REFERENCES db_backups(id),
    size_bytes INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, removed_at TEXT
);
"""


def backup_limit(conn):
    row = conn.execute('SELECT keep_last FROM backup_policy WHERE id=1').fetchone()
    return row[0] if row else 10


def prune_managed_backups(conn):
    """Mantiene le copie recenti senza coinvolgere backup esterni o preesistenti."""
    limit = backup_limit(conn)
    if not limit:
        return 0
    rows = conn.execute("""SELECT b.id,b.backup_path,m.size_bytes,m.mtime_ns FROM db_backups b
        JOIN managed_backups m ON m.backup_id=b.id WHERE m.removed_at IS NULL ORDER BY b.id DESC""").fetchall()
    root = cfg.BACKUP_DIR.resolve()
    removed = 0
    for row in rows[limit:]:
        path = Path(row['backup_path'])
        # Prima di rimuovere una copia, verifichiamo posizione e metadati registrati.
        if path.is_symlink() or path.resolve().parent != root or not path.name.startswith('system_transparency_'):
            continue
        try:
            metadata = path.stat()
            if (metadata.st_size, metadata.st_mtime_ns) != (row['size_bytes'], row['mtime_ns']):
                continue
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning('Backup non rimosso: %s', path, exc_info=True)
            continue
        conn.execute('UPDATE managed_backups SET removed_at=CURRENT_TIMESTAMP WHERE backup_id=?', (row['id'],))
        removed += 1
    return removed


def backup_summary(conn):
    files = [path for path in cfg.BACKUP_DIR.glob('*.db') if not path.is_symlink() and path.is_file()]
    total_bytes = 0
    count = 0
    for path in files:
        try:
            total_bytes += path.stat().st_size
            count += 1
        except OSError:
            continue
    return {'keep_last': backup_limit(conn), 'count': count, 'size_bytes': total_bytes}


def create_database_backup(conn: sqlite3.Connection, reason: str) -> str | None:
    """
    Crea una copia coerente del database prima di una pulizia reale.
    In dry-run non crea backup perché nessun file viene modificato.
    """
    if cfg.DRY_RUN:
        return None

    cfg.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    safe_reason = "".join(c if c.isalnum() else "_" for c in reason).strip("_")
    backup_path = cfg.BACKUP_DIR / f"system_transparency_{timestamp}_{safe_reason}_{uuid4().hex[:8]}.db"

    with _backup_lock:
        database_path = conn.execute("PRAGMA database_list").fetchone()[2]
        source = sqlite3.connect(database_path, timeout=10)
        try:
            target = sqlite3.connect(str(backup_path))
            try:
                # Un lettore separato copia lo stato gia confermato, anche se il chiamante
                # ha una transazione di scrittura aperta. Evitiamo l'auto-blocco di SQLite.
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()

    size_mb = round(backup_path.stat().st_size / (1024 ** 2), 2)
    cursor = conn.execute("""
        INSERT INTO db_backups (reason, backup_path, db_path, size_mb)
        VALUES (?, ?, ?, ?)
    """, (reason, str(backup_path), str(cfg.DB_PATH), size_mb))
    metadata = backup_path.stat()
    conn.execute('INSERT INTO managed_backups(backup_id,size_bytes,mtime_ns) VALUES (?,?,?)',
                 (cursor.lastrowid, metadata.st_size, metadata.st_mtime_ns))
    removed = prune_managed_backups(conn)
    logger.info('Backup di sicurezza del database creato prima della pulizia reale: %s (%.2f MB). Non contiene i file personali.', backup_path, size_mb)
    if removed:
        logger.info('Conservazione backup: rimosse %s vecchie copie automatiche. Le copie precedenti o modificate a mano non vengono toccate.', removed)
    return str(backup_path)
