import os
import platform
import sqlite3
import logging
import threading
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date
from typing import Literal

from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from pydantic import BaseModel, Field, StrictBool

from backend.audit import log_action, report_action
from backend.backup import create_database_backup, backup_summary
from backend.config import cfg
from backend.init_db import get_connection, init_db
from backend.policies import process_expired_notifications
from backend.scanner import scan, reconcile_duplicate_actions, is_independent_copy
from backend.scan_settings import normalize_folders, save_settings, normalize_folder_path, folder_problem, is_folder_link
from backend.trash import move_to_trash, normalize, restore_from_trash, trash_usage
from backend.sync_folders import sync_report
from backend.runtime import serialized_file_operation, file_operation_lock, configure_logging
from backend.simulations import annotate_simulations, apply_simulation
from backend.audit_queries import audit_page, real_statistics
from backend.scan_control import ScanCancelled
from backend.reveal import reveal_path
from backend.space import space_report, normalized as normalized_space_path
from backend.protection import ProtectionRules
from backend.daily_schedule import claim_daily, finish_daily, seed_existing_scan
from backend.duplicate_choices import is_reference
from backend.space_actions import trash_space_file
from backend.empty_items import list_empty, trash_empty, keep_empty
from backend.picker import choose_path
from backend.file_snapshot import capture_file_snapshot
from backend.file_access import file_access, readable_directory
from backend.local_security import LocalRequestGuard
from backend.inactivity import inactive_file_metadata, prepare_inactive_file, verify_file_unchanged


# Logging 

logger = logging.getLogger(__name__)


# Stato scan (thread-safe) 
#
# _scan_lock protegge il flag _scan_running da race condition:
# senza lock, due richieste simultanee a /api/scan/trigger possono
# leggere False entrambe prima che una imposti True, avviando due scan.

_scan_lock    = threading.Lock()
_scan_running = False
_scan_cancel = threading.Event()
_scan_progress = {"phase": "idle", "scanned": 0, "found": 0, "current_path": "", "error": None}


def _update_scan_progress(**values):
    with _scan_lock:
        _scan_progress.update(values)


# Scheduler 

scheduler = BackgroundScheduler(timezone=cfg.SCAN_TIMEZONE)


def configure_jobs():
    # Trigger espliciti: i nomi ('cron', 'interval') passano dai metadati del pacchetto,
    # che nell'app per utenti non ci sono.
    scheduler.add_job(_maybe_daily_scan, CronTrigger(hour=1, minute=0, timezone=cfg.SCAN_TIMEZONE), id='daily_scan', replace_existing=True,
                      coalesce=True, max_instances=1, misfire_grace_time=3600)
    scheduler.add_job(process_expired_notifications, IntervalTrigger(minutes=15), id='expired_notifications', replace_existing=True)
    scheduler.add_job(_maybe_daily_scan, IntervalTrigger(minutes=1), id='daily_recovery', replace_existing=True, coalesce=True, max_instances=1)
    scheduler.add_job(_maybe_daily_scan, DateTrigger(), id='startup_recovery', replace_existing=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    init_db()
    conn = get_connection()
    try:
        reconcile_duplicate_actions(conn)
        conn.commit()
        seed_existing_scan(conn)
    finally:
        conn.close()
    configure_jobs()
    scheduler.start()
    logger.info('Programma pronto. Interfaccia: http://127.0.0.1:8000/')
    logger.info('Modalita: %s.', 'SIMULAZIONE: nessun file viene spostato' if cfg.DRY_RUN else 'REALE: le pulizie spostano i file nel cestino')
    logger.info('Cartelle configurate: %s. Dimensione minima: %.2f MB. Soglia di inattivita: %s giorni.',
                len(cfg.SCAN_TARGETS), cfg.MIN_SIZE_GB * 1024, cfg.FILE_THRESHOLD_DAYS)
    logger.info('Scansione automatica alle 01:00 (%s), con recupero degli appuntamenti persi all\'apertura. Il programma deve restare attivo.', cfg.SCAN_TIMEZONE)
    logger.info('Pulizia automatica delle proposte scadute: %s.', 'ATTIVA' if cfg.AUTO_DELETE_EXPIRED else 'DISATTIVATA: serve la tua conferma')
    logger.info('I messaggi sono salvati anche in %s.', cfg.LOG_DIR / 'backend.log')
    try:
        yield
    finally:
        _scan_cancel.set()
        scheduler.shutdown()
        logger.info('Programma arrestato. Scansioni automatiche sospese fino al prossimo avvio.')


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cfg.ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Anche se un sito risolve il proprio dominio verso 127.0.0.1, non deve
# poter usare il backend locale come se fosse un proprio servizio.
app.add_middleware(LocalRequestGuard)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])


# DB helper 

def get_db():
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


# Scan trigger 

def _run_scan_safe(reserved=False, scheduled_day=None) -> None:
    """
    Esegue la scansione garantendo che non ci siano run concorrenti.
    Il lock protegge il flag sia in lettura che in scrittura,
    incluso il reset finale nel blocco finally.
    """
    global _scan_running

    with _scan_lock:
        if _scan_running and not reserved:
            logger.info('Scansione gia in corso: non ne avvio una seconda.')
            return
        _scan_running = True
        if not reserved:
            _scan_cancel.clear()
        _scan_progress.update(phase="starting", scanned=0, found=0, indexed=0, current_path="", error=None)

    outcome = 'failed'
    try:
        logger.info('Scansione %s avviata su %s cartelle. Analizzo inattivita, duplicati e dimensioni; nessuna pulizia automatica in questa fase.',
                    'giornaliera' if scheduled_day else 'manuale', len(cfg.SCAN_TARGETS))
        with file_operation_lock:
            scan(progress=_update_scan_progress, should_cancel=_scan_cancel.is_set)
        outcome = 'completed'
        logger.info('Scansione terminata. Risultati aggiornati nelle sezioni Proposte, Duplicati e Spazio.')
    except ScanCancelled:
        outcome = 'cancelled'
        _update_scan_progress(phase='cancelled', current_path='', error=None)
        logger.info('Scansione interrotta su richiesta.')
    except Exception as e:
        _update_scan_progress(phase="error", error=str(e))
        logger.exception('Scansione non completata. I risultati gia confermati restano disponibili. Motivo: %s', e)
    finally:
        try:
            if scheduled_day or outcome == 'completed':
                conn = get_connection()
                try:
                    finish_daily(conn, day=scheduled_day, status=outcome)
                finally:
                    conn.close()
        except Exception:
            logger.exception('Impossibile registrare la scansione giornaliera.')
        # Reset dentro il lock: evita race condition su runtime
        # senza GIL (es. nogil CPython, PyPy STM).
        with _scan_lock:
            _scan_running = False


def _maybe_daily_scan():
    global _scan_running
    if not file_operation_lock.acquire(blocking=False):
        return
    try:
        with _scan_lock:
            if _scan_running:
                return
            conn = get_connection()
            try:
                day = claim_daily(conn)
            finally:
                conn.close()
            if not day:
                return
            _scan_running = True
            _scan_cancel.clear()
    finally:
        file_operation_lock.release()
    _run_scan_safe(reserved=True, scheduled_day=day)


@app.post("/api/scan/trigger")
def trigger_scan(background_tasks: BackgroundTasks):
    global _scan_running
    with _scan_lock:
        if _scan_running:
            return {"status": "already_running", "message": "Uno scan è già in corso."}
        _scan_running = True
        _scan_cancel.clear()
        _scan_progress.update(phase="starting", scanned=0, found=0, indexed=0, current_path="", error=None)
    background_tasks.add_task(_run_scan_safe, reserved=True)
    return {"status": "started", "message": "Scansione avviata in background."}


@app.get("/api/scan/status")
def scan_status():
    with _scan_lock:
        return {"running": _scan_running, **_scan_progress}


@app.post('/api/scan/cancel')
def cancel_scan():
    with _scan_lock:
        if not _scan_running:
            return {'status': 'already_finished'}
        _scan_cancel.set()
        _scan_progress['phase'] = 'cancelling'
    return {'status': 'cancelling'}


class BackupPolicy(BaseModel):
    keep_last: int = Field(ge=0, le=100, strict=True)


@app.get('/api/backups')
def get_backups(db: sqlite3.Connection = Depends(get_db)):
    return backup_summary(db)


@app.put('/api/backups/policy')
@serialized_file_operation
def update_backup_policy(data: BackupPolicy, db: sqlite3.Connection = Depends(get_db)):
    if 0 < data.keep_last < 3:
        raise HTTPException(status_code=422, detail='Conserva almeno 3 backup, oppure scegli Nessun limite.')
    db.execute("""INSERT INTO backup_policy(id,keep_last) VALUES (1,?)
        ON CONFLICT(id) DO UPDATE SET keep_last=excluded.keep_last""", (data.keep_last,))
    db.commit()
    return backup_summary(db)


class ScanFolders(BaseModel):
    folders: list[str] = Field(min_length=1, max_length=50)
    min_size_mb: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    recursive: StrictBool | None = None


@app.get("/api/scan/folders")
def get_scan_folders():
    with _scan_lock:
        folders = list(cfg.SCAN_TARGETS)
        minimum = cfg.MIN_SIZE_GB * 1024
    return {"folders": folders, "recursive": cfg.RECURSIVE, "min_size_mb": minimum, "dry_run": cfg.DRY_RUN,
            "folder_problems": {path: problem for path in folders if (problem := folder_problem(path))}}


@app.put("/api/scan/folders")
@serialized_file_operation
def update_scan_folders(data: ScanFolders):
    try:
        folders = normalize_folders(data.folders)
        with _scan_lock:
            if _scan_running:
                raise HTTPException(status_code=409, detail="Attendi la fine della scansione prima di cambiare cartelle.")
            minimum = cfg.MIN_SIZE_GB * 1024 if data.min_size_mb is None else data.min_size_mb
            recursive = cfg.RECURSIVE if data.recursive is None else data.recursive
            save_settings(cfg.SCAN_SETTINGS_PATH, folders, minimum, cfg.DRY_RUN, recursive)
            cfg.SCAN_TARGETS = folders
            cfg.MIN_SIZE_GB = minimum / 1024
            cfg.RECURSIVE = recursive
        return {"folders": folders, "recursive": recursive, "min_size_mb": minimum}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Impossibile accedere alle cartelle o salvare la scelta: {exc}") from exc


class ExecutionMode(BaseModel):
    dry_run: StrictBool
    confirm_real: StrictBool = False


@app.put("/api/mode")
@serialized_file_operation
def update_execution_mode(data: ExecutionMode, db: sqlite3.Connection = Depends(get_db)):
    with _scan_lock:
        if _scan_running:
            raise HTTPException(status_code=409, detail="Attendi la fine della scansione prima di cambiare modalita.")
        if cfg.DRY_RUN and not data.dry_run and not data.confirm_real:
            raise HTTPException(status_code=422, detail="Conferma l'attivazione della modalita reale.")
        try:
            db.execute("BEGIN IMMEDIATE")
            if cfg.DRY_RUN and not data.dry_run:
                # Le simulazioni nascondono i candidati, ma non hanno spostato i file.
                db.execute("""
                    UPDATE duplicates SET status = 'ACTIVE'
                    WHERE status IN ('DELETED', 'ORPHAN') AND EXISTS (
                        SELECT 1 FROM audit_logs a WHERE a.real_path = duplicates.real_path
                        AND a.action = 'DELETE_DUPLICATE' AND a.dry_run = 1
                        AND a.id = (SELECT MAX(last.id) FROM audit_logs last
                            WHERE last.real_path = duplicates.real_path
                              AND last.action IN ('DELETE', 'DELETE_DUPLICATE', 'REINSTALL'))
                    )
                """)
                db.execute("""
                    UPDATE duplicates SET status = 'ACTIVE' WHERE status = 'ORPHAN'
                    AND file_hash IN (SELECT file_hash FROM duplicates WHERE status = 'ACTIVE')
                """)
                db.execute("""
                    UPDATE notifications SET user_action = NULL
                    WHERE user_action = 'DELETE'
                    AND id = (SELECT MAX(n.id) FROM notifications n WHERE n.item_id = notifications.item_id)
                    AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.item_id = notifications.item_id AND n.user_action IS NULL)
                    AND EXISTS (
                        SELECT 1 FROM items i JOIN audit_logs a ON a.real_path = i.real_path
                        WHERE i.id = notifications.item_id AND i.status = 'DELETED'
                          AND a.action IN ('DELETE', 'DELETE_DUPLICATE') AND a.dry_run = 1
                          AND a.id = (SELECT MAX(last.id) FROM audit_logs last WHERE last.real_path = i.real_path
                              AND last.action IN ('DELETE', 'DELETE_DUPLICATE', 'REINSTALL'))
                    )
                """)
                db.execute("UPDATE items SET status = 'ACTIVE' WHERE status = 'DELETED' AND id IN (SELECT item_id FROM notifications WHERE user_action IS NULL)")
            save_settings(cfg.SCAN_SETTINGS_PATH, list(cfg.SCAN_TARGETS), cfg.MIN_SIZE_GB * 1024, data.dry_run, cfg.RECURSIVE)
            db.commit()
            cfg.DRY_RUN = data.dry_run
        except Exception as exc:
            db.rollback()
            raise HTTPException(status_code=500, detail="Impossibile salvare la modalita.") from exc
    return {"dry_run": cfg.DRY_RUN}


@app.get("/api/scan/folders/browse")
def browse_scan_folders(path: str | None = None):
    current = normalize_folder_path(path or "~")
    if not os.path.isabs(current):
        raise HTTPException(status_code=422, detail="Specifica il percorso completo della cartella.")
    try:
        folders = []
        with os.scandir(current) as entries:
            for entry in entries:
                try:
                    if not entry.name.startswith(".") and not is_folder_link(entry) and entry.is_dir(follow_symlinks=False):
                        folders.append({"name": entry.name, "path": entry.path})
                except OSError:
                    logger.debug("Voce non leggibile, salto: %s", entry.path)
        folders.sort(key=lambda entry: entry["name"].casefold())
        parent = os.path.dirname(current)
        return {"path": current, "parent": parent if parent != current else None, "folders": folders}
    except PermissionError as exc:
        logger.warning("Accesso negato durante la scelta cartelle: %s", current)
        raise HTTPException(status_code=403, detail=f"Accesso negato da Windows: {current}. Scegli una cartella leggibile.") from exc
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise HTTPException(status_code=422, detail=f"Cartella non trovata: {current}") from exc
    except OSError as exc:
        logger.warning("Cartella non disponibile: %s (%s)", current, exc)
        raise HTTPException(status_code=400, detail=f"Cartella non disponibile: {current}") from exc


# API: notifiche 

def within_scan_targets(path: str) -> bool:
    normalized = os.path.normcase(os.path.abspath(path))
    for target in cfg.SCAN_TARGETS:
        root = os.path.normcase(os.path.abspath(target))
        if os.path.dirname(normalized) == root:
            return True
        if cfg.RECURSIVE:
            try:
                if normalized != root and os.path.commonpath([normalized, root]) == root:
                    return True
            except ValueError:
                pass
    return False

@app.post('/api/reveal/{kind}/{record_id}')
def reveal_result(kind: Literal['duplicate', 'notification', 'space', 'empty'], record_id: int, request: Request,
                  db: sqlite3.Connection = Depends(get_db)):
    if request.headers.get('origin') not in cfg.ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Apri la cartella dall'interfaccia locale.")
    if kind == 'duplicate':
        row = db.execute('SELECT real_path FROM duplicates WHERE id = ?', (record_id,)).fetchone()
    elif kind == 'empty':
        row = db.execute('SELECT path AS real_path FROM empty_items WHERE id = ?', (record_id,)).fetchone()
    elif kind == 'space':
        row = db.execute("SELECT f.path AS real_path FROM space_files f JOIN space_runs r ON r.id=f.run_id WHERE f.id=? AND r.state IN ('completed','partial')", (record_id,)).fetchone()
    else:
        row = db.execute('SELECT i.real_path FROM notifications n JOIN items i ON i.id = n.item_id WHERE n.id = ?',
                         (record_id,)).fetchone()
    allowed = False
    if row and row['real_path']:
        if kind == 'space':
            for target in cfg.SCAN_TARGETS:
                try:
                    root = normalized_space_path(os.path.realpath(target))
                    path = normalized_space_path(os.path.realpath(row['real_path']))
                    if path != root and os.path.commonpath([path, root]) == root:
                        allowed = True
                        break
                except ValueError:
                    continue
        else:
            allowed = within_scan_targets(row['real_path'])
    if not allowed:
        raise HTTPException(status_code=404, detail='Risultato non disponibile nelle cartelle configurate.')
    path = os.path.abspath(row['real_path'])
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail='Il file non esiste piu. Ripeti la scansione.')
    try:
        reveal_path(path)
    except OSError as exc:
        logger.warning('Impossibile aprire la cartella: %s', exc)
        raise HTTPException(status_code=503, detail='Impossibile aprire il gestore dei file.') from exc
    return {'status': 'opened'}


@app.get("/api/notifications")
def get_notifications(db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute("""
        SELECT
            n.id,
            i.name,
            i.type,
            i.size_gb,
            i.real_path,
            i.last_used,
            MAX(0, CAST(
                (strftime('%s', n.expires_at) - strftime('%s', 'now')) / 3600
            AS INTEGER)) || 'h' AS remaining_time
        FROM notifications n
        JOIN items i ON i.id = n.item_id
        WHERE n.user_action IS NULL
          AND i.status = 'ACTIVE'
          AND i.type = 'FILE'
    """).fetchall()
    rules = ProtectionRules(db)
    result = []
    for row in rows:
        if not within_scan_targets(row['real_path']) or rules.matches(row['real_path'], row['name']) or is_reference(db, row['real_path']):
            continue
        try:
            inactive_file_metadata(row['real_path'])
        except ValueError:
            continue
        result.append(dict(row))
    return result


@app.post("/api/delete/{notification_id}")
@serialized_file_operation
def delete_item(notification_id: int, db: sqlite3.Connection = Depends(get_db), dry_run: bool | None = None):
    if dry_run is not None and dry_run != cfg.DRY_RUN:
        raise HTTPException(status_code=409, detail="La modalita e cambiata. Aggiorna la pagina prima di riprovare.")
    # BEGIN IMMEDIATE: blocca altri writer fin dalla SELECT,
    # evitando una doppia decisione sulla stessa notifica.
    db.execute("BEGIN IMMEDIATE")
    try:
        notif = db.execute("""
            SELECT n.id, n.item_id, i.name, i.size_gb, i.real_path
            FROM notifications n
            JOIN items i ON i.id = n.item_id
            WHERE n.id = ? AND n.user_action IS NULL AND i.status = 'ACTIVE'
        """, (notification_id,)).fetchone()

        if not notif:
            db.execute("ROLLBACK")
            raise HTTPException(status_code=404, detail="Notifica non trovata")

        real_path     = normalize(notif["real_path"])
        if ProtectionRules(db).matches(real_path, notif['name']) or is_reference(db, real_path):
            db.rollback()
            raise HTTPException(status_code=409, detail='Questo elemento e protetto dalle eccezioni.')
        sent_to_trash = False
        snapshot = None
        access = file_access(real_path, cfg.SCAN_TARGETS)
        if access.state != 'available':
            db.rollback()
            raise HTTPException(status_code=409, detail=access.reason)

        try:
            inactive_file_metadata(real_path)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        if cfg.DRY_RUN:
            logger.debug('Preparazione della simulazione cestino: %s', real_path)
        else:
            if not os.path.exists(real_path):
                raise HTTPException(status_code=409, detail='Percorso non piu disponibile. Nessuna operazione eseguita.')
            else:
                try:
                    snapshot, signature = prepare_inactive_file(real_path)
                    create_database_backup(db, "manual_delete")
                    verify_file_unchanged(real_path, signature)
                except ValueError as exc:
                    raise HTTPException(status_code=409, detail=str(exc)) from exc
                if not move_to_trash(real_path):
                    db.execute("ROLLBACK")
                    raise HTTPException(
                        status_code=500,
                        detail="Errore durante l'eliminazione dal disco"
                    )
                sent_to_trash = True

        # Il trigger trg_notify_delete aggiorna items.status automaticamente
        db.execute(
            "UPDATE notifications SET user_action = 'DELETE' WHERE id = ?",
            (notification_id,)
        )
        db.execute("UPDATE duplicates SET status = 'DELETED' WHERE real_path = ? AND status = 'ACTIVE'", (real_path,))
        log_action(
            db,
            item_name=notif["name"],
            action="DELETE",
            reason="Simulazione cestino: nessun file spostato" if cfg.DRY_RUN else "Spostato nel cestino dall'utente",
            size_gb=notif["size_gb"],
            real_path=real_path,
            moved_to_trash=1 if sent_to_trash else 0,
            snapshot=snapshot,
        )
        db.execute("COMMIT")
        report_action('DELETE', real_path)
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.execute("ROLLBACK")
        raise HTTPException(status_code=500, detail=str(e)) from e

    return {"status": "ok", "dry_run": cfg.DRY_RUN}


@app.post("/api/keep/{notification_id}")
@serialized_file_operation
def keep_item(notification_id: int, db: sqlite3.Connection = Depends(get_db)):
    # BEGIN IMMEDIATE: stessa protezione TOCTOU di delete_item.
    db.execute("BEGIN IMMEDIATE")
    try:
        notif = db.execute("""
            SELECT n.id, n.item_id, i.name, i.size_gb, i.real_path
            FROM notifications n
            JOIN items i ON i.id = n.item_id
            WHERE n.id = ? AND n.user_action IS NULL AND i.status = 'ACTIVE'
        """, (notification_id,)).fetchone()

        if not notif:
            db.execute("ROLLBACK")
            raise HTTPException(status_code=404, detail="Notifica non trovata")

        # Il trigger trg_notify_keep aggiorna items.status = 'KEPT' automaticamente.
        # Aggiungiamo anche exceptions per garantire che l'elemento non ricompaia
        # mai piu nelle scansioni future, anche dopo un reset di status.
        db.execute(
            "UPDATE notifications SET user_action = 'KEEP' WHERE id = ?",
            (notification_id,)
        )
        db.execute("""
            INSERT INTO exceptions (name, type, real_path, label)
            SELECT i.real_path, i.type, i.real_path, i.name
            FROM items i WHERE i.id = ?
            ON CONFLICT(name) DO UPDATE SET type=excluded.type, real_path=excluded.real_path, label=excluded.label
        """, (notif["item_id"],))

        log_action(
            db,
            item_name=notif["name"],
            action="KEEP",
            reason="Confermato dall'utente — aggiunto a whitelist permanente",
            size_gb=notif["size_gb"],
            real_path=notif["real_path"],
        )
        db.execute("COMMIT")
        report_action('KEEP', notif['real_path'])
    except HTTPException:
        raise
    except Exception as e:
        db.execute("ROLLBACK")
        raise HTTPException(status_code=500, detail=str(e)) from e

    return {"status": "ok"}


# API: audit & status 

@app.get("/api/audit")
def get_audit(db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute(
        "SELECT * FROM audit_logs ORDER BY timestamp DESC"
    ).fetchall()
    return annotate_simulations(db, rows)


@app.get('/api/audit/page')
def get_audit_page(db: sqlite3.Connection = Depends(get_db), page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                   period: Literal['all', 'month', 'year', 'custom'] = 'all', start: date | None = None, end: date | None = None,
                   file_type: Literal['all', 'documents', 'images', 'videos', 'archives', 'other'] = 'all',
                   minimum: float | None = Query(None, ge=0, allow_inf_nan=False), maximum: float | None = Query(None, ge=0, allow_inf_nan=False),
                   mode: Literal['all', 'real', 'simulated'] = 'all', sort: Literal['date_desc', 'date_asc', 'size_desc', 'size_asc'] = 'date_desc',
                   search: str = Query('', max_length=200)):
    try:
        return audit_page(db, page, page_size, period, start, end, file_type, minimum, maximum, mode, sort, search)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class ApplySpaceAction(BaseModel):
    dry_run: StrictBool
    confirm_real: StrictBool = False


@app.get('/api/space')
def get_space(db: sqlite3.Connection = Depends(get_db), page: int = Query(1, ge=1),
              root: str | None = None, changes: bool = False):
    return space_report(db, page=page, root=root, changes=changes)


@app.post('/api/space/{record_id}/trash')
@serialized_file_operation
def delete_space_file(record_id: int, data: ApplySpaceAction, request: Request,
                      db: sqlite3.Connection = Depends(get_db)):
    if request.headers.get('origin') not in cfg.ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Usa l'interfaccia locale.")
    with _scan_lock:
        if _scan_running:
            raise HTTPException(status_code=409, detail='Attendi la fine della scansione.')
    if data.dry_run != cfg.DRY_RUN:
        raise HTTPException(status_code=409, detail='Modalita cambiata. Aggiorna la pagina.')
    return trash_space_file(db, record_id, data.confirm_real)


@app.get('/api/empty')
def get_empty(db: sqlite3.Connection = Depends(get_db)):
    return list_empty(db)


@app.post('/api/empty/{record_id}/trash')
@serialized_file_operation
def delete_empty_item(record_id: int, data: ApplySpaceAction, request: Request,
                      db: sqlite3.Connection = Depends(get_db)):
    if request.headers.get('origin') not in cfg.ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Usa l'interfaccia locale.")
    with _scan_lock:
        if _scan_running:
            raise HTTPException(status_code=409, detail='Attendi la fine della scansione.')
    if data.dry_run != cfg.DRY_RUN:
        raise HTTPException(status_code=409, detail='Modalita cambiata. Aggiorna la pagina.')
    return trash_empty(db, record_id, data.confirm_real)


@app.post('/api/empty/{record_id}/keep')
@serialized_file_operation
def keep_empty_item(record_id: int, request: Request, db: sqlite3.Connection = Depends(get_db)):
    if request.headers.get('origin') not in cfg.ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Usa l'interfaccia locale.")
    return keep_empty(db, record_id)


@app.get('/api/statistics')
def get_statistics(db: sqlite3.Connection = Depends(get_db), months: int = 1,
                   start: date | None = None, end: date | None = None):
    try:
        result = real_statistics(db, month_count=months, start=start, end=end)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    groups = get_duplicates(db)
    result['groupCount'] = len(groups)
    result['recoverableGb'] = sum(sum(row['size_gb'] for row in files[1:]) for files in groups.values())
    return result


class ApplySimulation(BaseModel):
    confirm_real: StrictBool = False


@app.post("/api/audit/{audit_id}/apply")
@serialized_file_operation
def apply_simulated_action(audit_id: int, data: ApplySimulation, db: sqlite3.Connection = Depends(get_db)):
    if not data.confirm_real:
        raise HTTPException(status_code=422, detail="Conferma lo spostamento reale nel cestino.")
    with _scan_lock:
        if _scan_running:
            raise HTTPException(status_code=409, detail="Attendi la fine della scansione.")
    return apply_simulation(db, audit_id)


@app.get("/api/status")
def get_status(db: sqlite3.Connection = Depends(get_db)):
    job = scheduler.get_job('daily_scan')
    saved = db.execute(
        """SELECT COALESCE(SUM(COALESCE(file_size_bytes / 1073741824.0, ABS(size_gb))), 0.0) AS total FROM audit_logs
           WHERE dry_run = 0 AND action IN ('DELETE', 'DELETE_DUPLICATE') AND moved_to_trash = 1
             AND NOT EXISTS (SELECT 1 FROM audit_logs r WHERE r.source_audit_id = audit_logs.id AND r.action = 'REINSTALL')"""
    ).fetchone()
    kept = db.execute(
        "SELECT COUNT(*) AS cnt FROM items WHERE status = 'KEPT'"
    ).fetchone()
    return {
        "total_saved":  round(saved["total"], 1),
        "dry_run":      cfg.DRY_RUN,
        "auto_delete_expired": cfg.AUTO_DELETE_EXPIRED,
        "backup_dir":   str(cfg.BACKUP_DIR),
        "scan_running": _scan_running,
        "scan_progress": scan_status(),
        "scan_min_size_mb": cfg.MIN_SIZE_GB * 1024,
        "kept_count":   kept["cnt"],
        'file_threshold_days': cfg.FILE_THRESHOLD_DAYS,
        'empty_count': db.execute('SELECT COUNT(*) FROM empty_items').fetchone()[0],
        'trash': trash_usage(),
        'sync': sync_report(cfg.SCAN_TARGETS, cfg.RECURSIVE),
        'folder_warnings': {path: access.reason for path in cfg.SCAN_TARGETS
                            if (access := readable_directory(path)).state != 'available'},
        'schedule': {'time': '01:00', 'timezone': cfg.SCAN_TIMEZONE,
                     'next_run': job.next_run_time.isoformat() if job and hasattr(job, 'next_run_time') else None},
    }


class RestoreRequest(BaseModel):
    confirm_real: StrictBool = False


@app.post("/api/reinstall/{audit_id}")
@serialized_file_operation
def reinstall_item(audit_id: int, db: sqlite3.Connection = Depends(get_db), data: RestoreRequest | None = None):
    with _scan_lock:
        if _scan_running:
            raise HTTPException(status_code=409, detail="Attendi la fine della scansione.")
    if not data or not data.confirm_real:
        raise HTTPException(status_code=422, detail="Conferma il ripristino reale dal cestino.")
    db.execute("BEGIN IMMEDIATE")
    try:
        old = db.execute("SELECT * FROM audit_logs WHERE id = ?", (audit_id,)).fetchone()
        if not old or old["dry_run"] or not old["moved_to_trash"] or old["action"] not in ('DELETE', 'DELETE_DUPLICATE'):
            raise HTTPException(status_code=400, detail="Questa operazione non ha spostato un file nel cestino.")
        restored = db.execute("SELECT id FROM audit_logs WHERE source_audit_id = ? AND action = 'REINSTALL'", (audit_id,)).fetchone()
        if restored:
            db.rollback()
            return {"status": "already_processed", "dry_run": False}
        latest = db.execute("""SELECT MAX(id) FROM audit_logs WHERE real_path = ?
            AND action IN ('DELETE', 'DELETE_DUPLICATE', 'KEEP', 'REINSTALL')""", (old["real_path"],)).fetchone()[0]
        if latest != audit_id:
            raise HTTPException(status_code=409, detail="Questo file ha operazioni successive: aggiorna lo storico.")
        real_path = normalize(old["real_path"])
        if os.path.lexists(real_path):
            raise HTTPException(status_code=409, detail="Il percorso originale e gia occupato: il file non viene sovrascritto.")
        if not restore_from_trash(real_path, expected_hash=old['file_hash'], expected_size=old['file_size_bytes']):
            if platform.system() != "Windows":
                raise HTTPException(status_code=501, detail="Ripristino automatico disponibile solo su Windows.")
            raise HTTPException(status_code=409, detail="Nessuna corrispondenza univoca nel cestino. Ripristina il file manualmente.")
        if old["action"] == 'DELETE':
            # Chi ripristina un file lo vuole tenere: lo trattiamo come "Mantieni",
            # altrimenti resterebbe in uno stato nascosto, ne proposto ne protetto.
            db.execute("UPDATE items SET status = 'KEPT' WHERE real_path = ?", (real_path,))
            db.execute("""INSERT INTO exceptions (name, type, real_path, label) VALUES (?, 'FILE', ?, ?)
                ON CONFLICT(name) DO UPDATE SET type=excluded.type, real_path=excluded.real_path, label=excluded.label""",
                       (real_path, real_path, old["item_name"]))
        else:
            db.execute("UPDATE items SET status = 'ACTIVE' WHERE real_path = ?", (real_path,))
        db.execute("UPDATE duplicates SET status = 'ACTIVE' WHERE real_path = ?", (real_path,))
        log_action(db, old["item_name"], "REINSTALL", "Ripristinato dal cestino", -abs(old["size_gb"] or 0), real_path,
                   source_audit_id=audit_id, dry_run=False)
        db.commit()
        report_action('REINSTALL', real_path, dry_run=False)
        return {"status": "ok", "dry_run": False}
    except Exception:
        db.rollback()
        raise


# API: eccezioni 

@app.get("/api/exceptions")
def get_exceptions(db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute(
        "SELECT * FROM exceptions ORDER BY added_at DESC"
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item['name'] = item.get('label') or item['name']
        result.append(item)
    return result


class ExceptionData(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    type: Literal['FILE', 'FOLDER']
    real_path: str = Field(min_length=1, max_length=32767)


class PickerData(BaseModel):
    type: Literal['FILE', 'FOLDER']


@app.post('/api/exceptions/pick')
def pick_exception(data: PickerData, request: Request):
    if request.headers.get('origin') not in cfg.ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Usa l'interfaccia locale.")
    try:
        return {'path': choose_path(data.type)}
    except Exception as exc:
        logger.warning('Selezione percorso non disponibile: %s', exc)
        raise HTTPException(status_code=503, detail='Selezione non disponibile o scaduta. Puoi incollare il percorso completo.') from exc


@app.post("/api/exceptions")
@serialized_file_operation
def add_exception(data: ExceptionData, db: sqlite3.Connection = Depends(get_db)):
    real_path = normalize_folder_path(data.real_path)
    if not os.path.isabs(real_path):
        raise HTTPException(status_code=422, detail='Specifica il percorso completo del file o della cartella.')
    real_path = os.path.abspath(real_path)
    if not os.path.exists(real_path):
        raise HTTPException(status_code=422, detail='Il percorso non esiste o non e accessibile.')
    if (data.type == 'FOLDER') != os.path.isdir(real_path) or (data.type == 'FILE' and not os.path.isfile(real_path)):
        raise HTTPException(status_code=422, detail='Il tipo selezionato non corrisponde al percorso.')
    label = (data.name or '').strip() or os.path.basename(real_path) or real_path
    collation = 'NOCASE' if os.name == 'nt' else 'BINARY'
    existing = db.execute(f'SELECT id FROM exceptions WHERE real_path=? COLLATE {collation}', (real_path,)).fetchone()
    if existing:
        db.execute('UPDATE exceptions SET label=?, type=? WHERE id=?', (label, data.type, existing['id']))
    else:
        db.execute("INSERT INTO exceptions(name,type,real_path,label) VALUES (?,?,?,?)", (real_path, data.type, real_path, label))
    db.commit()
    return {"status": "ok"}


@app.delete("/api/exceptions/{exception_id}")
@serialized_file_operation
def remove_exception(exception_id: int, db: sqlite3.Connection = Depends(get_db)):
    ex = db.execute(
        "SELECT name, real_path FROM exceptions WHERE id = ?", (exception_id,)
    ).fetchone()
    if not ex:
        raise HTTPException(status_code=404, detail="Eccezione non trovata")
    try:
        db.execute("DELETE FROM exceptions WHERE id = ?", (exception_id,))
        # Una nuova scansione rivalutera il percorso: rimuovere la protezione
        # non deve trasformarsi subito in una proposta o in uno spostamento.
        collation = 'NOCASE' if os.name == 'nt' else 'BINARY'
        if ex['real_path']:
            db.execute(f"DELETE FROM items WHERE status='KEPT' AND real_path=? COLLATE {collation}", (ex['real_path'],))
        else:
            db.execute("DELETE FROM items WHERE status='KEPT' AND name=?", (ex['name'],))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"status": "removed"}


@app.get("/api/config")
def get_config():
    return {
        "dry_run": cfg.DRY_RUN,
        "auto_delete_expired": cfg.AUTO_DELETE_EXPIRED,
        "backup_dir": str(cfg.BACKUP_DIR),
        "allowed_origins": cfg.ALLOWED_ORIGINS,
    }


# API: duplicati 

@app.get("/api/duplicates")
def get_duplicates(db: sqlite3.Connection = Depends(get_db)):
    """
    Restituisce i duplicati raggruppati per hash MD5.
    Una sola query con subquery invece di due query separate —
    evita il round-trip e la costruzione manuale dei placeholders.
    """
    rows = db.execute("""
        SELECT id, file_hash, name, size_gb, real_path, mtime, found_at
        FROM duplicates
        WHERE status = 'ACTIVE'
          AND file_hash IN (
              SELECT file_hash
              FROM duplicates
              WHERE status = 'ACTIVE'
              GROUP BY file_hash
              HAVING COUNT(*) > 1
          )
        ORDER BY file_hash, found_at
    """).fetchall()

    grouped: dict[str, list[dict]] = defaultdict(list)
    rules = ProtectionRules(db)
    for r in rows:
        if not within_scan_targets(r["real_path"]) or rules.matches(r['real_path'], r['name']):
            continue
        try:
            current = os.stat(r["real_path"])
            if not os.path.isfile(r["real_path"]) or current.st_size < cfg.MIN_SIZE_GB * 1024 ** 3 or current.st_mtime != r["mtime"]:
                continue
        except OSError:
            continue
        row = dict(r)
        row["size_gb"] = current.st_size / 1024 ** 3
        grouped[r["file_hash"]].append(row)

    choices = {row['file_hash']: os.path.normcase(row['real_path']) for row in db.execute('SELECT * FROM duplicate_choices')}
    result = {}
    for digest, files in grouped.items():
        if len(files) < 2:
            continue
        selected = next((file for file in files if os.path.normcase(file['real_path']) == choices.get(digest)), files[0])
        files.sort(key=lambda file: file['id'] != selected['id'])
        for file in files:
            file['is_kept'] = file['id'] == selected['id']
        result[digest] = files
    return result


@app.put('/api/duplicates/{duplicate_id}/keep')
@serialized_file_operation
def choose_duplicate(duplicate_id: int, request: Request, db: sqlite3.Connection = Depends(get_db)):
    if request.headers.get('origin') not in cfg.ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Usa l'interfaccia locale.")
    with _scan_lock:
        if _scan_running:
            raise HTTPException(status_code=409, detail='Attendi la fine della scansione.')
    for digest, files in get_duplicates(db).items():
        for file in files:
            if file['id'] == duplicate_id:
                db.execute("""INSERT INTO duplicate_choices(file_hash,real_path) VALUES (?,?)
                    ON CONFLICT(file_hash) DO UPDATE SET real_path=excluded.real_path""", (digest, file['real_path']))
                db.commit()
                return {'status': 'ok', 'file_hash': digest, 'duplicate_id': duplicate_id}
    raise HTTPException(status_code=409, detail='Copia non disponibile. Aggiorna i duplicati.')


@app.post("/api/duplicates/delete/{duplicate_id}")
@serialized_file_operation
def delete_duplicate(duplicate_id: int, db: sqlite3.Connection = Depends(get_db), dry_run: bool | None = None):
    if dry_run is not None and dry_run != cfg.DRY_RUN:
        raise HTTPException(status_code=409, detail="La modalita e cambiata. Aggiorna la pagina prima di riprovare.")
    db.execute("BEGIN IMMEDIATE")
    try:
        dup = db.execute("SELECT * FROM duplicates WHERE id = ?", (duplicate_id,)).fetchone()
        if not dup:
            raise HTTPException(status_code=404, detail="File duplicato non trovato")
        if ProtectionRules(db).matches(dup['real_path'], dup['name']) or is_reference(db, dup['real_path']):
            raise HTTPException(status_code=409, detail='Questo file e protetto dalle eccezioni.')
        if dup["status"] == 'DELETED':
            db.rollback()
            return {"status": "already_processed", "dry_run": cfg.DRY_RUN}
        copies = db.execute(
            "SELECT COUNT(*) FROM duplicates WHERE file_hash = ? AND status = 'ACTIVE'",
            (dup["file_hash"],),
        ).fetchone()[0]
        if dup["status"] != 'ACTIVE' or copies < 2:
            raise HTTPException(status_code=409, detail="Questa e' l'ultima copia del gruppo: viene conservata.")

        real_path = normalize(dup["real_path"])
        access = file_access(real_path, cfg.SCAN_TARGETS)
        if access.state != 'available':
            raise HTTPException(status_code=409, detail=access.reason)
        sent_to_trash = False
        snapshot = None
        if not cfg.DRY_RUN:
            snapshot = capture_file_snapshot(real_path)
            content_hash = snapshot['file_hash'] if snapshot else None
            other_copies = db.execute(
                "SELECT real_path FROM duplicates WHERE file_hash = ? AND status = 'ACTIVE' AND id != ?",
                (dup["file_hash"], duplicate_id),
            ).fetchall()
            if not content_hash or content_hash != dup['file_hash'] or not any(
                is_independent_copy(other["real_path"], real_path, content_hash)
                for other in other_copies
            ):
                raise HTTPException(status_code=409, detail="Nessun'altra copia identica presente sul disco. Ripeti la scansione.")
            create_database_backup(db, "duplicate_delete")
            if not move_to_trash(real_path):
                raise HTTPException(status_code=500, detail="Impossibile spostare il file nel cestino")
            sent_to_trash = True

        db.execute(
            "UPDATE duplicates SET status = 'DELETED' WHERE id = ?",
            (duplicate_id,)
        )
        # Lo stesso file puo essere anche una proposta per inattivita.
        db.execute("""
            UPDATE notifications SET user_action = 'DELETE'
            WHERE user_action IS NULL AND item_id IN (
                SELECT id FROM items WHERE real_path = ?
            )
        """, (real_path,))
        log_action(
            db,
            item_name=dup["name"],
            action="DELETE_DUPLICATE",
            reason=("Simulazione cestino: nessun file spostato" if cfg.DRY_RUN else
                    "Copia duplicata spostata nel cestino" if sent_to_trash else
                    "Copia gia' assente dal disco: aggiornato elenco"),
            size_gb=dup["size_gb"],
            real_path=real_path,
            moved_to_trash=1 if sent_to_trash else 0,
            snapshot=snapshot,
        )
        db.commit()
        report_action('DELETE_DUPLICATE', real_path)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Errore durante lo spostamento del duplicato nel cestino")
        raise HTTPException(status_code=500, detail="Operazione non completata: il duplicato resta nell'elenco.") from exc
    return {"status": "ok", "dry_run": cfg.DRY_RUN}


# Interfaccia gia compilata (npm run build): basta il solo backend, senza server Node.js.
# Va registrata per ultima, cosi le rotte /api e /docs hanno la precedenza.
_FRONTEND_DIST = cfg.FRONTEND_DIST
if (_FRONTEND_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=_FRONTEND_DIST, html=True), name="frontend")
