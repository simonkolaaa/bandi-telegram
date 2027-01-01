import asyncio
import logging
from datetime import datetime
import httpx

from core.config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
from core.helpers import escape_html

log = logging.getLogger("bandi-monitor.notifier")


async def send_telegram_message(
    text: str,
    client: httpx.AsyncClient | None = None,
) -> bool:
    """Invia un messaggio HTML via Telegram Bot API (async, con retry e gestione 429)."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        log.error("Token Telegram non configurati — controlla le variabili d'ambiente / Secrets.")
        return False

    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=20)
    try:
        for attempt in range(1, 5):
            try:
                resp = await http.post(api_url, json=payload)
                if resp.status_code == 200:
                    log.info(f"Telegram ✓ — {text[:70]}…")
                    await asyncio.sleep(0.4)
                    return True
                if resp.status_code == 429:
                    retry_after = 5
                    try:
                        retry_after = int(resp.json().get("parameters", {}).get("retry_after", 5))
                    except Exception:
                        pass
                    log.warning(f"Telegram rate limit (429): attendo {retry_after}s...")
                    await asyncio.sleep(retry_after + 1)
                    continue
                log.warning(f"Telegram HTTP {resp.status_code} (tentativo {attempt}): {resp.text[:200]}")
            except httpx.RequestError as exc:
                log.warning(f"Telegram errore di rete (tentativo {attempt}): {exc}")
            await asyncio.sleep(3 * attempt)
    finally:
        if owns_client:
            await http.aclose()

    log.error("Telegram — impossibile inviare il messaggio dopo i tentativi previsti.")
    return False


def format_cycle_summary(
    rows: list[dict],
    total_sent: int,
    now_dt: datetime | None = None,
) -> str:
    dt = now_dt or datetime.now()
    lines = [f"📊 <b>Riepilogo Bandi Monitor — {dt.strftime('%d/%m/%Y %H:%M')}</b>", ""]
    for row in rows:
        if not row["ok"]:
            icon = "🔴"
        elif row["sent"] > 0:
            icon = "🟢"
        else:
            icon = "⚪"
        lines.append(
            f"{icon} {escape_html(row['label'])}: <b>{row['sent']}</b> nuovi "
            f"(<i>{row['filtered']} filtrati / {row['raw']} grezzi</i>)"
        )
    lines.append("")
    if total_sent == 0:
        lines.append("<i>Nessun nuovo bando pubblicato rispetto all'ultimo controllo.</i>")
    else:
        lines.append(f"✅ <b>Totale nuovi bandi notificati: {total_sent}</b>")
    return "\n".join(lines)


def format_failure_alert(target_label: str, failures: int, last_error: str) -> str:
    return (
        f"⚠️ <b>Alert Tecnico Bandi Monitor</b>\n\n"
        f"Target: <b>{escape_html(target_label)}</b>\n"
        f"Fallimenti consecutivi: <b>{failures}</b>\n"
        f"Ultimo errore: <code>{escape_html((last_error or 'n/d')[:260])}</code>\n\n"
        f"<i>Prossimo alert su questo target silenziato per 24 ore.</i>"
    )


def format_weekly_heartbeat(active_count: int, total_targets: int, total_sent_db: int) -> str:
    return (
        f"💚 <b>Heartbeat Settimanale — Bandi Monitor</b>\n\n"
        f"Stato monitoraggio: <b>{active_count}/{total_targets} target attivi</b>\n"
        f"Archivio deduplicazione: <b>{total_sent_db}</b> bandi registrati\n"
        f"<i>Nessuna azione richiesta: i nuovi bandi arriveranno automaticamente appena pubblicati.</i>"
    )
