import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import (
    GOBETTI_FEEDS,
    GOBETTI_URLS,
    KEYWORDS_GOBETTI,
    IC_CONFIG,
    KEYWORDS_IC,
    KEYWORDS_IC_EXCLUDE,
    PAGE_TIMEOUT,
)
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

log = logging.getLogger("bandi-monitor.schools")


async def _process_gobetti_items(items: list[dict], target: str) -> int:
    sent = 0
    for item in items:
        title    = (item.get("title") or item.get("text") or "").strip()
        href     = (item.get("href") or "").strip()
        date_str = (item.get("dateStr") or "").strip()
        content  = (item.get("content") or "").strip()

        if is_navigation_noise(title, href):
            continue

        search_blob = f"{title} {content}"
        matched = find_matching_keywords(search_blob, KEYWORDS_GOBETTI)
        if not matched:
            continue
        if not is_recent(date_str, title):
            continue

        slug = re.sub(r"\s+", " ", title.lower()[:120])
        identifier = f"gobetti::{href or slug}"
        if is_alert_sent(identifier):
            continue

        msg = format_telegram_alert(
            header="ISISS Gobetti — Nuovo Bando/Avviso",
            emoji="🏫",
            title=title,
            href=href,
            matched_kw=matched,
            date_str=date_str,
            preview=content,
            hashtags="#bandi #gobetti #scuola",
        )
        await send_telegram_message(msg)
        mark_alert_sent(identifier)
        sent += 1
        log.info(f"[{target}] ✅ Notificato: {title[:80]}")
    return sent


async def check_gobetti(page) -> int:
    target = "ISISS Gobetti"
    sent = 0

    # 1. Feed RSS nativo
    for feed_url in GOBETTI_FEEDS:
        try:
            log.info(f"[{target}] RSS → {feed_url}")
            rss_items = await fetch_rss_items(feed_url)
            sent += await _process_gobetti_items(rss_items, target)
        except Exception as exc:
            log.warning(f"[{target}] Errore RSS su {feed_url}: {exc}")

    # 2. Pagine Albo Pretorio / Concorsi / Amm. Trasparente
    for url in GOBETTI_URLS:
        try:
            log.info(f"[{target}] HTML → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(1500)

            items = await page.evaluate(JS_COLLECT_LINKS)
            sent += await _process_gobetti_items(items, target)

        except PlaywrightTimeoutError:
            log.warning(f"[{target}] Timeout su {url} — salto.")
        except Exception as exc:
            log.error(f"[{target}] Errore su {url}: {exc}")

    return sent


async def _process_ic_items(items: list[dict], name: str, emoji: str) -> int:
    sent = 0
    for item in items:
        title    = (item.get("title") or item.get("text") or "").strip()
        href     = (item.get("href") or "").strip()
        date_str = (item.get("dateStr") or "").strip()
        content  = (item.get("content") or "").strip()

        if is_navigation_noise(title, href):
            continue

        search_blob = f"{title} {content}"
        if excluded_by_keywords(search_blob, KEYWORDS_IC_EXCLUDE):
            continue
        matched = find_matching_keywords(search_blob, KEYWORDS_IC)
        if not matched:
            continue
        # Escludi file PDF datati (2010-2025) privi di data di pubblicazione recente
        if re.search(r"\b20(1\d|2[0-5])\b", title) and not date_str:
            continue
        if not is_recent(date_str, title):
            continue

        slug = re.sub(r"\s+", " ", title.lower()[:120])
        identifier = f"ic::{name}::{href or slug}"
        if is_alert_sent(identifier):
            continue

        msg = format_telegram_alert(
            header=f"{name} — Nuovo Avviso/Interpello ATA",
            emoji=emoji,
            title=title,
            href=href,
            matched_kw=matched,
            date_str=date_str,
            preview=content,
            hashtags="#bandi #scuola #AT #B16 #interpello",
        )
        await send_telegram_message(msg)
        mark_alert_sent(identifier)
        sent += 1
        log.info(f"[{name}] ✅ Notificato: {title[:80]}")
    return sent


async def check_ic(page, cfg: dict) -> int:
    name  = cfg["name"]
    emoji = cfg["emoji"]
    sent  = 0

    # 1. Feed RSS nativo dell'Istituto Comprensivo
    for feed_url in cfg.get("feeds", []):
        try:
            log.info(f"[{name}] RSS → {feed_url}")
            rss_items = await fetch_rss_items(feed_url)
            sent += await _process_ic_items(rss_items, name, emoji)
        except Exception as exc:
            log.warning(f"[{name}] Errore RSS su {feed_url}: {exc}")

    # 2. Tutte le sezioni Albo Pretorio / Personale ATA / Bandi (senza break prematuro!)
    for url in cfg.get("urls", []):
        try:
            log.info(f"[{name}] HTML → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(1500)

            items = await page.evaluate(JS_COLLECT_LINKS)
            sent += await _process_ic_items(items, name, emoji)

        except PlaywrightTimeoutError:
            log.warning(f"[{name}] Timeout su {url} — passo al successivo.")
        except Exception as exc:
            log.error(f"[{name}] Errore su {url}: {exc}")

    return sent


async def check_all_ic(page) -> int:
    sent = 0
    for cfg in IC_CONFIG:
        sent += await check_ic(page, cfg)
        await asyncio.sleep(1.5)
    return sent
