import sqlite3
from pathlib import Path
from datetime import datetime

DB_PATH = Path(__file__).parent.parent / "bandi.db"

def get_connection():
    return sqlite3.connect(DB_PATH)

def init_db():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sent_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id TEXT UNIQUE NOT NULL,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS system_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        conn.commit()


def is_alert_sent(alert_id: str) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("SELECT 1 FROM sent_alerts WHERE alert_id = ?", (alert_id,))
        return cursor.fetchone() is not None


def mark_alert_sent(alert_id: str):
    with get_connection() as conn:
        conn.execute("INSERT OR IGNORE INTO sent_alerts (alert_id) VALUES (?)", (alert_id,))
        conn.commit()


def get_last_cycle_ts() -> float:
    with get_connection() as conn:
        cursor = conn.execute("SELECT value FROM system_state WHERE key = 'last_cycle_ts'")
        row = cursor.fetchone()
        if row and row[0]:
            try:
                return float(row[0])
            except ValueError:
                return 0.0
        return 0.0


def set_last_cycle_ts(ts: float) -> None:
    with get_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO system_state (key, value) VALUES ('last_cycle_ts', ?)",
            (str(ts),),
        )
        conn.commit()

init_db()
