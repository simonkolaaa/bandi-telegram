import asyncio
import re
import logging
import httpx
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from core.config import (
    KEYWORDS_INPA_LOCALE_INCLUDE,
    KEYWORDS_INPA_POLIZIA_INCLUDE,
    KEYWORDS_INPA_EXCLUDE,
    INPA_SEARCH,
    INPA_DETAIL_URL,
    INPA_API_SEARCH,
    INPA_REGION_EMILIA,
    INPA_PROVINCE_CODE,
    INPA_COMUNI,
    GEO_RIMINI_TERMS,
    PAGE_TIMEOUT,
)
from core.db import is_alert_sent, mark_alert_sent
from core.notifier import send_telegram_message
from core.helpers import (
    excluded_by_keywords,
    find_matching_keywords,
    format_telegram_alert,
    is_recent,
    strip_html,
)
from core.js_snippets import JS_INPA_CARDS

log = logging.getLogger("bandi-monitor.inpa")

_API_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Origin": "https://www.inpa.gov.it",
    "Referer": "https://www.inpa.gov.it/",
    "Content-Type": "application/json",
}


def _is_in_provincia_rimini(title: str, ente_str: str, sedi_str: str) -> bool:
    """
    Verifica che il bando appartenga effettivamente alla Provincia di Rimini o a Gabicce Mare.
    L'API di InPA restituisce infatti anche i bandi con sede 'Nazionale' quando si filtra per provincia:
    questo controllo blocca tutti i bandi nazionali o di altri comuni italiani fuori provincia.
    """
    if "rimini" in sedi_str.lower():
        return True
    geo_blob = f"{title} {ente_str} {sedi_str}"
    return bool(find_matching_keywords(geo_blob, GEO_RIMINI_TERMS))


def _parse_api_bando(raw: dict, include_kw: list[str], exclude_kw: list[str], prefix: str, default_label: str) -> dict | None:
    """Converte un elemento JSON dell'API InPA in un dict normalizzato se supera i filtri."""
    bando_id   = raw.get("id") or ""
    title      = (raw.get("titolo") or "").strip()
    desc_breve = strip_html(raw.get("descrizioneBreve") or raw.get("descrizione") or "")
    figura     = (raw.get("figuraRicercata") or "").strip()
    enti_list  = raw.get("entiRiferimento") or []
    ente_str   = ", ".join(enti_list) if isinstance(enti_list, list) else str(enti_list or "")
    pub_date   = (raw.get("dataPubblicazione") or "").strip()
    scad_date  = (raw.get("dataScadenza") or "").strip()
    sedi_list  = raw.get("sedi") or []
    sedi_str   = ", ".join(sedi_list) if isinstance(sedi_list, list) else str(sedi_list or "")

    if not title:
        return None

    # Filtro geografico tassativo: solo Provincia di Rimini / Gabicce Mare (niente bandi nazionali)
    if not _is_in_provincia_rimini(title, ente_str, sedi_str):
        log.debug(f"[InPA-API/{prefix}] SKIP (fuori provincia RN / Nazionale — sedi={sedi_str}): {title[:70]}")
        return None

    search_blob = f"{title} {figura} {ente_str}"
    full_blob   = f"{search_blob} {desc_breve}"
    if excluded_by_keywords(full_blob, exclude_kw):
        log.info(f"[InPA-API/{prefix}] ESCLUSO: {title[:80]}")
        return None

    matched = find_matching_keywords(search_blob, include_kw)
    if not matched:
        return None

    if not is_recent(pub_date, title):
        log.info(f"[InPA-API/{prefix}] SKIP (troppo vecchio {pub_date[:10]}): {title[:75]}")
        return None

    href = f"{INPA_DETAIL_URL}{bando_id}" if bando_id else INPA_SEARCH
    slug = re.sub(r"\s+", " ", title.lower()[:120])
    identifier = f"{prefix}::{href if bando_id else slug}"
    if is_alert_sent(identifier):
        return None

    return {
        "identifier": identifier,
        "title":      title,
        "href":       href,
        "ente":       ente_str,
        "scadenza":   scad_date,
        "dateStr":    pub_date,
        "preview":    f"Figura: {figura}. {desc_breve}" if figura else desc_breve,
        "matched_kw": matched,
        "label":      sedi_str or default_label,
    }


async def _inpa_api_query(payload: dict, max_pages: int = 2, size: int = 30) -> list[dict]:
    """Esegue una query POST sull'endpoint ufficiale `search-better` di InPA."""
    results = []
    async with httpx.AsyncClient(timeout=20, headers=_API_HEADERS) as client:
        for page_idx in range(max_pages):
            url = f"{INPA_API_SEARCH}?page={page_idx}&size={size}"
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            content = data.get("content") or []
            results.extend(content)
            if data.get("last", True) or len(content) < size:
                break
    return results


async def _inpa_playwright_fallback(
    page, keywords: list[str], include_kw: list[str], exclude_kw: list[str],
    prefix: str, label: str, provincia: bool = False,
) -> list[dict]:
    """Fallback Playwright sul selettore reale `#dro-results` nel caso l'API REST non risponda."""
    found = []
    seen_ids = set()
    for keyword in keywords[:4]:
        params = [f"text={keyword.replace(' ', '+')}", "status=OPEN", "page_num=0"]
        if provincia:
            params.append(f"regioneId={INPA_REGION_EMILIA}")
        search_url = f"{INPA_SEARCH}?{'&'.join(params)}"
        try:
            log.info(f"[InPA-PW/{prefix}] Fallback '{keyword}' → {search_url}")
            await page.goto(search_url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(4500)

            cards = await page.evaluate(JS_INPA_CARDS)
            for item in cards:
                title   = (item.get("text") or "").strip()
                href    = (item.get("href") or "").strip()
                content = (item.get("content") or "").strip()
                blob    = f"{title} {content}"

                if not title or excluded_by_keywords(blob, exclude_kw):
                    continue
                if not find_matching_keywords(blob, GEO_RIMINI_TERMS):
                    continue
                matched = find_matching_keywords(blob, include_kw)
                if not matched:
                    continue

                slug = re.sub(r"\s+", " ", title.lower()[:120])
                identifier = f"{prefix}::{href or slug}"
                if identifier in seen_ids or is_alert_sent(identifier):
                    continue
                seen_ids.add(identifier)

                found.append({
                    "identifier": identifier,
                    "title":      title,
                    "href":       href or INPA_SEARCH,
                    "ente":       "",
                    "scadenza":   "",
                    "dateStr":    "",
                    "preview":    content,
                    "matched_kw": matched,
                    "label":      label,
                })
        except PlaywrightTimeoutError:
            log.warning(f"[InPA-PW/{prefix}] Timeout su '{keyword}'.")
        except Exception as exc:
            log.error(f"[InPA-PW/{prefix}] Errore su '{keyword}': {exc}")
    return found


async def check_inpa_locale(page) -> int:
    target = "InPA-Locale"
    log.info(f"[{target}] === Avvio scansione Provincia di Rimini / Valconca ===")

    found_map: dict[str, dict] = {}
    api_ok = False

    try:
        # 1. Tutti i bandi APERTI nella provincia di Rimini (provinciaCodice="RN")
        raw_rn = await _inpa_api_query({
            "text": None,
            "categoriaId": None,
            "regioneId": INPA_REGION_EMILIA,
            "provinciaCodice": INPA_PROVINCE_CODE,
            "status": ["OPEN"],
            "searchOnDataPubblicazione": True,
        }, max_pages=2, size=30)
        api_ok = True
        log.info(f"[{target}] API provincia RN: {len(raw_rn)} bandi aperti trovati.")

        for r in raw_rn:
            parsed = _parse_api_bando(r, KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_EXCLUDE, "inpa-locale", "Provincia di Rimini")
            if parsed:
                found_map[parsed["identifier"]] = parsed

        # 2. Ricerca specifica per Ente sui Comuni / Unione Valconca
        for comune in INPA_COMUNI:
            raw_comune = await _inpa_api_query({
                "text": None,
                "status": ["OPEN"],
                "enteRiferimentoName": comune,
                "searchOnDataPubblicazione": True,
            }, max_pages=1, size=20)
            for r in raw_comune:
                parsed = _parse_api_bando(r, KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_EXCLUDE, "inpa-locale", f"Ente: {comune}")
                if parsed:
                    found_map[parsed["identifier"]] = parsed

    except Exception as exc:
        log.warning(f"[{target}] Errore API search-better ({exc}) — uso fallback Playwright.")

    if not api_ok:
        pw_items = await _inpa_playwright_fallback(
            page, KEYWORDS_INPA_LOCALE_INCLUDE, KEYWORDS_INPA_LOCALE_INCLUDE,
            KEYWORDS_INPA_EXCLUDE, "inpa-locale", "Provincia di Rimini", provincia=True,
        )
        for item in pw_items:
            found_map[item["identifier"]] = item

    sent = 0
    for item in found_map.values():
        msg = format_telegram_alert(
            header="InPA — Nuovo Concorso (Provincia di Rimini)",
            emoji="🏛️",
            title=item["title"],
            href=item["href"],
            matched_kw=item.get("matched_kw"),
            date_str=item.get("dateStr", ""),
            ente=item.get("ente") or item.get("label", ""),
            scadenza=item.get("scadenza", ""),
            preview=item.get("preview", ""),
            hashtags="#bandi #inpa #istruttore #concorsi #rimini",
        )
        await send_telegram_message(msg)
        mark_alert_sent(item["identifier"])
        sent += 1
        log.info(f"[{target}] ✅ Notificato: {item['title'][:80]}")
    return sent


async def check_inpa_polizia(page) -> int:
    target = "InPA-Polizia"
    log.info(f"[{target}] === Avvio scansione Polizia (Provincia di Rimini / Gabicce) ===")

    found_map: dict[str, dict] = {}
    api_ok = False

    # Raggruppiamo le query radice limitandole SEMPRE alla provincia di Rimini + Comuni monitorati
    search_roots = [
        "Polizia di Stato",
        "Polizia Locale",
        "Polizia Municipale",
        "Vigile",
        "Ispettore Tecnico",
        "Agente Tecnico",
        "Telematica",
        "Istruttore Informatico",
    ]

    try:
        for root_kw in search_roots:
            raw_list = await _inpa_api_query({
                "text": root_kw,
                "regioneId": INPA_REGION_EMILIA,
                "provinciaCodice": INPA_PROVINCE_CODE,
                "status": ["OPEN"],
                "searchOnDataPubblicazione": True,
            }, max_pages=1, size=25)
            api_ok = True
            for r in raw_list:
                parsed = _parse_api_bando(r, KEYWORDS_INPA_POLIZIA_INCLUDE, KEYWORDS_INPA_EXCLUDE, "inpa-polizia", "Provincia di Rimini")
                if parsed:
                    found_map[parsed["identifier"]] = parsed

        # Ricerca specifica per il Comune di Gabicce Mare (provincia PU ma contiguo a Cattolica/Valconca)
        raw_gabicce = await _inpa_api_query({
            "text": None,
            "status": ["OPEN"],
            "enteRiferimentoName": "Gabicce Mare",
            "searchOnDataPubblicazione": True,
        }, max_pages=1, size=20)
        for r in raw_gabicce:
            parsed = _parse_api_bando(r, KEYWORDS_INPA_POLIZIA_INCLUDE, KEYWORDS_INPA_EXCLUDE, "inpa-polizia", "Comune di Gabicce Mare")
            if parsed:
                found_map[parsed["identifier"]] = parsed

    except Exception as exc:
        log.warning(f"[{target}] Errore API search-better ({exc}) — uso fallback Playwright.")

    if not api_ok:
        pw_items = await _inpa_playwright_fallback(
            page, KEYWORDS_INPA_POLIZIA_INCLUDE, KEYWORDS_INPA_POLIZIA_INCLUDE,
            KEYWORDS_INPA_EXCLUDE, "inpa-polizia", "Provincia di Rimini", provincia=True,
        )
        for item in pw_items:
            found_map[item["identifier"]] = item

    sent = 0
    for item in found_map.values():
        msg = format_telegram_alert(
            header="InPA — Concorso Polizia / Sicurezza (Provincia di Rimini)",
            emoji="👮",
            title=item["title"],
            href=item["href"],
            matched_kw=item.get("matched_kw"),
            date_str=item.get("dateStr", ""),
            ente=item.get("ente", ""),
            scadenza=item.get("scadenza", ""),
            preview=item.get("preview", ""),
            hashtags="#bandi #inpa #polizia #concorsi #rimini",
        )
        await send_telegram_message(msg)
        mark_alert_sent(item["identifier"])
        sent += 1
        log.info(f"[{target}] ✅ Notificato: {item['title'][:80]}")
    return sent
