import asyncio
import logging
import re
import httpx

from core.config import COMUNI_CONFIG, KEYWORDS_COMUNI, KEYWORDS_COMUNI_EXCLUDE
from core.helpers import (
    fetch_rss_items,
    is_navigation_noise,
    is_recent,
    passes_recruitment_gates,
)
from core.html_parser import fetch_many_html
from core.state import StateManager

log = logging.getLogger("bandi-monitor.comuni")


def _filter_comune_items(
    items: list[dict],
    name: str,
    emoji: str,
    source_url: str,
    state: StateManager,
    seen_in_cycle: set[str],
) -> tuple[int, list[dict]]:
    filtered = 0
    candidates: list[dict] = []

    for item in items:
        title    = (item.get("title") or item.get("text") or "").strip()
        href     = (item.get("href") or source_url or "").strip()
        date_str = (item.get("dateStr") or "").strip()
        content  = (item.get("content") or "").strip()

        if is_navigation_noise(title, href):
            continue

        matched = passes_recruitment_gates(
            title,
            content,
            KEYWORDS_COMUNI,
            exclude_keywords=KEYWORDS_COMUNI_EXCLUDE,
            native_recruitment=False,
        )
        if not matched:
            continue

        # Nelle pagine storiche Bandi di Concorso (NuvolaPA) ignora allegati privi di data recente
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
        if identifier in seen_in_cycle:
            continue
        seen_in_cycle.add(identifier)
        filtered += 1

        if state.is_alert_sent(identifier):
            continue

        candidates.append({
            "identifier": identifier,
            "target": "Comuni (Albo/Bandi)",
            "header": f"{name} — Nuovo Bando/Avviso",
            "emoji": emoji,
            "title": title,
            "href": href,
            "matched_kw": matched,
            "dateStr": date_str,
            "ente": name,
            "scadenza": "",
            "preview": content,
            "hashtags": "#bandi #comune #concorsi",
        })

    return filtered, candidates


async def check_comune(client: httpx.AsyncClient, cfg: dict, state: StateManager) -> dict:
    name  = cfg["name"]
    emoji = cfg["emoji"]
    raw_count = 0
    filtered_count = 0
    candidates: list[dict] = []
    errors: list[str] = []
    seen_in_cycle: set[str] = set()
    sources_ok = 0

    for feed_url in cfg.get("feeds", []):
        try:
            log.info(f"[{name}] RSS → {feed_url}")
            rss_items = await fetch_rss_items(feed_url, client=client)
            sources_ok += 1
            raw_count += len(rss_items)
            flt, cands = _filter_comune_items(rss_items, name, emoji, feed_url, state, seen_in_cycle)
            filtered_count += flt
            candidates.extend(cands)
        except Exception as exc:
            log.warning(f"[{name}] Errore RSS su {feed_url}: {exc}")
            errors.append(f"RSS {feed_url}: {exc}")

    html_results, html_errors = await fetch_many_html(client, cfg.get("urls", []), target_label=name)
    errors.extend(html_errors)
    for url, items in html_results:
        sources_ok += 1
        raw_count += len(items)
        flt, cands = _filter_comune_items(items, name, emoji, url, state, seen_in_cycle)
        filtered_count += flt
        candidates.extend(cands)

    return {
        "raw": raw_count,
        "filtered": filtered_count,
        "candidates": candidates,
        "errors": errors,
        "ok": sources_ok > 0,
    }


async def check_all_comuni(client: httpx.AsyncClient, state: StateManager) -> dict:
    outcomes = await asyncio.gather(*(check_comune(client, cfg, state) for cfg in COMUNI_CONFIG))
    return {
        "raw": sum(o["raw"] for o in outcomes),
        "filtered": sum(o["filtered"] for o in outcomes),
        "candidates": [c for o in outcomes for c in o["candidates"]],
        "errors": [e for o in outcomes for e in o["errors"]],
        "ok": any(o["ok"] for o in outcomes),
    }
