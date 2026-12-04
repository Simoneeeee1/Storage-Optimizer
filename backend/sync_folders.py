"""Cartelle sincronizzate con il cloud (OneDrive e simili).

Spostare nel cestino un file sincronizzato lo elimina anche online e dagli altri
dispositivi collegati: l'interfaccia lo segnala prima di ogni operazione reale.
"""
import os

# Variabili impostate dal client OneDrive di Windows (personale e aziendale).
_ONEDRIVE_VARIABLES = ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial')
# Nomi di cartella usati dai client di sincronizzazione, es. "OneDrive - Azienda".
_PROVIDER_PREFIXES = (('onedrive', 'OneDrive'), ('dropbox', 'Dropbox'), ('google drive', 'Google Drive'),
                      ('icloud drive', 'iCloud Drive'), ('iclouddrive', 'iCloud Drive'))


def _key(path):
    return os.path.normcase(os.path.abspath(path)).rstrip('\\/')


def _inside(path, root):
    path, root = _key(path), _key(root)
    return path == root or path.startswith(root + os.sep)


def sync_roots():
    roots = {}
    for variable in _ONEDRIVE_VARIABLES:
        value = os.environ.get(variable)
        if value and os.path.isdir(value):
            roots.setdefault(_key(value), (os.path.abspath(value), 'OneDrive'))
    return list(roots.values())


def provider_for(path, roots=None):
    for root, provider in (sync_roots() if roots is None else roots):
        if _inside(path, root):
            return provider
    for part in os.path.abspath(path).replace('\\', '/').split('/'):
        name = part.casefold()
        for prefix, provider in _PROVIDER_PREFIXES:
            if name.startswith(prefix):
                return provider
    return None


def sync_report(targets, recursive):
    """Per ogni cartella analizzata: se e sincronizzata o (con le sottocartelle) ne contiene una."""
    roots = sync_roots()
    folders = {}
    prefixes = [{'path': root, 'provider': provider} for root, provider in roots]
    for target in targets:
        provider = provider_for(target, roots)
        if provider:
            folders[target] = {'provider': provider, 'inside': True}
            if not any(_inside(target, item['path']) for item in prefixes):
                prefixes.append({'path': os.path.abspath(target), 'provider': provider})
        elif recursive:
            for root, root_provider in roots:
                if _inside(root, target):
                    folders[target] = {'provider': root_provider, 'inside': False}
                    break
    return {'folders': folders, 'prefixes': prefixes}
