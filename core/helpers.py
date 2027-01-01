import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
import httpx

from core.config import (
    MAX_ITEM_AGE_DAYS,
    PA_NOISE_EXCLUSIONS,
    RECRUITMENT_INTENT_KEYWORDS,
)

# Apostrofi e virgolette tipografiche ricondotti ad ASCII (da school-feed-monitor/sfm/utils.py)
_APOSTROPHES = {
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'", "`": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
}

# Voci statiche di navigazione da scartare sempre
_NAV_BLACKLIST = {
    "salta al contenuto", "salta al piè pagina", "salta alla navigazione",
    "vai al contenuto", "vai alla pagina", "leggi tutto", "scopri di più",
    "amministrazione trasparente", "albo pretorio", "bandi di concorso",
    "bandi di gara", "concorsi pubblici", "concorsi in atto", "concorsi conclusi",
    "altre procedure di assunzione", "riferimenti normativi",
    "home", "homepage", "contatti", "privacy", "cookie policy", "note legali",
    "personale ata", "personale scolastico", "offerta formativa", "le scuole",
    "passweb", "sportello", "archivio", "notizie", "avvisi", "circolari",
}

_PATTERN_CACHE: dict[str, re.Pattern] = {}


def normalize_text(text: str) -> str:
    """Normalizza apostrofi, virgolette e spazi multipli."""
    if not text:
        return ""
    for src, dst in _APOSTROPHES.items():
        text = text.replace(src, dst)
    return re.sub(r"\s+", " ", text).strip()


def strip_html(raw: str) -> str:
    """Rimuove i tag HTML e decodifica le entità HTML."""
    if not raw:
        return ""
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    return normalize_text(cleaned)


def escape_html(text: str) -> str:
    """Escape sicuro per parse_mode='HTML' di Telegram (&, <, >, ")."""
    return html.escape(str(text) if text is not None else "", quote=True)


def clean_preview(raw_content: str, max_len: int = 280) -> str:
    """Pulisce il testo HTML, lo tronca alla parola intera e fa l'escape per Telegram."""
    txt = strip_html(raw_content)
    if not txt:
        return ""
    if len(txt) > max_len:
        txt = txt[:max_len].rsplit(" ", 1)[0] + "…"
    return escape_html(txt)


def is_navigation_noise(title: str, href: str = "") -> bool:
    """True se il titolo o il link sono chiaramente voci di menu/ancore e non un bando."""
    t_norm = normalize_text(title).lower()
    if len(t_norm) < 6 or t_norm in _NAV_BLACKLIST:
        return True
    if href:
        h_low = href.lower().strip()
        if h_low.startswith(("javascript:", "mailto:", "tel:", "#")):
            return True
        if "#" in h_low:
            frag = h_low.split("#", 1)[1]
            if frag in ("", "content", "main-container", "main-nav", "footer", "footer-widget", "header", "menuconcorsi"):
                return True
        if "/en-us/" in h_low or "facebook.com/sharer" in h_low or "twitter.com/intent" in h_low or "normattiva.it" in h_low:
            return True
    return False


def keyword_pattern(keyword: str) -> re.Pattern:
    """Regex per il matching a parola intera (anche con simboli, es. B-16), con cache."""
    key = normalize_text(keyword).lower()
    pat = _PATTERN_CACHE.get(key)
    if pat is None:
        pat = re.compile(r"(?<!\w)" + re.escape(key) + r"(?!\w)", re.IGNORECASE)
        _PATTERN_CACHE[key] = pat
    return pat


def find_matching_keywords(text: str, keywords: list[str]) -> list[str]:
    """Restituisce la lista delle keyword trovate come parole intere in `text`."""
    if not text or not keywords:
        return []
    haystack = normalize_text(text).lower()
    matched = []
    for kw in keywords:
        if not kw or not kw.strip():
            continue
        if keyword_pattern(kw).search(haystack):
            matched.append(kw)
    return matched


def matches_keywords(text: str, keywords: list[str]) -> bool:
    """True se almeno una keyword è presente nel testo come parola intera."""
    return bool(find_matching_keywords(text, keywords))


def excluded_by_keywords(text: str, excludes: list[str]) -> bool:
    """True se il testo contiene almeno una keyword di esclusione (come parola intera)."""
    return bool(find_matching_keywords(text, excludes))


def is_pa_noise(text: str) -> bool:
    """True se il testo contiene una frase tipica di rumore PA (sportelli, tributi, determine di spesa, gare)."""
    return bool(find_matching_keywords(text, PA_NOISE_EXCLUSIONS))


def has_recruitment_intent(text: str) -> bool:
    """Cancello A: True se il testo esprime un reale intento di reclutamento/concorso/interpello."""
    return bool(find_matching_keywords(text, RECRUITMENT_INTENT_KEYWORDS))


def passes_recruitment_gates(
    title: str,
    content: str,
    role_keywords: list[str],
    exclude_keywords: list[str] | None = None,
    *,
    native_recruitment: bool = False,
    allow_interpello_only: bool = False,
) -> list[str]:
    """
    Applica la pipeline di filtraggio ad alta precisione:
      1. Blacklist frasale PA (`PA_NOISE_EXCLUSIONS`) + esclusioni specifiche del target.
      2. Cancello A (`RECRUITMENT_INTENT_KEYWORDS`) obbligatorio sui target non-InPA.
      3. Cancello B (`role_keywords` di ruolo/target, oppure `interpello` su scuole/USP).
    Restituisce la lista delle keyword matchate (vuota se l'elemento va scartato).
    """
    blob = f"{title} {content}".strip()
    if not blob:
        return []

    if is_pa_noise(blob):
        return []
    if exclude_keywords and excluded_by_keywords(blob, exclude_keywords):
        return []

    if not native_recruitment and not has_recruitment_intent(blob):
        return []

    matched = find_matching_keywords(blob, role_keywords)
    if matched:
        return matched

    if allow_interpello_only:
        interp = find_matching_keywords(blob, ["Interpello", "Interpelli"])
        if interp:
            return interp

    return []


_MESI_IT = {
    "gen": 1, "gennaio": 1, "feb": 2, "febbraio": 2, "mar": 3, "marzo": 3,
    "apr": 4, "aprile": 4, "mag": 5, "maggio": 5, "giu": 6, "giugno": 6,
    "lug": 7, "luglio": 7, "ago": 8, "agosto": 8, "set": 9, "settembre": 9,
    "ott": 10, "ottobre": 10, "nov": 11, "novembre": 11, "dic": 12, "dicembre": 12,
}


def parse_date_from_text(text: str) -> datetime | None:
    """Estrae una data dal testo (RFC 2822 RSS, ISO 8601, GG/MM/AAAA o formato testuale italiano)."""
    if not text:
        return None
    text = text.strip()

    # 1) RFC 2822 (standard pubDate RSS)
    try:
        dt = parsedate_to_datetime(text)
        return dt.replace(tzinfo=None)
    except Exception:
        pass

    # 2) ISO 8601: 2026-07-23 o 2026-07-23T14:00:00Z
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    # 3) GG/MM/AAAA o GG-MM-AAAA
    m = re.search(r"\b(\d{1,2})[/\-](\d{1,2})[/\-](\d{2,4})\b", text)
    if m:
        try:
            day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if year < 100:
                year += 2000
            return datetime(year, month, day)
        except ValueError:
            pass

    # 4) Formato testuale italiano: "23 luglio 2026" o "28 Nov 2025"
    m = re.search(r"\b(\d{1,2})\s+([a-zA-Zàèéìòù]+)\.?\s+(\d{4})\b", text, re.IGNORECASE)
    if m:
        day_s, month_s, year_s = m.group(1), m.group(2).lower().rstrip("."), m.group(3)
        month_num = _MESI_IT.get(month_s) or _MESI_IT.get(month_s[:3])
        if month_num:
            try:
                return datetime(int(year_s), month_num, int(day_s))
            except ValueError:
                pass

    # 5) Formato inverso siti scolastici (Design Italia): "2026 30 Mar" o "2024 23 Ago"
    m = re.search(r"\b(\d{4})\s+(\d{1,2})\s+([a-zA-Zàèéìòù]{3,10})\b", text, re.IGNORECASE)
    if m:
        year_s, day_s, month_s = m.group(1), m.group(2), m.group(3).lower().rstrip(".")
        month_num = _MESI_IT.get(month_s) or _MESI_IT.get(month_s[:3])
        if month_num:
            try:
                return datetime(int(year_s), month_num, int(day_s))
            except ValueError:
                pass

    return None


def is_recent(
    date_str: str,
    title: str = "",
    max_days: int = MAX_ITEM_AGE_DAYS,
    now: datetime | None = None,
) -> bool:
    """Verifica se la data di pubblicazione è entro gli ultimi `max_days` giorni."""
    ref = now or datetime.now()
    dt = parse_date_from_text(date_str)
    if dt is None and title:
        cand = parse_date_from_text(title)
        if cand and cand <= ref + timedelta(days=1):
            dt = cand
    if dt is None:
        return True
    cutoff = ref - timedelta(days=max_days)
    return dt >= cutoff


def format_date_it(date_str: str) -> str:
    """Formatta una stringa data di pubblicazione (non futura) in GG/MM/AAAA leggibile per Telegram."""
    dt = parse_date_from_text(date_str)
    if dt and dt <= datetime.now() + timedelta(days=1):
        return dt.strftime("%d/%m/%Y")
    return ""


def parse_rss_xml(xml_bytes: bytes) -> list[dict]:
    """Analizza bytes XML di un feed RSS 2.0 o Atom."""
    root = ET.fromstring(xml_bytes)
    items = []

    # RSS 2.0 <item>
    for item in root.findall(".//item"):
        title = strip_html(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        desc = item.findtext("description") or ""
        for child in item:
            if child.tag.endswith("encoded") and child.text:
                desc = child.text
                break
        if title and link:
            items.append({
                "title": title,
                "href": link,
                "dateStr": pub_date,
                "content": strip_html(desc),
            })

    # Atom <entry> fallback
    if not items:
        for entry in root.findall(".//{http://www.w3.org/2005/Atom}entry"):
            title = strip_html(entry.findtext("{http://www.w3.org/2005/Atom}title") or "")
            link_el = entry.find("{http://www.w3.org/2005/Atom}link")
            link = (link_el.get("href") if link_el is not None else "") or ""
            pub_date = (
                entry.findtext("{http://www.w3.org/2005/Atom}published")
                or entry.findtext("{http://www.w3.org/2005/Atom}updated")
                or ""
            ).strip()
            summary = (
                entry.findtext("{http://www.w3.org/2005/Atom}content")
                or entry.findtext("{http://www.w3.org/2005/Atom}summary")
                or ""
            )
            if title and link:
                items.append({
                    "title": title,
                    "href": link,
                    "dateStr": pub_date,
                    "content": strip_html(summary),
                })

    return items


async def fetch_rss_items(
    feed_url: str,
    timeout: int = 15,
    client: httpx.AsyncClient | None = None,
) -> list[dict]:
    """
    Scarica e analizza un feed RSS/Atom via httpx.
    Restituisce una lista di dict: {'title', 'href', 'dateStr', 'content'}.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0 Safari/537.36",
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    }
    if client is not None:
        resp = await client.get(feed_url, headers=headers)
        resp.raise_for_status()
        return parse_rss_xml(resp.content)

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, verify=False) as own_client:
        resp = await own_client.get(feed_url, headers=headers)
        resp.raise_for_status()
        return parse_rss_xml(resp.content)


def format_telegram_alert(
    header: str,
    emoji: str,
    title: str,
    href: str,
    matched_kw: list[str] | None = None,
    date_str: str = "",
    ente: str = "",
    scadenza: str = "",
    preview: str = "",
    hashtags: str = "",
    ai_badge: str = "",
) -> str:
    """Costruisce un messaggio HTML pulito, sicuro e uniforme per Telegram."""
    safe_header = escape_html(header)
    safe_title  = escape_html(normalize_text(title))
    safe_href   = escape_html(href)

    lines: list[str] = []
    if ai_badge:
        lines.append(f"<b>{escape_html(ai_badge)}</b>")
    lines.append(f"{emoji} <b>{safe_header}</b>")
    lines.append("")
    lines.append(f"📌 <b>{safe_title}</b>")

    if ente:
        lines.append(f"🏛️ Ente: <b>{escape_html(ente)}</b>")

    pub_fmt = format_date_it(date_str)
    if pub_fmt:
        lines.append(f"📅 Pubblicato: {pub_fmt}")

    if scadenza:
        scad_fmt = format_date_it(scadenza) or escape_html(scadenza)
        lines.append(f"⏰ Scadenza: <b>{scad_fmt}</b>")

    if matched_kw:
        kw_str = ", ".join(escape_html(k) for k in matched_kw)
        lines.append(f"🔑 Keyword: <code>{kw_str}</code>")

    if preview:
        clean_p = clean_preview(preview, max_len=240)
        if clean_p and clean_p.lower() not in safe_title.lower():
            lines.append(f"\n📝 <i>{clean_p}</i>")

    if safe_href:
        lines.append(f"\n🔗 <a href='{safe_href}'>Apri bando / avviso</a>")

    if hashtags:
        lines.append(f"\n{hashtags}")

    return "\n".join(lines)
