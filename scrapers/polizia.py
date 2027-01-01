import logging
import re
import httpx

from core.config import (
    GEO_RIMINI_TERMS,
    KEYWORDS_POLIZIA,
    KEYWORDS_POLIZIA_EXCLUDE,
    POLIZIA_URLS,
)
from core.helpers import (
    find_matching_keywords,
    is_navigation_noise,
    is_recent,
    passes_recruitment_gates,
)
from core.html_parser import fetch_many_html
from core.state import StateManager

log = logging.getLogger("bandi-monitor.polizia")


async def check_polizia_di_stato(client: httpx.AsyncClient, state: StateManager) -> dict:
    target = "Polizia di Stato"
    raw_count = 0
    filtered_count = 0
    candidates: list[dict] = []
    seen_in_cycle: set[str] = set()

    html_results, errors = await fetch_many_html(
        client,
        POLIZIA_URLS,
        include_cards=True,
        target_label=target,
    )
    sources_ok = len(html_results)

    for url, items in html_results:
        raw_count += len(items)
        for item in items:
            title    = (item.get("text") or "").strip()
            href     = (item.get("href") or "").strip()
            date_str = (item.get("dateStr") or "").strip()

            if is_navigation_noise(title, href):
                continue

            # Filtra solo bandi che riguardano la Provincia di Rimini / Gabicce
            if not find_matching_keywords(f"{title} {date_str}", GEO_RIMINI_TERMS):
                continue

            matched = passes_recruitment_gates(
                title,
                "",
                KEYWORDS_POLIZIA,
                exclude_keywords=KEYWORDS_POLIZIA_EXCLUDE,
                native_recruitment=False,
            )
            if not matched:
                continue

            if not is_recent(date_str, title):
                continue

            slug = re.sub(r"\s+", " ", title.lower()[:120])
            identifier = f"polizia::{href or slug}"
            if identifier in seen_in_cycle:
                continue
            seen_in_cycle.add(identifier)
            filtered_count += 1

            if state.is_alert_sent(identifier):
                continue

            display_url = href if href else url
            candidates.append({
                "identifier": identifier,
                "target": "Polizia di Stato (RN)",
                "header": "Polizia di Stato — Nuovo Concorso/Bando",
                "emoji": "👮‍♂️",
                "title": title,
                "href": display_url,
                "matched_kw": matched,
                "dateStr": date_str,
                "ente": "Polizia di Stato",
                "scadenza": "",
                "preview": "",
                "hashtags": "#bandi #poliziadistato #concorsi #PS #rimini",
            })

    return {
        "raw": raw_count,
        "filtered": filtered_count,
        "candidates": candidates,
        "errors": errors,
        "ok": sources_ok > 0,
    }
