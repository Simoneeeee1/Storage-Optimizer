import json
import logging
import math
import os
import tempfile
import stat
from pathlib import Path


def normalize_folder_path(folder: str) -> str:
    return os.path.normpath(os.path.expanduser(os.path.expandvars(folder.strip().strip('"'))))


def folder_problem(folder: str) -> str | None:
    path = normalize_folder_path(folder)
    if not os.path.isabs(path):
        return "Specifica il percorso completo della cartella."
    try:
        with os.scandir(path):
            pass
    except FileNotFoundError:
        return "Cartella non trovata."
    except NotADirectoryError:
        return "Il percorso indica un file, non una cartella."
    except PermissionError:
        return "Accesso negato da Windows."
    except OSError:
        return "Cartella non disponibile o non leggibile."
    return None


def is_folder_link(entry) -> bool:
    if entry.is_symlink():
        return True
    # Legacy Windows junctions can deny access even when their target is readable.
    if os.name == "nt":
        metadata = entry.stat(follow_symlinks=False)
        return getattr(metadata, "st_reparse_tag", None) == stat.IO_REPARSE_TAG_MOUNT_POINT
    return False


def normalize_folders(folders: list[str]) -> list[str]:
    if not 1 <= len(folders) <= 50:
        raise ValueError("Seleziona da 1 a 50 cartelle.")
    normalized = []
    seen = set()
    for folder in folders:
        path = normalize_folder_path(folder)
        problem = folder_problem(path)
        if problem:
            raise ValueError(f"{problem} Percorso: {path}")
        key = os.path.normcase(path)
        if key not in seen:
            normalized.append(path)
            seen.add(key)
    return normalized


def load_settings(path: Path, defaults: list[str], default_min_size_mb: float, default_recursive: bool = False) -> dict:
    fallback = {"folders": list(defaults), "min_size_mb": default_min_size_mb, "dry_run": True, "recursive": default_recursive}
    if not path.exists():
        return fallback
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        folders = data["folders"]
        if not isinstance(folders, list) or not folders or not all(isinstance(p, str) and os.path.isabs(p) for p in folders):
            raise ValueError("Elenco cartelle non valido")
        # Un disco scollegato non deve far perdere le cartelle gia scelte.
        minimum = data.get("min_size_mb", default_min_size_mb)
        if type(minimum) not in (int, float) or not math.isfinite(minimum) or minimum < 0:
            raise ValueError("Dimensione minima non valida")
        dry_run = data.get("dry_run", True)
        if type(dry_run) is not bool:
            raise ValueError("Modalita non valida")
        recursive = data.get("recursive", default_recursive)
        if type(recursive) is not bool:
            raise ValueError("Scelta sottocartelle non valida")
        return {"folders": folders, "min_size_mb": minimum, "dry_run": dry_run, "recursive": recursive}
    except (OSError, ValueError, KeyError, TypeError):
        logging.getLogger(__name__).warning("Impostazioni scansione non leggibili, uso le cartelle predefinite.")
        return fallback


def save_settings(path: Path, folders: list[str], min_size_mb: float, dry_run: bool = True, recursive: bool = False) -> None:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            json.dump({"folders": folders, "min_size_mb": min_size_mb, "dry_run": dry_run, "recursive": recursive}, temporary, indent=2)
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def default_scan_folders() -> list[str]:
    home = os.path.expanduser("~")
    locations = {name: os.path.join(home, name) for name in ("Downloads", "Documents", "Desktop")}
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                for name, value in (("Downloads", "{374DE290-123F-4565-9164-39C4925E467B}"), ("Documents", "Personal"), ("Desktop", "Desktop")):
                    try:
                        locations[name] = os.path.expandvars(winreg.QueryValueEx(key, value)[0])
                    except OSError:
                        pass
        except OSError:
            pass
    return list(dict.fromkeys(os.path.normpath(path) for path in locations.values() if os.path.isdir(path)))


