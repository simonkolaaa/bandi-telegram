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
        conn.commit()

def is_alert_sent(alert_id: str) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("SELECT 1 FROM sent_alerts WHERE alert_id = ?", (alert_id,))
        return cursor.fetchone() is not None

def mark_alert_sent(alert_id: str):
    with get_connection() as conn:
        conn.execute("INSERT OR IGNORE INTO sent_alerts (alert_id) VALUES (?)", (alert_id,))
        conn.commit()

init_db()
