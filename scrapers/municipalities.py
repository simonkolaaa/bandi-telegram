import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import COMUNI_CONFIG, KEYWORDS_COMUNI, PAGE_TIMEOUT
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import matches_keywords, is_recent
from core.js_snippets import JS_COLLECT_LINKS, JS_COLLECT_INTERNAL

log = logging.getLogger("bandi-monitor.comuni")

async def _scan_page_for_bandi(page, name: str, emoji: str, source_url: str) -> None:
    items = await page.evaluate(JS_COLLECT_LINKS)
    for item in items:
        title    = item.get("text", "").strip()
        href     = item.get("href", "").strip()
        date_str = item.get("dateStr", "").strip()

        if not matches_keywords(title, KEYWORDS_COMUNI): continue
        if not is_recent(date_str, title): continue

        slug = re.sub(r'\s+', ' ', title.lower()[:120])
        identifier = f"comune::{name}::{href or slug}"
        if is_alert_sent(identifier): continue

        msg = (
            f"{emoji} <b>{name} — Nuovo Bando/Avviso</b>\n\n"
            f"📌 <b>{title}</b>\n"
            f"🔗 <a href='{href}'>{href}</a>\n\n"
            f"#bandi #comune #concorsi"
        )
        await send_telegram_message(msg)
        mark_alert_sent(identifier)

async def check_comune(page, cfg: dict) -> None:
    name  = cfg["name"]
    emoji = cfg["emoji"]

    for url in cfg["urls"]:
        try:
            log.info(f"[{name}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            await _scan_page_for_bandi(page, name, emoji, url)

            internal = await page.evaluate(JS_COLLECT_INTERNAL)

            for link in internal[:4]:
                inner_url = link.get("href", "").strip()
                if not inner_url or inner_url == url: continue
                try:
                    log.info(f"[{name}] Sotto-sezione → {inner_url}")
                    await page.goto(inner_url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
                    await page.wait_for_timeout(1500)
                    await _scan_page_for_bandi(page, name, emoji, inner_url)
                except PlaywrightTimeoutError:
                    log.warning(f"[{name}] Timeout sotto-sezione {inner_url} — salto.")
                except Exception as exc:
                    log.error(f"[{name}] Errore sotto-sezione {inner_url}: {exc}")

            break

        except PlaywrightTimeoutError:
            log.warning(f"[{name}] Timeout su {url} — provo URL alternativo.")
        except Exception as exc:
            log.error(f"[{name}] Errore su {url}: {exc}")

async def check_all_comuni(page) -> None:
    for cfg in COMUNI_CONFIG:
        await check_comune(page, cfg)
        await asyncio.sleep(2)
