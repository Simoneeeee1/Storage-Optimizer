import os
import stat
from dataclasses import dataclass


@dataclass(frozen=True)
class Access:
    state: str
    reason: str = ''


def online_only(metadata):
    flags = getattr(metadata, 'st_file_attributes', 0)
    return bool(flags & (getattr(stat, 'FILE_ATTRIBUTE_OFFLINE', 0x1000)
                         | getattr(stat, 'FILE_ATTRIBUTE_RECALL_ON_OPEN', 0x40000)
                         | getattr(stat, 'FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS', 0x400000)))


def readable_directory(path):
    try:
        with os.scandir(path) as entries:
            next(entries, None)
        return Access('available')
    except PermissionError:
        return Access('unavailable', 'Accesso negato alla cartella.')
    except OSError:
        return Access('unavailable', 'Cartella o disco non disponibile. Ricollegalo e riprova.')


def containing_root(path, targets):
    path = os.path.normcase(os.path.abspath(path))
    for target in sorted(targets, key=len, reverse=True):
        root = os.path.normcase(os.path.abspath(target))
        try:
            if path != root and os.path.commonpath([path, root]) == root:
                return target
        except ValueError:
            continue
    return None


def file_access(path, targets=None):
    """Distingue l'assenza confermata da un percorso non verificabile.

    Non deduciamo una cancellazione da exists=False: anche un disco scollegato
    o un errore di permessi possono produrre lo stesso risultato.
    """
    if targets is not None:
        root = containing_root(path, targets)
        if not root:
            return Access('out_of_scope', 'Percorso fuori dalle cartelle configurate.')
        root_access = readable_directory(root)
        if root_access.state != 'available':
            return root_access
    try:
        metadata = os.stat(path, follow_symlinks=False)
    except FileNotFoundError:
        parent = readable_directory(os.path.dirname(os.path.abspath(path)))
        if parent.state != 'available':
            return parent
        return Access('missing', 'File assente da una cartella raggiungibile.')
    except OSError:
        return Access('unavailable', 'File non accessibile. Nessuna operazione eseguita.')
    if online_only(metadata):
        return Access('online_only', 'File disponibile solo online: rendilo disponibile sul dispositivo prima di analizzarlo.')
    return Access('available')
