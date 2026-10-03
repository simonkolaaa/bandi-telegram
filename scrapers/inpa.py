import asyncio
import re
import logging
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import (
    KEYWORDS_INPA_LOCALE_INCLUDE,
    KEYWORDS_INPA_POLIZIA_INCLUDE,
    KEYWORDS_INPA_EXCLUDE,
    INPA_SEARCH,
    INPA_REGION_EMILIA,
    INPA_COMUNI,
    PAGE_TIMEOUT,
    ELEMENT_TIMEOUT,
)
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import matches_keywords, excluded_by_keywords, is_recent
from core.js_snippets import JS_COLLECT_LINKS, JS_INPA_CARDS

log = logging.getLogger("bandi-monitor.inpa")

async def _inpa_api_search(
    keywords: list[str], include_kw: list[str], exclude_kw: list[str],
    prefix: str, label: str, provincia: str = "", comune: str = "", max_pages: int = 3,
) -> list[dict]:
    log.info(f"[InPA-API/{prefix}] REST API InPA risponde 403 — salto direttamente a Playwright.")
    return []

async def _inpa_playwright_search(
    page, keywords: list[str], include_kw: list[str], exclude_kw: list[str],
    prefix: str, label: str, provincia: str = "", comune: str = "", max_pages: int = 2,
) -> list[dict]:
    found = []
    for keyword in keywords:
        for page_num in range(1, max_pages + 1):
            params_parts = [f"text={keyword.replace(' ', '+')}", f"page_num={page_num - 1}"]
            if provincia: params_parts.append(f"regioneId={INPA_REGION_EMILIA}")
            if comune: params_parts.append(f"ente={comune.replace(' ', '+')}")
            search_url = f"{INPA_SEARCH}?{'&'.join(params_parts)}"

            try:
                log.info(f"[InPA-PW/{prefix}] '{keyword}' pg.{page_num} → {search_url}")
                await page.goto(search_url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
                await page.wait_for_timeout(4000)

                try:
                    await page.wait_for_selector(
                        "app-card-concorso, mat-card, [class*='concorso'], [class*='card'], article, h2, h3",
                        timeout=ELEMENT_TIMEOUT,
                    )
                except PlaywrightTimeoutError:
                    log.warning(f"[InPA-PW/{prefix}] Nessun elemento dopo attesa — '{keyword}' pg.{page_num}.")

                links_data = await page.evaluate(JS_COLLECT_LINKS)
                cards_data = await page.evaluate(JS_INPA_CARDS)

                seen_hrefs = set()
                all_items = []
                for item in links_data + cards_data:
                    h = item.get("href", "")
                    key = h or item.get("text", "")[:80]
                    if key in seen_hrefs: continue
                    seen_hrefs.add(key)
                    all_items.append(item)

                page_has_results = False
                for item in all_items:
                    title    = item.get("text", "").strip()
                    href     = item.get("href", "").strip()
                    date_str = item.get("dateStr", "").strip()

                    if not title or len(title) < 10: continue
                    if not matches_keywords(title, include_kw): continue
                    if excluded_by_keywords(title, exclude_kw):
                        log.info(f"[InPA-PW/{prefix}] ESCLUSO: {title[:80]}")
                        continue
                    if not is_recent(date_str, title):
                        log.info(f"[InPA-PW/{prefix}] SKIP (troppo vecchio): {title[:80]}")
                        continue

                    slug = re.sub(r'\s+', ' ', title.lower()[:120])
                    identifier = f"{prefix}::{href or slug}"
                    if is_alert_sent(identifier): continue

                    page_has_results = True
                    found.append({
                        "identifier": identifier,
                        "title":      title,
                        "href":       href,
                        "ente":       "",
                        "scadenza":   "",
                        "keyword":    keyword,
                        "label":      label,
                    })

                if not page_has_results and page_num > 1: break
            except PlaywrightTimeoutError:
                log.warning(f"[InPA-PW/{prefix}] Timeout — '{keyword}' pg.{page_num} — salto.")
                break
            except Exception as exc:
                log.error(f"[InPA-PW/{prefix}] Errore — '{keyword}' pg.{page_num}: {exc}")
                break
            await asyncio.sleep(1.5)
    return found

def _build_inpa_message(item: dict, emoji: str, header: str, geo_label: str, hashtags: str) -> str:
    title    = item.get("title", "").strip()
    href     = item.get("href", "").strip()
    ente     = item.get("ente", "").strip()
    scadenza = item.get("scadenza", "").strip()
    keyword  = item.get("keyword", "").strip()

    ente_line     = f"\n🏛️ Ente: <b>{ente}</b>"     if ente     else ""
    scadenza_line = f"\n⏰ Scadenza: <b>{scadenza}</b>" if scadenza else ""
    geo_line      = f"\n📍 {geo_label}"               if geo_label else ""

    return (
        f"{emoji} <b>{header}</b>\n"
        f"{geo_line}{ente_line}{scadenza_line}\n\n"
        f"🔎 Ricerca: <b>{keyword}</b>\n"
        f"📌 <b>{title}</b>\n"
        f"🔗 <a href='{href}'>{href or INPA_SEARCH}</a>\n\n"
        f"{hashtags}"
    )

async def check_inpa_locale(page) -> None:
    target = "InPA-Locale"
    log.info(f"[{target}] === Avvio scansione provincia Rimini ===")

    all_found = []
    try:
        api_results = await _inpa_api_search(
            KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_EXCLUDE,
            "inpa-locale", "Provincia di Rimini", provincia="Rimini", max_pages=3
        )
        if api_results: all_found = api_results
    except Exception as exc: log.warning(f"[{target}] API JSON errore ({exc}) — passo a Playwright.")

    if not all_found:
        all_found = await _inpa_playwright_search(
            page, KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_EXCLUDE,
            "inpa-locale", "Provincia di Rimini", provincia="Rimini", max_pages=2
        )
        for comune in INPA_COMUNI:
            all_found.extend(await _inpa_playwright_search(
                page, KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_EXCLUDE,
                "inpa-locale", f"Comune di {comune}", comune=comune, max_pages=1
            ))

    for item in all_found:
        msg = _build_inpa_message(
            item, "🏛️", "InPA — Nuovo Concorso (Provincia di Rimini)",
            item.get("label", "Provincia di Rimini"), "#bandi #inpa #istruttore #concorsi #rimini"
        )
        await send_telegram_message(msg)
        mark_alert_sent(item["identifier"])
        log.info(f"[{target}] ✅ Notificato: {item['title'][:80]}")

async def check_inpa_polizia(page) -> None:
    target = "InPA-Polizia"
    log.info(f"[{target}] === Avvio scansione nazionale Polizia ===")

    all_found = []
    try:
        api_results = await _inpa_api_search(
            KEYWORDS_INPA_POLIZIA_INCLUDE, KEYWORDS_INPA_POLIZIA_INCLUDE, KEYWORDS_INPA_EXCLUDE,
            "inpa-polizia", "", max_pages=3
        )
        if api_results: all_found = api_results
    except Exception as exc: log.warning(f"[{target}] API JSON errore ({exc}) — passo a Playwright.")

    if not all_found:
        all_found = await _inpa_playwright_search(
            page, KEYWORDS_INPA_POLIZIA_INCLUDE, KEYWORDS_INPA_POLIZIA_INCLUDE, KEYWORDS_INPA_EXCLUDE,
            "inpa-polizia", "", max_pages=2
        )

    for item in all_found:
        msg = _build_inpa_message(
            item, "👮", "InPA — Concorso Polizia / Sicurezza (Nazionale)",
            "", "#bandi #inpa #polizia #concorsi #PS"
        )
        await send_telegram_message(msg)
        mark_alert_sent(item["identifier"])
        log.info(f"[{target}] ✅ Notificato: {item['title'][:80]}")
