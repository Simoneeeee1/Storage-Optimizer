import logging
import os

from backend.audit import log_action, report_action
from backend.backup import create_database_backup
from backend.config import cfg
from backend.init_db import get_connection
from backend.trash import move_to_trash, normalize
from backend.runtime import serialized_background_operation
from backend.protection import ProtectionRules
from backend.duplicate_choices import is_reference
from backend.file_access import file_access
from backend.inactivity import prepare_inactive_file, verify_file_unchanged

logger = logging.getLogger(__name__)


@serialized_background_operation
def process_expired_notifications() -> None:
    """
    Elabora le notifiche scadute senza azione utente.
    Di default non elimina automaticamente: serve opt-in da config.
    """
    if not cfg.AUTO_DELETE_EXPIRED:
        logger.debug('Pulizia automatica disattivata: le proposte scadute restano da valutare.')
        return

    conn = get_connection()
    try:
        expired = conn.execute("""
            SELECT n.id AS notif_id, n.item_id, i.name, i.size_gb, i.real_path
            FROM notifications n
            JOIN items i ON i.id = n.item_id
            WHERE n.user_action IS NULL
              AND n.expires_at <= datetime('now')
              AND i.status = 'ACTIVE'
        """).fetchall()

        backup_created = False
        completed = []
        rules = ProtectionRules(conn)

        for row in expired:
            if file_access(row['real_path'], cfg.SCAN_TARGETS).state != 'available':
                continue
            if rules.matches(row['real_path'], row['name']) or is_reference(conn, row['real_path']):
                continue
            sent_to_trash = False
            success = True
            try:
                snapshot, signature = prepare_inactive_file(row['real_path'])
            except ValueError as exc:
                logger.info('Proposta scaduta non eseguita: %s. Percorso: %s', exc, row['real_path'])
                continue

            if cfg.DRY_RUN:
                logger.debug('Preparo la simulazione della policy per %s.', row['real_path'])
            else:
                real_path = normalize(row["real_path"])
                if not os.path.exists(real_path):
                    continue
                else:
                    if not backup_created:
                        create_database_backup(conn, "expired_notifications_cleanup")
                        backup_created = True
                    try:
                        verify_file_unchanged(real_path, signature)
                    except ValueError as exc:
                        logger.warning('Spostamento annullato: %s. Percorso: %s', exc, real_path)
                        continue
                    success = move_to_trash(real_path)
                    sent_to_trash = success

            if success:
                conn.execute(
                    "UPDATE notifications SET user_action = 'DELETE' WHERE id = ?",
                    (row["notif_id"],)
                )
                log_action(
                    conn,
                    item_name=row["name"],
                    action="DELETE",
                    reason="Eliminato automaticamente per policy (notifica scaduta)",
                    size_gb=row["size_gb"],
                    real_path=row["real_path"],
                    moved_to_trash=1 if sent_to_trash else 0,
                    snapshot=snapshot,
                )
                completed.append(row['real_path'])

        if expired:
            conn.commit()
            for path in completed:
                report_action('DELETE', path)
            logger.info('Controllo proposte scadute: %s esaminate, %s operazioni registrate, %s non eseguite per protezioni o file non disponibili.',
                        len(expired), len(completed), len(expired) - len(completed))

    except Exception as e:
        logger.error(f"Errore scheduler: {e}")
        conn.rollback()
    finally:
        conn.close()
