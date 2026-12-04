import os
import re

from backend.config import cfg


def canonical(path):
    return os.path.normcase(os.path.abspath(path))


def technical_folder(path):
    """Nome della cartella tecnica nel percorso (node_modules, AppData, cache...), se c'e."""
    for part in re.split(r'[\\/]+', path):
        if part.casefold() in cfg.TECHNICAL_FOLDERS:
            return part
    return None


class ProtectionRules:
    def __init__(self, conn):
        """Unisce le eccezioni dell'utente alle protezioni del programma.

        I dati interni restano visibili nella misurazione dello spazio, ma non
        sono candidati alla pulizia: cancellare il DB mentre e aperto non e sicuro.
        """
        self.names = set()
        self.paths = {canonical(str(cfg.DB_PATH) + suffix) for suffix in ('', '-wal', '-shm', '-journal')}
        self.paths.add(canonical(cfg.SCAN_SETTINGS_PATH))
        # Anche il programma stesso (codice, ambiente Python, node_modules) puo trovarsi
        # dentro Documenti o Download: non deve mai diventare un candidato alla pulizia.
        self.folders = [canonical(cfg.BACKUP_DIR), canonical(cfg.LOG_DIR), canonical(cfg.APP_DIR)]
        for row in conn.execute('SELECT name, type, real_path FROM exceptions'):
            if row['real_path']:
                path = canonical(row['real_path'])
                self.paths.add(path)
                if row['type'] == 'FOLDER':
                    self.folders.append(path)
            # Un percorso preciso non protegge altri file che hanno solo lo stesso nome.
            if row['name'] and not row['real_path']:
                self.names.add(os.path.normcase(row['name']))

    def matches(self, path, name=None, consider_contents=True):
        if not path:
            return bool(name and os.path.normcase(name) in self.names)
        name = os.path.normcase(name or os.path.basename(os.path.normpath(path)))
        path = canonical(path)
        if technical_folder(path):
            return True
        if path in self.paths or name in self.names or name.removesuffix('.app').strip() in self.names:
            return True
        for folder in self.folders:
            try:
                common = os.path.commonpath([path, folder])
                # Anche la cartella madre va protetta, altrimenti sposterebbe il contenuto.
                if common == folder or (consider_contents and common == path):
                    return True
            except ValueError:
                continue
        if consider_contents:
            for protected in self.paths:
                try:
                    if os.path.commonpath([path, protected]) == path:
                        return True
                except ValueError:
                    continue
        return False
