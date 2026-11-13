import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import (
    POLIZIA_URLS,
    KEYWORDS_POLIZIA,
    KEYWORDS_POLIZIA_EXCLUDE,
    GEO_RIMINI_TERMS,
    PAGE_TIMEOUT,
    ELEMENT_TIMEOUT,
)
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import (
    excluded_by_keywords,
    find_matching_keywords,
    format_telegram_alert,
    is_navigation_noise,
    is_recent,
)
from core.js_snippets import JS_COLLECT_LINKS, JS_COLLECT_CARDS

log = logging.getLogger("bandi-monitor.polizia")


async def check_polizia_di_stato(page) -> int:
    target = "Polizia di Stato"
    sent = 0

    for url in POLIZIA_URLS:
        try:
            log.info(f"[{target}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            try:
                await page.wait_for_selector(
                    "article, .concorso, .bando, [class*='card'], [class*='result'], [class*='item'], li, h2, h3",
                    timeout=ELEMENT_TIMEOUT,
                )
            except PlaywrightTimeoutError:
                log.warning(f"[{target}] Nessun elemento dinamico su {url} — provo comunque.")

            links_data = await page.evaluate(JS_COLLECT_LINKS)
            cards_data = await page.evaluate(JS_COLLECT_CARDS)

            seen_keys = set()
            all_items = []
            for item in links_data + cards_data:
                h = (item.get("href") or "").strip()
                t = re.sub(r"\s+", " ", (item.get("text") or "").strip().lower())[:100]
                if (h and h in seen_keys) or (t and t in seen_keys):
                    continue
                if h:
                    seen_keys.add(h)
                if t:
                    seen_keys.add(t)
                all_items.append(item)

            found_any = False
            for item in all_items:
                title    = (item.get("text") or "").strip()
                href     = (item.get("href") or "").strip()
                date_str = (item.get("dateStr") or "").strip()

                if is_navigation_noise(title, href):
                    continue
                if excluded_by_keywords(title, KEYWORDS_POLIZIA_EXCLUDE):
                    continue
                # Filtra solo bandi che riguardano la Provincia di Rimini / territorio locale
                if not find_matching_keywords(f"{title} {date_str}", GEO_RIMINI_TERMS):
                    continue
                matched = find_matching_keywords(title, KEYWORDS_POLIZIA)
                if not matched:
                    continue
                if not is_recent(date_str, title):
                    continue

                slug = re.sub(r"\s+", " ", title.lower()[:120])
                identifier = f"polizia::{href or slug}"
                if is_alert_sent(identifier):
                    continue

                found_any = True
                display_url = href if href else url
                msg = format_telegram_alert(
                    header="Polizia di Stato — Nuovo Concorso/Bando",
                    emoji="👮‍♂️",
                    title=title,
                    href=display_url,
                    matched_kw=matched,
                    date_str=date_str,
                    hashtags="#bandi #poliziadistato #concorsi #PS",
                )
                await send_telegram_message(msg)
                mark_alert_sent(identifier)
                sent += 1
                log.info(f"[{target}] ✅ Notificato: {title[:80]}")

            if not found_any:
                log.info(f"[{target}] Nessun bando nuovo rilevante su {url}.")

        except PlaywrightTimeoutError:
            log.warning(f"[{target}] ⏱ Timeout su {url} — continuo con URL successivo.")
        except Exception as exc:
            log.error(f"[{target}] ❌ Errore su {url}: {exc} — continuo.")

        await asyncio.sleep(1.5)

    return sent
