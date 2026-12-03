"""Controlli comuni alle proposte e alle azioni per inattivita."""
import os
import stat
from datetime import datetime

from backend.config import cfg


def inactive_file_metadata(path):
    try:
        metadata = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError('Le proposte di inattivita riguardano solo file, non cartelle o collegamenti.')
        last_used = datetime.fromtimestamp(max(metadata.st_atime, metadata.st_mtime))
        if (datetime.now() - last_used).days < cfg.FILE_THRESHOLD_DAYS:
            raise ValueError('Il file risulta utilizzato di recente. Ripeti la scansione: nessun file spostato.')
        if metadata.st_size < cfg.MIN_SIZE_GB * 1024 ** 3:
            raise ValueError('Il file e sotto la dimensione minima attuale. Ripeti la scansione.')
        return metadata
    except (OSError, OverflowError) as exc:
        raise ValueError('File non leggibile: nessuna operazione eseguita.') from exc


def file_signature(path):
    try:
        metadata = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError('Il percorso non indica piu un file regolare.')
        return (metadata.st_dev, metadata.st_ino, metadata.st_size, metadata.st_mtime_ns,
                metadata.st_ctime_ns, metadata.st_atime_ns)
    except OSError as exc:
        raise ValueError('File non piu disponibile. Nessun file spostato.') from exc


def prepare_inactive_file(path):
    # La lettura dell'hash puo aggiornare atime: controlliamo l'inattivita prima,
    # poi conserviamo i metadati successivi alla nostra lettura per il controllo finale.
    from backend.file_snapshot import capture_file_snapshot

    metadata = inactive_file_metadata(path)
    snapshot = capture_file_snapshot(path)
    signature = file_signature(path)
    if (not snapshot or signature[:4] != (metadata.st_dev, metadata.st_ino, metadata.st_size, metadata.st_mtime_ns)
            or snapshot['file_size_bytes'] != metadata.st_size or snapshot['file_mtime_ns'] != metadata.st_mtime_ns):
        raise ValueError('Il file e cambiato durante il controllo. Nessun file spostato.')
    return snapshot, signature


def verify_file_unchanged(path, signature):
    if file_signature(path) != signature:
        raise ValueError('Il file e cambiato dopo il controllo. Ripeti la scansione: nessun file spostato.')
