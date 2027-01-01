import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).parent.parent
DEFAULT_DATA_DIR = BASE_DIR / "data"
DEFAULT_DB_PATH = BASE_DIR / "bandi.db"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(dt: datetime | None = None) -> str:
    d = dt or _utc_now()
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    raw = ts.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(raw, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def atomic_write_json(path: Path, payload: dict) -> None:
    """Scrittura atomica di un JSON tramite file temporaneo .tmp + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp_path, path)


class StateManager:
    """
    Gestore stato JSON leggero per GitHub Actions (branch orfano `bot-state`):
      - data/sent_alerts.json : archivio deduplicazione bandi già inviati
      - data/health.json      : telemetria target, cooldown alert tecnici e heartbeat settimanale
    """

    def __init__(self, data_dir: Path | str = DEFAULT_DATA_DIR, read_only: bool = False):
        self.data_dir = Path(data_dir)
        self.sent_path = self.data_dir / "sent_alerts.json"
        self.health_path = self.data_dir / "health.json"
        self.read_only = read_only

        self._alerts: dict[str, dict] = {}
        self._health: dict = {
            "version": 1,
            "last_weekly_heartbeat_at": None,
            "last_cycle_at": None,
            "targets": {},
        }
        self._dirty_alerts = False
        self._dirty_health = False
        self.load()

    def load(self) -> None:
        if self.sent_path.exists():
            with open(self.sent_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict) and isinstance(raw.get("alerts"), dict):
                self._alerts = raw["alerts"]
            elif isinstance(raw, list):
                self._alerts = {
                    str(item["id"]): {
                        "sent_at": item.get("sent_at", ""),
                        "title": item.get("title", ""),
                    }
                    for item in raw
                    if isinstance(item, dict) and item.get("id")
                }
            elif isinstance(raw, dict):
                self._alerts = raw

        if self.health_path.exists():
            with open(self.health_path, "r", encoding="utf-8") as fh:
                raw_h = json.load(fh)
            if isinstance(raw_h, dict):
                self._health.update(raw_h)
                if not isinstance(self._health.get("targets"), dict):
                    self._health["targets"] = {}

    @property
    def alert_count(self) -> int:
        return len(self._alerts)

    def is_alert_sent(self, alert_id: str) -> bool:
        return alert_id in self._alerts

    def mark_alert_sent(self, alert_id: str, title: str = "", sent_at: str | None = None) -> None:
        if alert_id in self._alerts:
            return
        self._alerts[alert_id] = {
            "sent_at": sent_at or _iso_utc(),
            "title": (title or "")[:200],
        }
        self._dirty_alerts = True

    def get_target_health(self, target_key: str) -> dict:
        entry = self._health["targets"].get(target_key)
        if not isinstance(entry, dict):
            entry = {
                "last_ok_at": None,
                "consecutive_failures": 0,
                "last_error": None,
                "last_raw_count": 0,
                "last_alert_at": None,
                "last_failure_alert_at": None,
            }
            self._health["targets"][target_key] = entry
        return entry

    def record_target_result(
        self,
        target_key: str,
        *,
        ok: bool,
        raw_count: int = 0,
        new_alerts: int = 0,
        error: str | None = None,
        now: datetime | None = None,
    ) -> dict:
        now_iso = _iso_utc(now)
        entry = self.get_target_health(target_key)
        entry["last_raw_count"] = int(raw_count)

        if ok:
            entry["last_ok_at"] = now_iso
            entry["consecutive_failures"] = 0
            entry["last_error"] = None
        else:
            entry["consecutive_failures"] = int(entry.get("consecutive_failures", 0)) + 1
            entry["last_error"] = (error or "Errore sconosciuto")[:300]

        if new_alerts > 0:
            entry["last_alert_at"] = now_iso

        self._health["last_cycle_at"] = now_iso
        self._dirty_health = True
        return entry

    def should_send_failure_alert(
        self,
        target_key: str,
        *,
        threshold: int = 3,
        cooldown_hours: int = 24,
        now: datetime | None = None,
    ) -> bool:
        entry = self.get_target_health(target_key)
        if int(entry.get("consecutive_failures", 0)) < threshold:
            return False
        last_sent = _parse_iso(entry.get("last_failure_alert_at"))
        if last_sent is None:
            return True
        ref = now or _utc_now()
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        return (ref - last_sent) >= timedelta(hours=cooldown_hours)

    def mark_failure_alert_sent(self, target_key: str, now: datetime | None = None) -> None:
        entry = self.get_target_health(target_key)
        entry["last_failure_alert_at"] = _iso_utc(now)
        self._dirty_health = True

    def should_send_weekly_heartbeat(
        self,
        *,
        now: datetime | None = None,
        min_days: int = 7,
        target_weekday: int = 0,  # 0 = Lunedì
    ) -> bool:
        """
        True se è il giorno stabilito (default Lunedì) e sono passati almeno `min_days`
        giorni dall'ultimo heartbeat settimanale (o non è mai stato inviato).
        """
        ref = now or _utc_now()
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        if ref.weekday() != target_weekday:
            return False
        last_hb = _parse_iso(self._health.get("last_weekly_heartbeat_at"))
        if last_hb is None:
            return True
        return (ref - last_hb) >= timedelta(days=min_days)

    def mark_weekly_heartbeat_sent(self, now: datetime | None = None) -> None:
        self._health["last_weekly_heartbeat_at"] = _iso_utc(now)
        self._dirty_health = True

    def get_last_cycle_at(self) -> datetime | None:
        return _parse_iso(self._health.get("last_cycle_at"))

    def save(self, force: bool = False) -> None:
        if self.read_only:
            return
        if self._dirty_alerts or force or not self.sent_path.exists():
            atomic_write_json(
                self.sent_path,
                {
                    "version": 1,
                    "count": len(self._alerts),
                    "alerts": self._alerts,
                },
            )
            self._dirty_alerts = False
        if self._dirty_health or force or not self.health_path.exists():
            atomic_write_json(self.health_path, self._health)
            self._dirty_health = False


def migrate_sqlite_to_json(
    db_path: Path | str = DEFAULT_DB_PATH,
    data_dir: Path | str = DEFAULT_DATA_DIR,
) -> tuple[int, int]:
    """
    Migrazione una tantum da `bandi.db` (sola lettura) a `data/sent_alerts.json` + `data/health.json`.
    Restituisce (record_letti_da_sqlite, totale_record_in_json).
    """
    db_file = Path(db_path)
    if not db_file.exists():
        raise FileNotFoundError(f"Database SQLite non trovato: {db_file}")

    state = StateManager(data_dir=data_dir, read_only=False)
    conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT alert_id, sent_at FROM sent_alerts ORDER BY id ASC").fetchall()
        for alert_id, sent_at in rows:
            dt = _parse_iso(sent_at)
            state.mark_alert_sent(
                str(alert_id),
                title="",
                sent_at=_iso_utc(dt) if dt else _iso_utc(),
            )

        # Porta anche l'eventuale ultimo timestamp ciclo in health.json
        try:
            cur = conn.execute("SELECT value FROM system_state WHERE key = 'last_cycle_ts'")
            row = cur.fetchone()
            if row and row[0]:
                ts_dt = datetime.fromtimestamp(float(row[0]), tz=timezone.utc)
                state._health["last_cycle_at"] = _iso_utc(ts_dt)
                state._dirty_health = True
        except sqlite3.OperationalError:
            pass
    finally:
        conn.close()

    state.save(force=True)
    return len(rows), state.alert_count


if __name__ == "__main__":
    src_count, dst_count = migrate_sqlite_to_json()
    print(f"Migrazione completata: {src_count} record letti da bandi.db -> {dst_count} record in data/sent_alerts.json")
