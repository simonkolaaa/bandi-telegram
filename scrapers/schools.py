import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import GOBETTI_URLS, KEYWORDS_GOBETTI, IC_CONFIG, KEYWORDS_IC, KEYWORDS_IC_EXCLUDE, PAGE_TIMEOUT
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import matches_keywords, excluded_by_keywords, is_recent
from core.js_snippets import JS_COLLECT_LINKS

log = logging.getLogger("bandi-monitor.schools")

async def check_gobetti(page) -> None:
    target = "ISISS Gobetti"
    for url in GOBETTI_URLS:
        try:
            log.info(f"[{target}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            items = await page.evaluate(JS_COLLECT_LINKS)

            for item in items:
                title    = item.get("text", "").strip()
                href     = item.get("href", "").strip()
                date_str = item.get("dateStr", "").strip()

                if not matches_keywords(title, KEYWORDS_GOBETTI): continue
                if not is_recent(date_str, title): continue

                slug = re.sub(r'\s+', ' ', title.lower()[:120])
                identifier = f"gobetti::{href or slug}"
                if is_alert_sent(identifier): continue

                msg = (
                    f"🏫 <b>ISISS Gobetti — Nuovo Bando/Avviso</b>\n\n"
                    f"📌 <b>{title}</b>\n"
                    f"🔗 <a href='{href}'>{href}</a>\n\n"
                    f"#bandi #gobetti #scuola"
                )
                await send_telegram_message(msg)
                mark_alert_sent(identifier)

        except PlaywrightTimeoutError:
            log.warning(f"[{target}] Timeout su {url} — salto.")
        except Exception as exc:
            log.error(f"[{target}] Errore su {url}: {exc}")

async def check_ic(page, cfg: dict) -> None:
    name  = cfg["name"]
    emoji = cfg["emoji"]
    for url in cfg["urls"]:
        try:
            log.info(f"[{name}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            items = await page.evaluate(JS_COLLECT_LINKS)

            for item in items:
                title    = item.get("text", "").strip()
                href     = item.get("href", "").strip()
                date_str = item.get("dateStr", "").strip()

                if not matches_keywords(title, KEYWORDS_IC): continue
                if excluded_by_keywords(title, KEYWORDS_IC_EXCLUDE): continue
                if not is_recent(date_str, title): continue

                slug = re.sub(r'\s+', ' ', title.lower()[:120])
                identifier = f"ic::{name}::{href or slug}"
                if is_alert_sent(identifier): continue

                msg = (
                    f"{emoji} <b>{name} — Nuovo Avviso/Interpello ATA</b>\n\n"
                    f"📌 <b>{title}</b>\n"
                    f"🔗 <a href='{href}'>{href}</a>\n\n"
                    f"#bandi #scuola #AT #B16 #interpello"
                )
                await send_telegram_message(msg)
                mark_alert_sent(identifier)
            break
        except PlaywrightTimeoutError:
            log.warning(f"[{name}] Timeout su {url} — provo URL alternativo.")
        except Exception as exc:
            log.error(f"[{name}] Errore su {url}: {exc}")

async def check_all_ic(page) -> None:
    for cfg in IC_CONFIG:
        await check_ic(page, cfg)
        await asyncio.sleep(2)
