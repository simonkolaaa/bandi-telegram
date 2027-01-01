import asyncio
import logging
import re
import httpx

from core.config import (
    GEO_RIMINI_TERMS,
    INPA_API_SEARCH,
    INPA_COMUNI,
    INPA_DETAIL_URL,
    INPA_PROVINCE_CODE,
    INPA_REGION_EMILIA,
    INPA_SEARCH,
    KEYWORDS_INPA_EXCLUDE,
    KEYWORDS_INPA_LOCALE_INCLUDE,
    KEYWORDS_INPA_POLIZIA_INCLUDE,
)
from core.helpers import (
    find_matching_keywords,
    is_recent,
    passes_recruitment_gates,
    strip_html,
)
from core.state import StateManager

log = logging.getLogger("bandi-monitor.inpa")

_API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Origin": "https://www.inpa.gov.it",
    "Referer": "https://www.inpa.gov.it/",
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
}


def _is_in_provincia_rimini(title: str, ente_str: str, sedi_str: str) -> bool:
    """
    Verifica che il bando appartenga effettivamente alla Provincia di Rimini o a Gabicce Mare.
    Blocca i bandi nazionali o di altri comuni fuori provincia.
    """
    if "rimini" in sedi_str.lower():
        return True
    geo_blob = f"{title} {ente_str} {sedi_str}"
    return bool(find_matching_keywords(geo_blob, GEO_RIMINI_TERMS))


def _parse_api_bando(
    raw: dict,
    include_kw: list[str],
    exclude_kw: list[str],
    prefix: str,
    default_label: str,
    *,
    header: str,
    emoji: str,
    hashtags: str,
    target_name: str,
) -> dict | None:
    """Converte un elemento JSON dell'API InPA in candidato normalizzato se supera i filtri."""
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

    # Filtro geografico tassativo: solo Provincia di Rimini / Gabicce Mare
    if not _is_in_provincia_rimini(title, ente_str, sedi_str):
        return None

    # InPA è un portale nativo di soli concorsi: cancello A implicito,
    # applichiamo blacklist PA + esclusioni Cat. D/Dirigenti + keyword di ruolo
    search_title = f"{title} {figura} {ente_str}".strip()
    matched = passes_recruitment_gates(
        search_title,
        desc_breve,
        include_kw,
        exclude_keywords=exclude_kw,
        native_recruitment=True,
    )
    if not matched:
        return None

    if not is_recent(pub_date, title):
        log.debug(f"[InPA-API/{prefix}] SKIP (troppo vecchio {pub_date[:10]}): {title[:75]}")
        return None

    href = f"{INPA_DETAIL_URL}{bando_id}" if bando_id else INPA_SEARCH
    slug = re.sub(r"\s+", " ", title.lower()[:120])
    identifier = f"{prefix}::{href if bando_id else slug}"

    return {
        "identifier": identifier,
        "target": target_name,
        "header": header,
        "emoji": emoji,
        "title": title,
        "href": href,
        "ente": ente_str or sedi_str or default_label,
        "scadenza": scad_date,
        "dateStr": pub_date,
        "preview": f"Figura: {figura}. {desc_breve}" if figura else desc_breve,
        "matched_kw": matched,
        "hashtags": hashtags,
    }


async def _inpa_api_query(
    client: httpx.AsyncClient,
    payload: dict,
    *,
    max_pages: int = 2,
    size: int = 30,
) -> list[dict]:
    """Esegue una query POST sull'endpoint ufficiale `search-better` di InPA (puro httpx)."""
    results: list[dict] = []
    for page_idx in range(max_pages):
        url = f"{INPA_API_SEARCH}?page={page_idx}&size={size}"
        last_exc: Exception | None = None
        data = None
        for attempt in range(3):
            try:
                resp = await client.post(url, json=payload, headers=_API_HEADERS)
                if resp.status_code >= 500 and attempt < 2:
                    await asyncio.sleep(0.8 * (attempt + 1))
                    continue
                resp.raise_for_status()
                data = resp.json()
                break
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                    raise
                if attempt < 2:
                    await asyncio.sleep(0.8 * (attempt + 1))
        if data is None and last_exc is not None:
            raise last_exc
        content = (data or {}).get("content") or []
        results.extend(content)
        if (data or {}).get("last", True) or len(content) < size:
            break
    return results


async def check_inpa_locale(client: httpx.AsyncClient, state: StateManager) -> dict:
    target = "InPA-Locale"
    log.info(f"[{target}] === Avvio scansione Provincia di Rimini / Valconca ===")

    raw_count = 0
    filtered_map: dict[str, dict] = {}
    errors: list[str] = []
    queries_ok = 0

    queries: list[tuple[str, dict, int, int]] = [
        (
            "Provincia di Rimini",
            {
                "text": None,
                "categoriaId": None,
                "regioneId": INPA_REGION_EMILIA,
                "provinciaCodice": INPA_PROVINCE_CODE,
                "status": ["OPEN"],
                "searchOnDataPubblicazione": True,
            },
            2,
            30,
        ),
    ]
    for comune in INPA_COMUNI:
        queries.append(
            (
                f"Ente: {comune}",
                {
                    "text": None,
                    "status": ["OPEN"],
                    "enteRiferimentoName": comune,
                    "searchOnDataPubblicazione": True,
                },
                1,
                20,
            )
        )

    sem = asyncio.Semaphore(4)

    async def _run_q(label: str, payload: dict, mp: int, sz: int):
        try:
            async with sem:
                rows = await _inpa_api_query(client, payload, max_pages=mp, size=sz)
            return label, rows, None
        except Exception as exc:
            log.warning(f"[{target}] Errore API ({label}): {exc}")
            return label, [], f"{label}: {exc}"

    outcomes = await asyncio.gather(*(_run_q(lb, pl, mp, sz) for lb, pl, mp, sz in queries))
    for label, rows, err in outcomes:
        if err:
            errors.append(err)
            continue
        queries_ok += 1
        raw_count += len(rows)
        for r in rows:
            parsed = _parse_api_bando(
                r,
                KEYWORDS_INPA_LOCALE_INCLUDE,
                KEYWORDS_INPA_EXCLUDE,
                "inpa-locale",
                label,
                header="InPA — Nuovo Concorso (Provincia di Rimini)",
                emoji="🏛️",
                hashtags="#bandi #inpa #istruttore #concorsi #rimini",
                target_name="InPA (Rimini/Valconca)",
            )
            if parsed:
                filtered_map[parsed["identifier"]] = parsed

    candidates = [
        item for ident, item in filtered_map.items() if not state.is_alert_sent(ident)
    ]

    return {
        "raw": raw_count,
        "filtered": len(filtered_map),
        "candidates": candidates,
        "errors": errors,
        "ok": queries_ok > 0,
    }


async def check_inpa_polizia(client: httpx.AsyncClient, state: StateManager) -> dict:
    target = "InPA-Polizia"
    log.info(f"[{target}] === Avvio scansione Polizia (Provincia di Rimini / Gabicce) ===")

    raw_count = 0
    filtered_map: dict[str, dict] = {}
    errors: list[str] = []
    queries_ok = 0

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

    queries: list[tuple[str, dict, int]] = [
        (
            f"Provincia di Rimini ({kw})",
            {
                "text": kw,
                "regioneId": INPA_REGION_EMILIA,
                "provinciaCodice": INPA_PROVINCE_CODE,
                "status": ["OPEN"],
                "searchOnDataPubblicazione": True,
            },
            25,
        )
        for kw in search_roots
    ]
    queries.append(
        (
            "Comune di Gabicce Mare",
            {
                "text": None,
                "status": ["OPEN"],
                "enteRiferimentoName": "Gabicce Mare",
                "searchOnDataPubblicazione": True,
            },
            20,
        )
    )

    sem = asyncio.Semaphore(4)

    async def _run_q(label: str, payload: dict, sz: int):
        try:
            async with sem:
                rows = await _inpa_api_query(client, payload, max_pages=1, size=sz)
            return label, rows, None
        except Exception as exc:
            log.warning(f"[{target}] Errore API ({label}): {exc}")
            return label, [], f"{label}: {exc}"

    outcomes = await asyncio.gather(*(_run_q(lb, pl, sz) for lb, pl, sz in queries))
    for label, rows, err in outcomes:
        if err:
            errors.append(err)
            continue
        queries_ok += 1
        raw_count += len(rows)
        for r in rows:
            parsed = _parse_api_bando(
                r,
                KEYWORDS_INPA_POLIZIA_INCLUDE,
                KEYWORDS_INPA_EXCLUDE,
                "inpa-polizia",
                label,
                header="InPA — Concorso Polizia / Sicurezza (Provincia di Rimini)",
                emoji="👮",
                hashtags="#bandi #inpa #polizia #concorsi #rimini",
                target_name="InPA (Polizia Rimini)",
            )
            if parsed:
                filtered_map[parsed["identifier"]] = parsed

    candidates = [
        item for ident, item in filtered_map.items() if not state.is_alert_sent(ident)
    ]

    return {
        "raw": raw_count,
        "filtered": len(filtered_map),
        "candidates": candidates,
        "errors": errors,
        "ok": queries_ok > 0,
    }
