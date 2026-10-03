import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import USP_URLS, KEYWORDS_USP, PAGE_TIMEOUT
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import matches_keywords, is_recent
from core.js_snippets import JS_COLLECT_LINKS

log = logging.getLogger("bandi-monitor.usp")

async def check_usp_rimini(page) -> None:
    target = "USP Rimini"

    for url in USP_URLS:
        try:
            log.info(f"[{target}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            items = await page.evaluate(JS_COLLECT_LINKS)

            for item in items:
                title    = item.get("text", "").strip()
                href     = item.get("href", "").strip()
                date_str = item.get("dateStr", "").strip()

                if not matches_keywords(title, KEYWORDS_USP):
                    continue

                if not is_recent(date_str, title):
                    log.info(f"[{target}] SKIP (troppo vecchio): {title[:80]}")
                    continue

                slug = re.sub(r'\s+', ' ', title.lower()[:120])
                identifier = f"usp::{slug}"
                if is_alert_sent(identifier):
                    continue

                msg = (
                    f"🎓 <b>USP Rimini — Nuovo Avviso/Interpello</b>\n\n"
                    f"📌 <b>{title}</b>\n"
                    f"🔗 <a href='{href}'>{href}</a>\n\n"
                    f"#usp #interpello #scuola #rimini"
                )
                await send_telegram_message(msg)
                mark_alert_sent(identifier)

        except PlaywrightTimeoutError:
            log.warning(f"[{target}] Timeout su {url} — salto.")
        except Exception as exc:
            log.error(f"[{target}] Errore su {url}: {exc}")
