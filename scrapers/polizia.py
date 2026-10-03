import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import POLIZIA_URLS, KEYWORDS_POLIZIA, KEYWORDS_POLIZIA_EXCLUDE, PAGE_TIMEOUT, ELEMENT_TIMEOUT
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import matches_keywords, excluded_by_keywords, is_recent
from core.js_snippets import JS_COLLECT_LINKS, JS_COLLECT_CARDS

log = logging.getLogger("bandi-monitor.polizia")

async def check_polizia_di_stato(page) -> None:
    target = "Polizia di Stato"

    for url in POLIZIA_URLS:
        try:
            log.info(f"[{target}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)

            try:
                await page.wait_for_selector(
                    "article, .concorso, .bando, [class*='card'], [class*='result'], [class*='item'], li, h2, h3",
                    timeout=ELEMENT_TIMEOUT,
                )
            except PlaywrightTimeoutError:
                log.warning(f"[{target}] Nessun elemento dinamico su {url} — provo comunque.")

            links_data = await page.evaluate(JS_COLLECT_LINKS)
            cards_data = await page.evaluate(JS_COLLECT_CARDS)

            seen_hrefs = set()
            all_items = []
            for item in links_data + cards_data:
                h = item.get("href", "")
                if h and h in seen_hrefs: continue
                seen_hrefs.add(h)
                all_items.append(item)

            found_any = False
            for item in all_items:
                title    = item.get("text", "").strip()
                href     = item.get("href", "").strip()
                date_str = item.get("dateStr", "").strip()

                if not title: continue
                if not matches_keywords(title, KEYWORDS_POLIZIA): continue
                if excluded_by_keywords(title, KEYWORDS_POLIZIA_EXCLUDE): continue
                if not is_recent(date_str, title): continue

                slug = re.sub(r'\s+', ' ', title.lower()[:120])
                identifier = f"polizia::{href or slug}"
                if is_alert_sent(identifier): continue

                found_any = True
                display_url = href if href else url
                msg = (
                    f"👮‍♂️ <b>Polizia di Stato — Nuovo Concorso/Bando</b>\n\n"
                    f"📌 <b>{title}</b>\n"
                    f"🔗 <a href='{display_url}'>{display_url}</a>\n\n"
                    f"#bandi #poliziadistato #concorsi #PS"
                )
                await send_telegram_message(msg)
                mark_alert_sent(identifier)

            if not found_any:
                log.info(f"[{target}] Nessun bando rilevante su {url}.")

        except PlaywrightTimeoutError:
            log.warning(f"[{target}] ⏱ Timeout su {url} — continuo con URL successivo.")
        except Exception as exc:
            log.error(f"[{target}] ❌ Errore su {url}: {exc} — continuo.")

        await asyncio.sleep(2)
