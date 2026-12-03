import logging
import sqlite3

from backend.config import cfg
from backend.file_snapshot import capture_file_snapshot

logger = logging.getLogger(__name__)


def log_action(
    conn: sqlite3.Connection,
    item_name: str,
    action: str,
    reason: str,
    size_gb: float,
    real_path: str,
    moved_to_trash: int = 0,
    source_audit_id: int | None = None,
    snapshot: dict | None = None,
    dry_run: bool | None = None,
) -> None:
    """
    Scrive un'azione nell'audit log.
    moved_to_trash=1 solo quando il sistema ha spostato il file nel cestino.
    """
    effective_dry_run = cfg.DRY_RUN if dry_run is None else dry_run
    if snapshot is None and effective_dry_run and action in ('DELETE', 'DELETE_DUPLICATE'):
        snapshot = capture_file_snapshot(real_path)
    snapshot = snapshot or {}
    if snapshot.get("file_size_bytes") is not None:
        size_gb = snapshot["file_size_bytes"] / 1024 ** 3
    conn.execute("""
        INSERT INTO audit_logs
            (item_name, action, reason, size_gb, real_path, dry_run, moved_to_trash,
             file_size_bytes, file_mtime_ns, file_hash, source_audit_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        item_name,
        action,
        reason,
        size_gb,
        real_path,
        1 if effective_dry_run else 0,
        moved_to_trash,
        snapshot.get("file_size_bytes"), snapshot.get("file_mtime_ns"), snapshot.get("file_hash"), source_audit_id,
    ))

    # L'INSERT e ancora nella transazione: il messaggio di conferma viene
    # emesso dal chiamante solo dopo il commit, non prima.
    logger.debug('Evento preparato per lo storico: %s | %s | %s', action, real_path, reason)


def report_action(action, real_path, dry_run=None):
    """Descrive una decisione gia salvata, senza esporre i codici interni del DB."""
    simulated = cfg.DRY_RUN if dry_run is None else dry_run
    if action == 'REINSTALL':
        message = 'Ripristino reale registrato: file riportato nella posizione originale'
    elif action == 'KEEP':
        message = 'Scelta salvata: file mantenuto e aggiunto alle protezioni'
    elif simulated:
        message = 'Simulazione registrata: nessun file spostato nel cestino'
    else:
        message = 'Operazione reale registrata: file spostato nel cestino'
    logger.info('%s. Percorso: %s', message, real_path)
