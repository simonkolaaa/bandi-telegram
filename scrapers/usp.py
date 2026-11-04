import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import USP_FEEDS, USP_URLS, KEYWORDS_USP, PAGE_TIMEOUT
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import (
    fetch_rss_items,
    find_matching_keywords,
    format_telegram_alert,
    is_navigation_noise,
    is_recent,
)
from core.js_snippets import JS_COLLECT_LINKS

log = logging.getLogger("bandi-monitor.usp")


async def _process_usp_items(items: list[dict], target: str) -> int:
    sent = 0
    for item in items:
        title    = (item.get("title") or item.get("text") or "").strip()
        href     = (item.get("href") or "").strip()
        date_str = (item.get("dateStr") or "").strip()
        content  = (item.get("content") or "").strip()

        if is_navigation_noise(title, href):
            continue

        # Se proviene dal sito regionale generale (www.istruzioneer.gov.it),
        # verifica che riguardi Rimini o sia un interpello/bando di interesse
        search_blob = f"{title} {content}"
        matched = find_matching_keywords(search_blob, KEYWORDS_USP)
        if not matched:
            continue

        if "www.istruzioneer.gov.it" in href and "rn.istruzioneer.gov.it" not in href:
            if "rimini" not in search_blob.lower() and not find_matching_keywords(title, ["B-16", "B16", "ADSS", "Interpello"]):
                continue

        if not is_recent(date_str, title):
            log.debug(f"[{target}] SKIP (troppo vecchio): {title[:80]}")
            continue

        slug = re.sub(r"\s+", " ", title.lower()[:120])
        identifier = f"usp::{slug}"
        if is_alert_sent(identifier):
            continue

        msg = format_telegram_alert(
            header="USP Rimini — Nuovo Avviso/Interpello",
            emoji="🎓",
            title=title,
            href=href,
            matched_kw=matched,
            date_str=date_str,
            preview=content,
            hashtags="#usp #interpello #scuola #rimini",
        )
        await send_telegram_message(msg)
        mark_alert_sent(identifier)
        sent += 1
        log.info(f"[{target}] ✅ Notificato: {title[:80]}")
    return sent


async def check_usp_rimini(page) -> int:
    target = "USP Rimini"
    sent = 0

    # 1. Lettura veloce Feed RSS (stile school-feed-monitor)
    for feed_url in USP_FEEDS:
        try:
            log.info(f"[{target}] RSS → {feed_url}")
            rss_items = await fetch_rss_items(feed_url)
            sent += await _process_usp_items(rss_items, target)
        except Exception as exc:
            log.warning(f"[{target}] Errore RSS su {feed_url}: {exc}")

    # 2. Scansione pagine HTML / Albo Pretorio / Ricerche mirate
    for url in USP_URLS:
        try:
            log.info(f"[{target}] HTML → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(1500)

            items = await page.evaluate(JS_COLLECT_LINKS)
            sent += await _process_usp_items(items, target)

        except PlaywrightTimeoutError:
            log.warning(f"[{target}] Timeout su {url} — salto.")
        except Exception as exc:
            log.error(f"[{target}] Errore su {url}: {exc}")

    return sent
