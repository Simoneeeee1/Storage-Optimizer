from pathlib import Path
import os
from backend.scan_settings import load_settings, default_scan_folders

BASE_DIR = Path(__file__).parent.parent

class Config:
    # Avvio prudente: la modalità reale va abilitata consapevolmente.
    DRY_RUN: bool = True
    AUTO_DELETE_EXPIRED: bool = False
    SCAN_TIMEZONE: str = os.environ.get('STORAGE_OPTIMIZER_TIMEZONE', 'Europe/Rome')

    APP_DIR:  Path = BASE_DIR
    DB_PATH:  Path = BASE_DIR / "data" / "system_transparency.db"
    LOG_DIR:  Path = BASE_DIR / "log"
    BACKUP_DIR: Path = BASE_DIR / "backups"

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
