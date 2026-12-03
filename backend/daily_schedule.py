from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from backend.config import cfg

DAILY_DDL = """
-- La coppia fuso/giorno prenota il tentativo giornaliero anche dopo un riavvio.
-- Lo scheduler in memoria, da solo, non ricorderebbe le esecuzioni precedenti.
CREATE TABLE IF NOT EXISTS daily_scans (
    timezone TEXT NOT NULL, day TEXT NOT NULL, status TEXT NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT,
    PRIMARY KEY(timezone, day)
);
"""


def due_day(now=None):
    now = now or datetime.now(ZoneInfo(cfg.SCAN_TIMEZONE))
    now = now.astimezone(ZoneInfo(cfg.SCAN_TIMEZONE))
    return (now.date() - timedelta(days=1) if now.hour < 1 else now.date()).isoformat()


def claim_daily(conn, now=None):
    day = due_day(now)
    if conn.execute('SELECT 1 FROM daily_scans WHERE timezone=? AND day=?', (cfg.SCAN_TIMEZONE, day)).fetchone():
        return None
    cursor = conn.execute("""INSERT OR IGNORE INTO daily_scans(timezone,day,status,started_at)
        VALUES (?,?,'running',?)""", (cfg.SCAN_TIMEZONE, day, datetime.now().isoformat()))
    conn.commit()
    return day if cursor.rowcount else None


def finish_daily(conn, day=None, status='completed', now=None):
    day = day or due_day(now)
    stamp = datetime.now().isoformat()
    conn.execute("""INSERT INTO daily_scans(timezone,day,status,started_at,finished_at) VALUES (?,?,?,?,?)
        ON CONFLICT(timezone,day) DO UPDATE SET status=excluded.status,finished_at=excluded.finished_at""",
        (cfg.SCAN_TIMEZONE, day, status, stamp, stamp))
    conn.commit()


def seed_existing_scan(conn):
    row = conn.execute("SELECT finished_at FROM space_runs WHERE state='completed' ORDER BY id DESC LIMIT 1").fetchone()
    if row and row['finished_at']:
        day = due_day(datetime.fromisoformat(row['finished_at']))
        conn.execute("""INSERT OR IGNORE INTO daily_scans(timezone,day,status,started_at,finished_at)
            VALUES (?,?,'completed',?,?)""", (cfg.SCAN_TIMEZONE, day, row['finished_at'], row['finished_at']))
        conn.commit()
