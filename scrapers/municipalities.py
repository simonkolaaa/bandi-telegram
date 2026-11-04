import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import COMUNI_CONFIG, KEYWORDS_COMUNI, KEYWORDS_COMUNI_EXCLUDE, PAGE_TIMEOUT
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import (
    excluded_by_keywords,
    fetch_rss_items,
    find_matching_keywords,
    format_telegram_alert,
    is_navigation_noise,
    is_recent,
)
from core.js_snippets import JS_COLLECT_LINKS

log = logging.getLogger("bandi-monitor.comuni")


async def _process_comune_items(items: list[dict], name: str, emoji: str, source_url: str = "") -> int:
    sent = 0
    for item in items:
        title    = (item.get("title") or item.get("text") or "").strip()
        href     = (item.get("href") or source_url or "").strip()
        date_str = (item.get("dateStr") or "").strip()
        content  = (item.get("content") or "").strip()

        if is_navigation_noise(title, href):
            continue

        search_blob = f"{title} {content}"
        if excluded_by_keywords(search_blob, KEYWORDS_COMUNI_EXCLUDE):
            continue

        matched = find_matching_keywords(search_blob, KEYWORDS_COMUNI)
        if not matched:
            continue

        # Nelle pagine storiche Bandi di Concorso (NuvolaPA) sono presenti allegati senza data:
        # se proviene da voceamt= e non ha una data recente esplicita, ignora gli archivi storici
        if "voceamt=" in (source_url + href) and not date_str:
            continue
        if re.search(r"\b20(1\d|2[0-5])\b", title) and not date_str:
            continue

        if not is_recent(date_str, title):
            continue

        # Su NuvolaPA il link dell'albo contiene un pub_token dinamico: deduplica sul titolo
        clean_href = href if "pub_token=" not in href else ""
        slug = re.sub(r"\s+", " ", title.lower()[:120])
        identifier = f"comune::{name}::{clean_href or slug}"
        if is_alert_sent(identifier):
            continue

        msg = format_telegram_alert(
            header=f"{name} — Nuovo Bando/Avviso",
            emoji=emoji,
            title=title,
            href=href,
            matched_kw=matched,
            date_str=date_str,
            preview=content,
            hashtags="#bandi #comune #concorsi",
        )
        await send_telegram_message(msg)
        mark_alert_sent(identifier)
        sent += 1
        log.info(f"[{name}] ✅ Notificato: {title[:80]}")
    return sent


async def check_comune(page, cfg: dict) -> int:
    name  = cfg["name"]
    emoji = cfg["emoji"]
    sent  = 0

    # 1. Feed RSS comunale (se disponibile)
    for feed_url in cfg.get("feeds", []):
        try:
            log.info(f"[{name}] RSS → {feed_url}")
            rss_items = await fetch_rss_items(feed_url)
            sent += await _process_comune_items(rss_items, name, emoji, feed_url)
        except Exception as exc:
            log.warning(f"[{name}] Errore RSS su {feed_url}: {exc}")

    # 2. Tutte le pagine configurate (Albo Pretorio NuvolaPA, Bandi di Concorso, Avvisi)
    for url in cfg.get("urls", []):
        try:
            log.info(f"[{name}] HTML → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(1800)

            items = await page.evaluate(JS_COLLECT_LINKS)
            sent += await _process_comune_items(items, name, emoji, url)

        except PlaywrightTimeoutError:
            log.warning(f"[{name}] Timeout su {url} — passo al successivo.")
        except Exception as exc:
            log.error(f"[{name}] Errore su {url}: {exc}")

    return sent


async def check_all_comuni(page) -> int:
    sent = 0
    for cfg in COMUNI_CONFIG:
        sent += await check_comune(page, cfg)
        await asyncio.sleep(1.5)
    return sent
