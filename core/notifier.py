import asyncio
import httpx
import logging
from core.config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

log = logging.getLogger("bandi-monitor.notifier")

async def send_telegram_message(text: str) -> bool:
    """Invia un messaggio HTML via Telegram Bot API (async, con retry e gestione 429)."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        log.error("Token Telegram non configurati — controlla il file .env.")
        return False

    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }

    for attempt in range(1, 5):          # max 4 tentativi
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.post(api_url, json=payload)
            if resp.status_code == 200:
                log.info(f"Telegram ✓ — {text[:70]}…")
                await asyncio.sleep(0.4)  # evita flood limit su invii multipli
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

    log.error("Telegram — impossibile inviare il messaggio dopo i tentativi previsti.")
    return False
