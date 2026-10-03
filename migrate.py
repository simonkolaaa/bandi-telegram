import json
from pathlib import Path
import sys

# Aggiungi cartella corrente al path per poter importare core.db
sys.path.append(str(Path(__file__).parent))

from core.db import mark_alert_sent

JSON_PATH = Path(__file__).parent / "sent_alerts.json"

if not JSON_PATH.exists():
    print("Nessun file sent_alerts.json trovato.")
    sys.exit(0)

with open(JSON_PATH, "r", encoding="utf-8") as f:
    data = json.load(f)

sent_list = data.get("sent", [])
for alert_id in sent_list:
    mark_alert_sent(alert_id)

print(f"Migrati {len(sent_list)} avvisi nel database SQLite bandi.db.")
