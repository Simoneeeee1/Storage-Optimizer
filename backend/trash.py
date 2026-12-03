import ctypes
import hashlib
import logging
import os
import platform

from send2trash import send2trash

logger = logging.getLogger(__name__)


def normalize(path: str) -> str:
    return os.path.normpath(path)


def move_to_trash(real_path: str) -> bool:
    """
    Sposta il file nel cestino di sistema tramite send2trash.
    Ritorna True se l'operazione e' riuscita, False altrimenti.
    """
    real_path = normalize(real_path)
    try:
        if os.path.exists(real_path):
            send2trash(real_path)
            logger.info(f"[DISK] Spostato nel cestino: {real_path}")
            return True
        logger.warning(f"[DISK] Percorso non trovato: {real_path}")
        return False
    except Exception as e:
        logger.error(f"[DISK] Errore spostamento nel cestino di {real_path}: {e}")
        return False


def restore_from_trash(real_path: str, expected_hash=None, expected_size=None) -> bool:
    """
    Ripristina un file dal cestino alla posizione originale.
    Il ripristino automatico e' supportato solo su Windows tramite winshell.
    """
    real_path = normalize(real_path)

    if platform.system() != "Windows":
        logger.warning(
            f"[DISK] Ripristino automatico non supportato su {platform.system()}. "
            f"Recupera manualmente dal cestino: {real_path}"
        )
        return False

    return _restore_from_trash_windows(real_path, expected_hash, expected_size)


def _restore_exact(items, real_path, expected_hash=None, expected_size=None):
    if os.path.lexists(real_path):
        return False
    target = os.path.normcase(os.path.abspath(real_path))
    matches = []
    for item in items:
        try:
            if os.path.normcase(os.path.abspath(item.original_filename())) == target:
                matches.append(item)
        except Exception:
            continue
    if len(matches) != 1:
        logger.warning("Ripristino non univoco per %s: %s corrispondenze", real_path, len(matches))
        return False
    if expected_hash is not None or expected_size is not None:
        digest = hashlib.md5()
        size = 0
        for chunk in matches[0].contents():
            digest.update(chunk)
            size += len(chunk)
        if expected_hash is not None and digest.hexdigest() != expected_hash or expected_size is not None and size != expected_size:
            logger.warning('Il contenuto nel cestino non corrisponde al file registrato: %s', real_path)
            return False
    if os.path.lexists(real_path):
        return False
    matches[0].undelete()
    return True


class _WindowsRecycledItem:
    def __init__(self, item, move_file):
        self.item = item
        self.move_file = move_file

    def original_filename(self):
        directory = self.item.ExtendedProperty('System.Recycle.DeletedFrom')
        filename = self.item.ExtendedProperty('System.FileName')
        if not directory or not filename or os.path.basename(filename) != filename:
            raise ValueError('Percorso originale non disponibile nel cestino.')
        return os.path.join(directory, filename)

    def contents(self):
        with open(self.item.Path, 'rb') as source:
            while chunk := source.read(1024 * 1024):
                yield chunk

    def undelete(self):
        target = self.original_filename()
        if os.path.lexists(target):
            raise FileExistsError(target)
        self.move_file(self.item.Path, target, rename_on_collision=True)
        if not os.path.lexists(target):
            raise OSError('Windows non ha ripristinato il percorso originale.')


def _restore_from_trash_windows(real_path: str, expected_hash=None, expected_size=None) -> bool:
    com_initialized = False
    try:
        import winshell
        import win32com.client
        result = ctypes.windll.ole32.CoInitialize(None)
        if result not in (0, 1):
            logger.error('Impossibile inizializzare il ripristino Windows: %s', result)
            return False
        com_initialized = True
        # System.FileName retains the extension even when Explorer hides it.
        recycle_bin = win32com.client.Dispatch('Shell.Application').NameSpace(10)
        items = (_WindowsRecycledItem(item, winshell.move_file) for item in recycle_bin.Items())
        return _restore_exact(items, real_path, expected_hash, expected_size)
    except ImportError:
        logger.error("Ripristino Windows non disponibile: installare winshell e pywin32.")
        return False
    except Exception:
        logger.exception("Errore durante il ripristino di %s", real_path)
        return False
    finally:
        if com_initialized:
            try:
                ctypes.windll.ole32.CoUninitialize()
            except Exception:
                logger.exception('Errore chiusura del componente Windows per il cestino.')
