import asyncio
import logging
import re
import httpx

from core.config import KEYWORDS_USP, USP_FEEDS, USP_URLS
from core.helpers import (
    fetch_rss_items,
    find_matching_keywords,
    is_navigation_noise,
    is_recent,
    passes_recruitment_gates,
)
from core.html_parser import fetch_many_html
from core.state import StateManager

log = logging.getLogger("bandi-monitor.usp")


def _filter_usp_items(
    items: list[dict],
    state: StateManager,
    seen_in_cycle: set[str],
) -> tuple[int, list[dict]]:
    filtered = 0
    candidates: list[dict] = []

    for item in items:
        title    = (item.get("title") or item.get("text") or "").strip()
        href     = (item.get("href") or "").strip()
        date_str = (item.get("dateStr") or "").strip()
        content  = (item.get("content") or "").strip()

        if is_navigation_noise(title, href):
            continue

        matched = passes_recruitment_gates(
            title,
            content,
            KEYWORDS_USP,
            exclude_keywords=None,
            native_recruitment=False,
            allow_interpello_only=True,
        )
        if not matched:
            continue

        search_blob = f"{title} {content}"
        if "www.istruzioneer.gov.it" in href and "rn.istruzioneer.gov.it" not in href:
            if "rimini" not in search_blob.lower() and not find_matching_keywords(
                title, ["B-16", "B16", "B016", "ADSS", "Interpello"]
            ):
                continue

        if not is_recent(date_str, title):
            continue

        slug = re.sub(r"\s+", " ", title.lower()[:120])
        identifier = f"usp::{slug}"
        if identifier in seen_in_cycle:
            continue
        seen_in_cycle.add(identifier)
        filtered += 1

        if state.is_alert_sent(identifier):
            continue

        candidates.append({
            "identifier": identifier,
            "target": "USP Rimini",
            "header": "USP Rimini — Nuovo Avviso/Interpello",
            "emoji": "🎓",
            "title": title,
            "href": href,
            "matched_kw": matched,
            "dateStr": date_str,
            "ente": "USP Rimini",
            "scadenza": "",
            "preview": content,
            "hashtags": "#usp #interpello #scuola #rimini",
        })

    return filtered, candidates


async def check_usp_rimini(client: httpx.AsyncClient, state: StateManager) -> dict:
    target = "USP Rimini"
    raw_count = 0
    filtered_count = 0
    candidates: list[dict] = []
    errors: list[str] = []
    seen_in_cycle: set[str] = set()
    sources_ok = 0

    # 1. Feed RSS nativi in parallelo
    async def _fetch_feed(url: str):
        try:
            log.info(f"[{target}] RSS → {url}")
            return url, await fetch_rss_items(url, client=client), None
        except Exception as exc:
            log.warning(f"[{target}] Errore RSS su {url}: {exc}")
            return url, [], f"RSS {url}: {exc}"

    rss_outcomes = await asyncio.gather(*(_fetch_feed(u) for u in USP_FEEDS))
    for _, rss_items, err in rss_outcomes:
        if err:
            errors.append(err)
        else:
            sources_ok += 1
            raw_count += len(rss_items)
            flt, cands = _filter_usp_items(rss_items, state, seen_in_cycle)
            filtered_count += flt
            candidates.extend(cands)

    # 2. Pagine HTML in concorrenza (puro httpx + BeautifulSoup)
    html_results, html_errors = await fetch_many_html(client, USP_URLS, target_label=target)
    errors.extend(html_errors)
    for _, items in html_results:
        sources_ok += 1
        raw_count += len(items)
        flt, cands = _filter_usp_items(items, state, seen_in_cycle)
        filtered_count += flt
        candidates.extend(cands)

    return {
        "raw": raw_count,
        "filtered": filtered_count,
        "candidates": candidates,
        "errors": errors,
        "ok": sources_ok > 0,
    }
