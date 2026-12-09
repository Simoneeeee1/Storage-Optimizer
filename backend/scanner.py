import os
import stat
import sqlite3
import logging
import hashlib
from collections import defaultdict
from datetime import datetime, timedelta

from backend.config import cfg
from backend.init_db import get_connection
from backend.scan_control import check_cancelled, ScanCancelled
from backend.space import collect_space
from backend.empty_items import collect_empty
from backend.protection import ProtectionRules
from backend.duplicate_choices import is_reference
from backend.file_access import file_access, online_only
from backend.scan_settings import is_folder_link
from backend.inactivity import inactive_file_metadata


# Configurazione 

CLEANUP_BATCH_SIZE  = cfg.CLEANUP_BATCH_SIZE
# Blocchi grandi: con 4 KB l'hash di un file da qualche GB richiedeva milioni di letture.
HASH_CHUNK_BYTES    = 1024 * 1024
# Inizio e fine del file: molti formati condividono la stessa intestazione.
PARTIAL_BLOCK_BYTES = 64 * 1024

logger = logging.getLogger(__name__)


# Helpers 

def normalize(path: str) -> str:
    """Normalizza i separatori di path per il SO corrente (fix Windows path misti)."""
    return os.path.normpath(path)


def _prune_scan_dirs(root: str, dirs: list[str]) -> None:
    # Non attraversiamo collegamenti o junction: potrebbero portarci fuori dalla cartella scelta.
    allowed = set()
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                try:
                    if (not entry.name.startswith(".") and entry.name.casefold() not in cfg.TECHNICAL_FOLDERS
                            and entry.is_dir(follow_symlinks=False) and not is_folder_link(entry)):
                        allowed.add(entry.name)
                except OSError:
                    continue
    except OSError:
        pass
    dirs[:] = [name for name in dirs if name in allowed]


def is_in_exception(conn: sqlite3.Connection, path: str, name: str) -> bool:
    """
    Controlla se un elemento è in whitelist.
    Confronta su real_path esatto, nome completo e nome senza .app.
    Centralizzata qui per evitare query duplicate tra scanner e check_duplicates.
    """
    return ProtectionRules(conn).matches(path, name)


# Audit log 

def log_scan_found(conn: sqlite3.Connection, item_name: str, reason: str,
                   size_gb: float, real_path: str) -> None:
    """
    Registra SCAN_FOUND in audit_logs sia in DRY RUN che in modalità reale.
    Lo scanner è l'unico responsabile di questa azione — main.py non la tocca.
    Il prefisso nel log indica la modalità attiva.
    """
    conn.execute("""
        INSERT INTO audit_logs (item_name, action, reason, size_gb, real_path, dry_run)
        VALUES (?, 'SCAN_FOUND', ?, ?, ?, ?)
    """, (item_name, reason, round(size_gb, 2), real_path, 1 if cfg.DRY_RUN else 0))

    logger.info('Nuova proposta da valutare: %s (%.2f MB). Motivo: %s. Il file non e stato spostato.',
                real_path, size_gb * 1024, reason)


# Cleanup file fantasma 

def cleanup_missing_files(conn: sqlite3.Connection, should_cancel=None) -> int:
    """
    Scansiona gli item ACTIVE in batch e marca DELETED quelli
    non più presenti su disco (eliminati esternamente al sistema).
    Processa CLEANUP_BATCH_SIZE elementi per volta per evitare
    di caricare tutto il DB in memoria su dataset grandi.
    Scrive un record SCAN_FOUND (azione CLEANUP_DELETED) in audit_logs
    per ogni file sparito, garantendo tracciabilità completa.
    Ritorna il numero di item rimossi.
    """
    rimossi = 0
    last_id = 0
    upper_id = conn.execute("SELECT COALESCE(MAX(id), 0) FROM items WHERE status = 'ACTIVE'").fetchone()[0]

    while True:
        batch = conn.execute("""
            SELECT id, name, size_gb, real_path
            FROM items
            WHERE status = 'ACTIVE' AND id > ? AND id <= ?
            ORDER BY id LIMIT ?
        """, (last_id, upper_id, CLEANUP_BATCH_SIZE)).fetchall()

        if not batch:
            break

        for item in batch:
            check_cancelled(should_cancel)
            path = normalize(item["real_path"])
            access = file_access(path, cfg.SCAN_TARGETS)
            if access.state == 'missing':
                conn.execute(
                    "UPDATE items SET status = 'DELETED' WHERE id = ?",
                    (item["id"],)
                )
                # Chiude le notifiche aperte per questo item
                conn.execute("""
                    UPDATE notifications
                    SET user_action = 'DELETED_EXTERNALLY'
                    WHERE item_id = ? AND user_action IS NULL
                """, (item["id"],))

                # Audit: traccia la rimozione esterna per garantire
                # che "quando è stato eliminato X?" abbia sempre una risposta.
                conn.execute("""
                    INSERT INTO audit_logs
                        (item_name, action, reason, size_gb, real_path, dry_run)
                    VALUES (?, 'DELETE', ?, ?, ?, ?)
                """, (
                    item["name"],
                    "File sparito dal disco (rimosso esternamente al sistema)",
                    round(item["size_gb"], 2),
                    path,
                    1 if cfg.DRY_RUN else 0,
                ))

                logger.info('Indice aggiornato: il file non e piu presente in una cartella raggiungibile. Non e stato rimosso dal programma: %s', path)
                rimossi += 1
            elif access.state != 'available':
                logger.warning('[CLEANUP] Indice conservato: %s (%s)', path, access.reason)

        last_id = batch[-1]['id']

    if rimossi:
        logger.info('Controllo indice concluso: %s riferimenti a file gia assenti aggiornati. Nessun file spostato.', rimossi)

    return rimossi


# Hashing (MD5 per dedup — NON per sicurezza) 

def _restore_access_time(filepath: str, before) -> None:
    """La nostra lettura non deve far sembrare il file usato di recente.

    L'inattivita si basa anche sulla data di accesso: senza questo ripristino
    l'hash dei duplicati (o della simulazione) farebbe sparire le proposte e
    bloccherebbe l'applicazione delle simulazioni su Linux, macOS e sui volumi
    Windows con data di ultimo accesso attiva.
    """
    try:
        if not stat.S_ISREG(before.st_mode):
            return
        after = os.stat(filepath, follow_symlinks=False)
        if (after.st_atime_ns != before.st_atime_ns
                and (after.st_size, after.st_mtime_ns, after.st_ino) == (before.st_size, before.st_mtime_ns, before.st_ino)):
            os.utime(filepath, ns=(before.st_atime_ns, before.st_mtime_ns))
    except (OSError, NotImplementedError):
        pass


def get_partial_hash(filepath: str, block_size: int = PARTIAL_BLOCK_BYTES) -> str | None:
    """
    Legge solo il primo e l'ultimo blocco del file.
    Veloce per pre-filtrare candidati con contenuto diverso
    prima di fare l'hash completo.
    """
    hasher = hashlib.md5()  # noqa: S324
    if file_access(filepath).state != 'available':
        return None
    try:
        before = os.stat(filepath, follow_symlinks=False)
    except OSError:
        return None
    try:
        with open(filepath, "rb") as f:
            hasher.update(f.read(block_size))
            if before.st_size > 2 * block_size:
                f.seek(-block_size, os.SEEK_END)
                hasher.update(f.read(block_size))
        return hasher.hexdigest()
    except OSError:
        return None
    finally:
        _restore_access_time(filepath, before)


def get_full_hash(filepath: str, should_cancel=None) -> str | None:
    """
    Hash completo del file a blocchi da 4KB.
    Chiamato solo quando hash parziale e dimensione coincidono,
    per confermare che due file siano effettivamente identici.
    """
    hasher = hashlib.md5()  # noqa: S324
    if file_access(filepath).state != 'available':
        return None
    try:
        before = os.stat(filepath, follow_symlinks=False)
    except OSError:
        return None
    try:
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(HASH_CHUNK_BYTES), b""):
                check_cancelled(should_cancel)
                hasher.update(chunk)
        return hasher.hexdigest()
    except OSError:
        return None
    finally:
        _restore_access_time(filepath, before)


def is_independent_copy(other_path: str, path: str, content_hash: str) -> bool:
    """Vera solo per un'altra copia fisica con lo stesso contenuto.

    Un collegamento simbolico o fisico verso lo stesso file avrebbe lo stesso
    hash, ma spostando l'originale nel cestino non resterebbe nessuna copia.
    """
    try:
        info = os.stat(other_path, follow_symlinks=False)
        return (stat.S_ISREG(info.st_mode) and not os.path.samefile(other_path, path)
                and get_full_hash(other_path) == content_hash)
    except OSError:
        return False


# Rilevatore duplicati 

def reconcile_duplicate_actions(conn: sqlite3.Connection) -> None:
    # Recover decisions that an older scanner accidentally reactivated.
    conn.execute("""
        UPDATE duplicates SET status = 'DELETED'
        WHERE status != 'DELETED' AND EXISTS (
            SELECT 1 FROM audit_logs a
            WHERE a.real_path = duplicates.real_path
              AND a.action = 'DELETE_DUPLICATE' AND (a.dry_run = 0 OR ? = 1)
              AND a.id = (
                  SELECT MAX(last.id) FROM audit_logs last
                  WHERE last.real_path = duplicates.real_path
                    AND last.action IN ('DELETE_DUPLICATE', 'REINSTALL')
              )
              AND duplicates.mtime <= CAST(strftime('%s', a.timestamp) AS REAL) + 1
        )
    """, (int(cfg.DRY_RUN),))


def check_duplicates(conn: sqlite3.Connection, progress=None, targets=None, min_size_bytes=None, should_cancel=None) -> None:
    """
    Trova file duplicati in SCAN_TARGETS usando tre livelli di confronto:
      1. Dimensione in byte (int, non float — evita errori IEEE 754)
      2. Hash parziale del primo blocco (pre-filtro veloce)
      3. Hash MD5 completo (conferma definitiva)

    Riusa gli hash dei file invariati senza escluderli dal confronto
    con eventuali nuove copie.

    Rispetta la whitelist con la stessa logica dello scanner principale
    (real_path, nome completo, nome senza .app).
    """
    logger.info('Ricerca duplicati avviata: confronto dimensione e contenuto, riutilizzando gli hash dei file invariati.')
    if min_size_bytes is None:
        min_size_bytes = int(cfg.MIN_SIZE_GB * 1024 ** 3)
    reconcile_duplicate_actions(conn)
    rules = ProtectionRules(conn)

    # Carica snapshot DB per delta scan: { path -> (hash, mtime) }
    known: dict[str, tuple[str, float, float]] = {}
    processed = {}
    for row in conn.execute(
        "SELECT real_path, file_hash, mtime, size_gb, status FROM duplicates"
    ).fetchall():
        if row["mtime"] is not None:
            known[normalize(row["real_path"])] = (row["file_hash"], row["mtime"], row["size_gb"])
        if row["status"] == 'DELETED':
            processed[os.path.normcase(normalize(row["real_path"]))] = dict(row)

    # Raggruppa file per dimensione in byte (chiave int, non float)
    # — evita errori di rappresentazione IEEE 754 che manderebbero file
    #   identici in bucket separati impedendone il confronto.
    files_by_size: dict[int, list[str]] = defaultdict(list)
    seen = set()
    seen_files = set()

    for folder in (list(cfg.SCAN_TARGETS) if targets is None else targets):
        check_cancelled(should_cancel)
        if progress:
            progress(phase="duplicates", current_path=folder)
        if not os.path.exists(folder):
            continue
        for root, dirs, files in os.walk(folder):
            check_cancelled(should_cancel)
            if not cfg.RECURSIVE:
                dirs.clear()
            else:
                _prune_scan_dirs(root, dirs)
            for file in files:
                check_cancelled(should_cancel)
                if file.startswith("."):
                    continue
                path = normalize(os.path.join(root, file))
                key = os.path.normcase(path)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    metadata = os.stat(path, follow_symlinks=False)
                    # Collegamenti e file speciali non sono copie: hanno l'hash del file a cui puntano.
                    if not stat.S_ISREG(metadata.st_mode) or online_only(metadata):
                        continue
                    # Due collegamenti fisici allo stesso file occupano spazio una volta sola.
                    identity = (metadata.st_dev, metadata.st_ino)
                    if metadata.st_ino and identity in seen_files:
                        continue
                    seen_files.add(identity)
                    size_bytes = metadata.st_size
                    previous = processed.get(key)
                    if previous:
                        unchanged = os.path.getmtime(path) == previous["mtime"] and size_bytes / 1024 ** 3 == previous["size_gb"]
                        if unchanged or (get_full_hash(path, should_cancel=should_cancel) if should_cancel else get_full_hash(path)) == previous["file_hash"]:
                            continue
                    if rules.matches(path, file):
                        continue
                    if size_bytes >= min_size_bytes:
                        files_by_size[size_bytes].append(path)
                except OSError:
                    continue

    # Considera solo le dimensioni con almeno 2 file (potenziali duplicati)
    potential = {sz: ps for sz, ps in files_by_size.items() if len(ps) > 1}

    inseriti = 0
    skippati = 0

    for size_bytes, paths in potential.items():
        check_cancelled(should_cancel)
        if progress:
            progress(phase="duplicates", current_path=paths[0])
        size_gb = size_bytes / (1024 ** 3)

        # Livello 2: hash parziale
        by_partial: dict[str, list[str]] = defaultdict(list)
        for path in paths:
            check_cancelled(should_cancel)
            try:
                current_mtime = os.path.getmtime(path)
            except OSError:
                continue

            ph = get_partial_hash(path)
            if ph:
                by_partial[ph].append(path)

        # Livello 3: hash completo solo su collisioni di hash parziale
        for ph_paths in by_partial.values():
            if len(ph_paths) <= 1:
                continue

            by_full: dict[str, list[str]] = defaultdict(list)
            for path in ph_paths:
                check_cancelled(should_cancel)
                try:
                    current_mtime = os.path.getmtime(path)
                except OSError:
                    continue
                cached = known.get(path)
                if cached and current_mtime == cached[1] and size_gb == cached[2]:
                    fh = cached[0]
                    skippati += 1
                else:
                    fh = get_full_hash(path, should_cancel=should_cancel) if should_cancel else get_full_hash(path)
                if fh:
                    by_full[fh].append(path)

            for fh, fh_paths in by_full.items():
                if len(fh_paths) <= 1:
                    continue

                for path in fh_paths:
                    name = os.path.basename(path)

                    if rules.matches(path, name):
                        continue

                    try:
                        mtime = os.path.getmtime(path)
                    except OSError:
                        mtime = None

                    conn.execute("""
                        INSERT INTO duplicates (file_hash, name, size_gb, real_path, mtime)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(real_path) DO UPDATE SET
                            file_hash = excluded.file_hash,
                            size_gb   = excluded.size_gb,
                            mtime     = excluded.mtime,
                            status    = 'ACTIVE'
                        WHERE duplicates.status != 'DELETED'
                           OR duplicates.file_hash != excluded.file_hash
                    """, (fh, name, size_gb, path, mtime))
                    inseriti += 1

    conn.commit()
    logger.info('Ricerca duplicati conclusa: %s copie inserite o aggiornate nell\'indice; %s impronte complete riutilizzate. Nessun file spostato.', inseriti, skippati)


# Iteratore voci cartella 

def _iter_entries(folder: str, should_cancel=None):
    """
    Restituisce solo file: al primo livello oppure nelle sottocartelle scelte.
    I nomi nascosti vengono saltati; collegamenti e file speciali vengono
    comunque rifiutati dalla verifica di inattivita prima di creare proposte.
    """
    if not cfg.RECURSIVE:
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    check_cancelled(should_cancel)
                    if not entry.name.startswith(".") and entry.is_file(follow_symlinks=False) and not is_folder_link(entry):
                        yield normalize(entry.path)
        except OSError as e:
            logger.warning(f"Impossibile leggere cartella {folder}: {e}")
        return

    # Non proponiamo cartelle intere: ogni file viene valutato separatamente.
    for root, dirs, files in os.walk(folder):
        check_cancelled(should_cancel)
        # Salta cartelle nascoste a ogni livello di profondità
        _prune_scan_dirs(root, dirs)

        for f in files:
            if not f.startswith("."):
                check_cancelled(should_cancel)
                yield normalize(os.path.join(root, f))


# Scanner principale 

def scan(progress=None, should_cancel=None) -> None:
    targets = list(cfg.SCAN_TARGETS)
    min_size_gb = cfg.MIN_SIZE_GB
    conn    = get_connection()
    rules = ProtectionRules(conn)
    scanned = 0
    nuovi   = 0
    saltati = 0

    try:
        # 1. Pulizia file fantasma prima di tutto
        check_cancelled(should_cancel)
        cleanup_missing_files(conn, should_cancel)
        # Ritiriamo soltanto i candidati non ancora decisi, mai lo storico audit.
        # Le date di una cartella non descrivono l'uso dei file al suo interno.
        conn.execute("DELETE FROM items WHERE status = 'ACTIVE' AND type != 'FILE'")
        conn.commit()

        # 2. Scansione cartelle target
        for folder in targets:
            if progress:
                progress(phase="files", current_path=folder, scanned=scanned, found=nuovi)
            if not os.path.exists(folder):
                logger.warning('Cartella non disponibile: %s. La salto e conservo i dati precedenti.', folder)
                continue

            logger.info(f"Scansione: {folder}")

            for path in _iter_entries(folder, should_cancel):
                name = os.path.basename(path)
                scanned += 1
                if file_access(path).state != 'available':
                    saltati += 1
                    continue
                if progress:
                    progress(phase="files", current_path=path, scanned=scanned, found=nuovi)

                # Eccezioni: controlla path, nome completo e nome senza .app
                if rules.matches(path, name) or is_reference(conn, path):
                    saltati += 1
                    continue

                existing = conn.execute(
                    "SELECT id, status FROM items WHERE real_path = ?", (path,)
                ).fetchone()

                # Cheap checks must precede recursive directory size calculation.
                if existing and existing["status"] in ("KEPT", "DELETED"):
                    saltati += 1
                    continue
                try:
                    metadata = inactive_file_metadata(path)
                except ValueError:
                    if existing:
                        conn.execute("DELETE FROM items WHERE id = ? AND status = 'ACTIVE'", (existing['id'],))
                        conn.commit()
                    saltati += 1
                    continue
                last_used = datetime.fromtimestamp(max(metadata.st_atime, metadata.st_mtime))
                days_inactive = (datetime.now() - last_used).days
                threshold = cfg.FILE_THRESHOLD_DAYS
                item_type = 'FILE'
                size_gb = metadata.st_size / 1024 ** 3

                if existing:
                    # Già gestito dall'utente → non risegnalare mai
                    if existing["status"] in ("KEPT", "DELETED"):
                        saltati += 1
                        continue
                    # Item ACTIVE già noto: aggiorna dimensione e data accesso
                    conn.execute("""
                        UPDATE items SET size_gb = ?, last_used = ?
                        WHERE real_path = ?
                    """, (size_gb,
                          last_used.strftime("%Y-%m-%d %H:%M:%S"),
                          path))
                else:
                    # Nuovo elemento: controlla soglia inattività
                    if days_inactive < threshold:
                        saltati += 1
                        continue

                    # cursor.lastrowid è più affidabile di una SELECT separata
                    cur = conn.execute("""
                        INSERT INTO items (name, type, size_gb, last_used, real_path)
                        VALUES (?, ?, ?, ?, ?)
                    """, (name, item_type, size_gb,
                          last_used.strftime("%Y-%m-%d %H:%M:%S"), path))

                    expires_at = (
                        datetime.now() + timedelta(hours=48)
                    ).strftime("%Y-%m-%d %H:%M:%S")

                    # INSERT OR IGNORE: l'indice unico parziale su
                    # notifications(item_id) WHERE user_action IS NULL
                    # garantisce idempotenza a livello DB.
                    conn.execute("""
                        INSERT OR IGNORE INTO notifications (item_id, sent_at, expires_at)
                        VALUES (?, CURRENT_TIMESTAMP, ?)
                    """, (cur.lastrowid, expires_at))

                    reason = f"Inattivo da {days_inactive}gg (soglia: {threshold}gg)"
                    log_scan_found(conn, name, reason, size_gb, path)
                    nuovi += 1
                # Publish candidates as they are found instead of only at scan end.
                conn.commit()
                if progress:
                    progress(scanned=scanned, found=nuovi)

        conn.commit()

        # 3. Analisi duplicati
        check_duplicates(conn, progress, targets, int(min_size_gb * 1024 ** 3), should_cancel)
        collect_space(conn, targets, progress, should_cancel)
        collect_empty(conn, targets, cfg.RECURSIVE, should_cancel, progress)

    except ScanCancelled:
        conn.rollback()
        raise
    except Exception as e:
        logger.error(f"Errore scansione: {e}")
        conn.rollback()
        raise
    finally:
        conn.close()

    logger.info('Riepilogo proposte: %s elementi esaminati, %s nuove proposte, %s esclusi per soglie, protezioni, indisponibilita o decisioni precedenti.', scanned, nuovi, saltati)
    if progress:
        progress(phase="completed", current_path="", scanned=scanned, found=nuovi)


if __name__ == "__main__":
    scan()
