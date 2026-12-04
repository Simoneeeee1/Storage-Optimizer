from pathlib import Path
import os
import sys
from backend.scan_settings import load_settings, default_scan_folders

BASE_DIR = Path(__file__).parent.parent
# App per utenti (StorageOptimizer.exe): il codice sta in una cartella interna
# che puo essere di sola lettura, quindi database, log e backup vanno nel
# profilo dell'utente. Da sorgente restano nella cartella del progetto.
FROZEN = getattr(sys, 'frozen', False)
DATA_ROOT = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'StorageOptimizer' if FROZEN else BASE_DIR

class Config:
    # Avvio prudente: la modalità reale va abilitata consapevolmente.
    DRY_RUN: bool = True
    AUTO_DELETE_EXPIRED: bool = False
    SCAN_TIMEZONE: str = os.environ.get('STORAGE_OPTIMIZER_TIMEZONE', 'Europe/Rome')

    APP_DIR:  Path = Path(sys.executable).parent if FROZEN else BASE_DIR
    FRONTEND_DIST: Path = BASE_DIR / "frontend" / "dist"
    DB_PATH:  Path = DATA_ROOT / "data" / "system_transparency.db"
    LOG_DIR:  Path = DATA_ROOT / "log"
    BACKUP_DIR: Path = DATA_ROOT / "backups"

    ALLOWED_ORIGINS: list[str] = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        # Interfaccia compilata servita direttamente dal backend.
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]

    SCAN_TARGETS: list[str] = default_scan_folders()
    FILE_THRESHOLD_DAYS: int   = 120
    MIN_SIZE_GB:         float = 0.01
    RECURSIVE:           bool  = False
    CLEANUP_BATCH_SIZE:  int   = 500
    # Cartelle tecniche: mai proposte ne trattate come duplicati, a qualsiasi profondita.
    # Contengono file di programmi, ambienti di sviluppo e cache, non documenti dell'utente.
    TECHNICAL_FOLDERS: frozenset = frozenset({
        'node_modules', '__pycache__', '.git', '.svn', '.hg', '.venv', 'venv', '.tox', 'site-packages',
        'appdata', '$recycle.bin', 'system volume information', 'cache', 'caches', '.cache',
        '.npm', '.gradle', '.m2', '.nuget',
    })

cfg = Config()

cfg.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
cfg.LOG_DIR.mkdir(parents=True, exist_ok=True)
cfg.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
cfg.SCAN_SETTINGS_PATH = cfg.DB_PATH.parent / "scan_settings.json"
_default_targets = [path for path in cfg.SCAN_TARGETS if os.path.isdir(path)]
_scan_settings = load_settings(cfg.SCAN_SETTINGS_PATH, _default_targets, cfg.MIN_SIZE_GB * 1024, cfg.RECURSIVE)
cfg.SCAN_TARGETS = _scan_settings["folders"]
cfg.MIN_SIZE_GB = _scan_settings["min_size_mb"] / 1024
cfg.DRY_RUN = _scan_settings["dry_run"]
cfg.RECURSIVE = _scan_settings["recursive"]
