import asyncio
import logging
import re
from urllib.parse import urljoin
import httpx
from bs4 import BeautifulSoup, Tag

from core.config import HTTP_MAX_CONCURRENCY, HTTP_RETRIES, HTTP_TIMEOUT

log = logging.getLogger("bandi-monitor.html")

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "it-IT,it;q=0.9,en;q=0.8",
}

_DATE_RE = re.compile(
    r"(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}"
    r"|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}\s+(?:gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\.?\s+\d{4}"
    r"|\d{4}\s+\d{1,2}\s+(?:gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\.?)",
    re.IGNORECASE,
)

_IGNORED_FRAGMENTS = frozenset({
    "", "content", "main-container", "main-nav", "footer", "footer-widget", "menuconcorsi",
})

_EXCLUDED_ANCESTOR_TAGS = frozenset({"nav", "header", "footer"})
_EXCLUDED_ANCESTOR_IDS = frozenset({"footer-widget", "social-nav-footer"})


def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _is_in_excluded_section(el: Tag, exclude_italsoft: bool = False) -> bool:
    """True se l'elemento discende da nav/header/footer, menu o card NuvolaPA già estratte."""
    for parent in el.parents:
        if not isinstance(parent, Tag):
            continue
        if parent.name in _EXCLUDED_ANCESTOR_TAGS:
            return True
        if parent.get("id") in _EXCLUDED_ANCESTOR_IDS:
            return True
        classes = parent.get("class") or []
        if "menu-item" in classes:
            return True
        if exclude_italsoft and "italsoft-alert" in classes:
            return True
    return False


def _closest_container(el: Tag) -> Tag | None:
    for parent in el.parents:
        if not isinstance(parent, Tag):
            continue
        if parent.name in ("article", "li", "tr", "td"):
            return parent
        classes = parent.get("class") or []
        if any(c in ("card", "news-item") for c in classes):
            return parent
        if parent.name == "div":
            return parent
    return None


def parse_html_links(html_text: str, base_url: str) -> list[dict]:
    """
    Estrae bandi, card NuvolaPA (.italsoft-alert), righe Albo Pretorio (table tr)
    e link/articoli da una pagina HTML usando BeautifulSoup (stdlib html.parser).
    Replica la logica DOM di core/js_snippets.py senza browser headless.
    """
    if not html_text:
        return []

    soup = BeautifulSoup(html_text, "html.parser")
    results: list[dict] = []
    seen: set[str] = set()

    # 1. NuvolaPA / Italsoft Bandi cards (.italsoft-alert)
    italsoft_boxes = soup.select(".italsoft-alert")
    for box in italsoft_boxes:
        heading = box.find(["h2", "h3"])
        if not heading:
            continue
        title = _collapse_ws(heading.get_text(" ", strip=True))
        if len(title) <= 10:
            continue

        link_el = None
        for a in box.find_all("a", href=True):
            h = a.get("href", "").strip()
            if "vediAllegato" in h:
                link_el = a
                break
        if link_el is None:
            for a in box.find_all("a", href=True):
                h = a.get("href", "").strip()
                if h.startswith("http") or h.startswith("/"):
                    link_el = a
                    break

        href = urljoin(base_url, link_el.get("href", "").strip()) if link_el else base_url
        box_text = _collapse_ws(box.get_text(" ", strip=True))
        m_dal = re.search(r"dal\s+(\d{1,2}/\d{1,2}/\d{4})", box_text, re.IGNORECASE)
        m_any = _DATE_RE.search(box_text)
        date_str = m_dal.group(1) if m_dal else (m_any.group(0) if m_any else "")

        key = title[:120]
        if key not in seen:
            seen.add(key)
            results.append({
                "text": title,
                "href": href,
                "dateStr": date_str,
                "content": box_text[:350],
            })

    # 2. NuvolaPA / Albo Pretorio table rows (table tr con >= 5 celle td)
    for tr in soup.select("table tr"):
        tds = tr.find_all("td")
        if len(tds) < 5:
            continue
        row_text = _collapse_ws(tr.get_text(" ", strip=True))
        if len(row_text) <= 25 or row_text.startswith("N. Reg"):
            continue
        m = _DATE_RE.search(row_text)
        date_str = m.group(0) if m else ""
        link_el = tr.find("a", href=True)
        href = urljoin(base_url, link_el.get("href", "").strip()) if link_el else base_url
        key = row_text[:120]
        if key not in seen:
            seen.add(key)
            results.append({
                "text": row_text[:260],
                "href": href,
                "dateStr": date_str,
                "content": "",
            })

    # 3. Articoli / blocchi notizia standard e link fuori da nav/header/footer
    has_italsoft = len(italsoft_boxes) > 0
    for a in soup.find_all("a", href=True):
        if _is_in_excluded_section(a, exclude_italsoft=True):
            continue
        raw_href = (a.get("href") or "").strip()
        if not raw_href or raw_href.startswith(("javascript:", "mailto:", "tel:")):
            continue
        href = urljoin(base_url, raw_href)
        if "facebook.com/sharer" in href:
            continue
        if has_italsoft and "event=vediAllegato" in href:
            continue
        if "#" in href:
            frag = href.split("#", 1)[1]
            if frag in _IGNORED_FRAGMENTS:
                continue

        text = _collapse_ws(a.get_text(" ", strip=True))
        if len(text) <= 8 or href in seen:
            continue
        seen.add(href)

        date_str = ""
        container = _closest_container(a)
        time_el = a.find("time")
        if time_el is None and container is not None:
            time_el = container.find("time")
            if time_el is None:
                for cand in container.find_all(True):
                    cls_str = " ".join(cand.get("class") or []).lower()
                    if "date" in cls_str or "data" in cls_str:
                        time_el = cand
                        break

        if time_el is not None:
            date_str = (time_el.get("datetime") or _collapse_ws(time_el.get_text(" ", strip=True))).strip()

        if not date_str and container is not None:
            parent_text = _collapse_ws(container.get_text(" ", strip=True))
            m = _DATE_RE.search(parent_text)
            if m:
                date_str = m.group(0)

        results.append({
            "text": text,
            "href": href,
            "dateStr": date_str,
            "content": "",
        })

    return results


def parse_html_cards(html_text: str, base_url: str) -> list[dict]:
    """Estrae blocchi card/article (usato in particolare su Polizia di Stato)."""
    if not html_text:
        return []

    soup = BeautifulSoup(html_text, "html.parser")
    results: list[dict] = []
    seen: set[str] = set()

    selectors = [
        "article",
        ".card",
        ".concorso",
        ".bando",
        ".news-item",
        "[class*='result']",
        "[class*='item']",
        "[class*='entry']",
    ]
    for sel in selectors:
        for el in soup.select(sel):
            if _is_in_excluded_section(el, exclude_italsoft=False):
                continue
            text = _collapse_ws(el.get_text(" ", strip=True))
            if len(text) <= 15:
                continue
            key = text[:80]
            if key in seen:
                continue
            seen.add(key)
            link = el.find("a", href=True)
            href = urljoin(base_url, link.get("href", "").strip()) if link else ""
            m = _DATE_RE.search(text)
            date_str = m.group(0) if m else ""
            results.append({
                "text": text[:300],
                "href": href,
                "dateStr": date_str,
                "content": "",
            })

    return results


def create_http_client(timeout: float = HTTP_TIMEOUT) -> httpx.AsyncClient:
    """Crea un client httpx condiviso configurato per siti PA italiani."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout, connect=10.0),
        follow_redirects=True,
        verify=False,
        headers=DEFAULT_HEADERS,
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
    )


async def fetch_text(
    client: httpx.AsyncClient,
    url: str,
    *,
    semaphore: asyncio.Semaphore | None = None,
    retries: int = HTTP_RETRIES,
    headers: dict | None = None,
) -> tuple[str, str]:
    """
    Scarica un URL con semaforo opzionale e retry leggero su errori transitori.
    Restituisce (response_text, final_url).
    """
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            if semaphore is not None:
                async with semaphore:
                    resp = await client.get(url, headers=headers)
            else:
                resp = await client.get(url, headers=headers)
            if resp.status_code >= 500 and attempt < retries:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.text, str(resp.url)
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_exc = exc
            # Non ritentare su 404/403/400 definitivi
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                raise
            if attempt < retries:
                await asyncio.sleep(0.8 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


async def fetch_many_html(
    client: httpx.AsyncClient,
    urls: list[str],
    *,
    include_cards: bool = False,
    concurrency: int = HTTP_MAX_CONCURRENCY,
    target_label: str = "",
) -> tuple[list[tuple[str, list[dict]]], list[str]]:
    """
    Scarica e fa il parsing HTML di più URL in concorrenza (Semaphore).
    Restituisce:
      - lista di (url, items) per ogni URL riuscito
      - lista di messaggi d'errore per gli URL falliti
    """
    sem = asyncio.Semaphore(concurrency)

    async def _one(url: str):
        try:
            log.info(f"[{target_label}] HTML → {url}")
            html_text, final_url = await fetch_text(client, url, semaphore=sem)
            items = parse_html_links(html_text, final_url)
            if include_cards:
                cards = parse_html_cards(html_text, final_url)
                seen_keys: set[str] = set()
                merged: list[dict] = []
                for it in items + cards:
                    h = (it.get("href") or "").strip()
                    t = _collapse_ws((it.get("text") or "").lower())[:100]
                    if (h and h in seen_keys) or (t and t in seen_keys):
                        continue
                    if h:
                        seen_keys.add(h)
                    if t:
                        seen_keys.add(t)
                    merged.append(it)
                items = merged
            return url, items, None
        except Exception as exc:
            err = f"{url}: {exc}"
            log.warning(f"[{target_label}] Errore HTML su {err}")
            return url, [], err

    outcomes = await asyncio.gather(*(_one(u) for u in urls))
    ok_results: list[tuple[str, list[dict]]] = []
    errors: list[str] = []
    for url, items, err in outcomes:
        if err:
            errors.append(err)
        else:
            ok_results.append((url, items))
    return ok_results, errors
