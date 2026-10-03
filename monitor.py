"""
Bandi Monitor — Monitoraggio automatico bandi, interpelli e concorsi pubblici.
Anno Scolastico 2026/2027 — Versione 3.0

Gestito da PM2, gira h24 con 2 cicli al giorno (ogni 12 ore).

Target:
  0. USP Rimini — Ufficio Scolastico Provinciale (interpelli/avvisi)
  1. ISISS Gobetti De Gasperi (Morciano) — News / Albo Pretorio
  2. Portale InPA — Provincia di Rimini / Valconca (solo Area Istruttori)
         + Polizia di Stato / Polizia Locale (nazionale, senza filtro geo)
  3. Comuni: San Clemente, Morciano di Romagna, Misano Adriatico
  4. Istituti Comprensivi locali (elementari + medie del territorio)
  5. [NUOVO] Polizia di Stato — concorsips.interno.gov.it
"""

import asyncio
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from dotenv import load_dotenv
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

# ---------------------------------------------------------------------------
# Configurazione globale
# ---------------------------------------------------------------------------

load_dotenv()

TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID: str   = os.getenv("TELEGRAM_CHAT_ID", "")

SENT_ALERTS_FILE      = Path(__file__).parent / "sent_alerts.json"
LOG_FILE              = Path(__file__).parent / "monitor.log"
CHECK_INTERVAL_SECONDS = 43200  # 12 ore

# Filtro data: ignora bandi pubblicati da più di N giorni
# Abbastanza ampio per non perdere bandi recenti ma abbastanza stretto
# da escludere archivi storici. Abbassare a 30 per filtrare più aggressivamente.
MAX_ITEM_AGE_DAYS = 15

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
log = logging.getLogger("bandi-monitor")

# ---------------------------------------------------------------------------
# Timeout Playwright (ms)
# ---------------------------------------------------------------------------

PAGE_TIMEOUT    = 35_000   # navigazione pagina
ELEMENT_TIMEOUT = 15_000   # attesa elemento specifico

# ---------------------------------------------------------------------------
# KEYWORD & FILTRI
# ---------------------------------------------------------------------------

# TARGET 0 — USP Rimini
KEYWORDS_USP = [
    "Interpello",
    "B-16",
    "Informatica",
    "ADSS",
    "Sostegno superiore",
    "Assistente Tecnico",
    "AT informatica",
    "AT area informatica",
]

# TARGET 4 — IC locali (elementari + medie del territorio)
KEYWORDS_IC = [
    "B-16",
    "Informatica",
    "Assistente Tecnico",
    "AT",
    "Interpello",
    "ATA",
]
# Esclusioni per evitare falsi positivi su 'AT' (troppo generico da solo)
KEYWORDS_IC_EXCLUDE = [
    "Laurea",
    "Categoria A",
    "Cat. A",
    "Categoria B",
    "Cat. B",
]

IC_CONFIG: list[dict] = [
    {
        "name":  "IC Valle del Conca (Morciano / San Clemente)",
        "emoji": "\U0001f3eb",
        "cod":   "RNIC80800C",
        "urls": [
            # Homepage — senza www (redirige a www automaticamente)
            "https://icvalledelconca.edu.it/",
            # Albo pretorio (verificato OK via Playwright)
            "https://icvalledelconca.edu.it/servizio/albo-pretorio/",
            "https://icvalledelconca.edu.it/albo-pretorio",
            # Sezioni personale ATA e avvisi
            "https://icvalledelconca.edu.it/argomento/personale-ata/",
            "https://icvalledelconca.edu.it/la-segreteria-comunica/",
            # Bandi di concorso (amm. trasparente)
            "https://icvalledelconca.edu.it/amministrazione-trasparente/bandi-di-concorso",
        ],
    },
    {
        "name":  "IC Misano Adriatico",
        "emoji": "\U0001f3d6\ufe0f",
        "cod":   "RNIC80700L",
        "urls": [
            # Homepage
            "https://www.icmisano.edu.it/",
            # Albo pretorio (verificato OK via Playwright)
            "https://www.icmisano.edu.it/albo-pretorio",
            # Sezioni personale ATA e comunicazioni segreteria
            "https://www.icmisano.edu.it/argomento/personale-ata/",
            "https://www.icmisano.edu.it/la-segreteria-comunica/",
            # Bandi di concorso
            "https://www.icmisano.edu.it/amministrazione-trasparente/bandi-di-concorso",
        ],
    },
]

# TARGET 1 — ISISS Gobetti
KEYWORDS_GOBETTI = [
    "B-16",
    "Informatica",
    "ADSS",
    "Sostegno",
    "Assistente Tecnico",
]

# ---------------------------------------------------------------------------
# InPA — CONFIGURAZIONE RICERCHE
# ---------------------------------------------------------------------------

# TARGET 2a — InPA LOCALE (Provincia di Rimini) — Area Istruttori / Cat. C
# Ricerca a livello di PROVINCIA (più ampio dei singoli comuni)
INPA_PROVINCE_LOCALE = ["Rimini"]
# Comuni specifici aggiuntivi per ricerche più mirate
INPA_COMUNI = ["San Clemente", "Morciano di Romagna", "Misano Adriatico", "Rimini"]

KEYWORDS_INPA_LOCALE_INCLUDE = [
    "Istruttore Informatico",
    "Istruttore Amministrativo",
    "Polizia Locale",
    "Agente di Polizia Locale",
    "Vigile",
    "Informatico",
    "Istruttore",
    "Operatore",
    "Assistente",
]

# TARGET 2b — InPA POLIZIA (nazionale, NESSUN filtro geo)
# I concorsi PS/GdF sono nazionali — nessun filtro geografico
KEYWORDS_INPA_POLIZIA_INCLUDE = [
    "Polizia di Stato",
    "Polizia Locale",
    "Vigile",
    "Istruttore Informatico",
    "Istruttore Amministrativo",
    "Vice Ispettore",
    "Sovrintendente",
    "Ispettore Tecnico",
    "Assistente Tecnico",
    "Agente Tecnico",
    "Telematica",
    "Informatica Polizia",
    "Operatore Tecnico Polizia",
]

# Esclusioni comuni a tutte le ricerche InPA
KEYWORDS_INPA_EXCLUDE = [
    "Funzionario",
    "Categoria D",
    "Cat. D",
    "Cat D",
    "Direttore",
    "Dirigente",
]

# TARGET 5 — Polizia di Stato
# Parole chiave STRETTE: devono indicare un concorso/bando, non una notizia
KEYWORDS_POLIZIA = [
    "Ispettore Tecnico",
    "Agente Tecnico",
    "Telematica",
    "concorso",
    "bando",
    "selezione",
    "reclutamento",
    "posti",
]

# Esclusioni esplicite per la Polizia (notizie, comunicati, ecc.)
KEYWORDS_POLIZIA_EXCLUDE = [
    "notizia",
    "fermata",
    "frode",
    "comunicato",
    "operazione",
    "blitz",
    "sequestro",
    "arresti",
    "criminalit",
    "detenuto",
    "indagine",
]

# URL Polizia di Stato — solo URL verificati (concorsips.interno.gov.it
# risulta ERR_NAME_NOT_RESOLVED da questa macchina)
POLIZIA_URLS = [
    "https://www.poliziadistato.it/articolo/concorsi-pubblici",
    "https://www.poliziadistato.it/articolo/view/20028",
    "https://www.poliziadistato.it/concorsi",
]

# TARGET 3 — Siti Comunali
KEYWORDS_COMUNI = [
    "Polizia Locale",
    "Istruttore",
    "Amministrativo",
    "Informatico",
    "Ufficio",
]

# ---------------------------------------------------------------------------
# Gestione sent_alerts.json
# ---------------------------------------------------------------------------


def load_sent_alerts() -> set:
    """Carica gli identificatori già notificati dal file JSON locale."""
    if SENT_ALERTS_FILE.exists():
        try:
            with open(SENT_ALERTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return set(data.get("sent", []))
        except (json.JSONDecodeError, KeyError) as exc:
            log.warning(f"Errore lettura sent_alerts.json: {exc} — ricreo il file.")
    return set()


def save_sent_alerts(sent: set) -> None:
    """Persiste l'insieme degli identificatori notificati su disco."""
    with open(SENT_ALERTS_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {"sent": list(sent), "updated_at": datetime.now().isoformat()},
            f,
            ensure_ascii=False,
            indent=2,
        )


def is_new(identifier: str, sent: set) -> bool:
    """Restituisce True se l'identificatore non è ancora stato notificato."""
    return identifier not in sent


def mark_sent(identifier: str, sent: set) -> None:
    """Registra l'identificatore come notificato e salva su disco."""
    sent.add(identifier)
    save_sent_alerts(sent)


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------


async def send_telegram_message(text: str) -> None:
    """Invia un messaggio HTML via Telegram Bot API (async, con retry)."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        log.error("Token Telegram non configurati — controlla il file .env.")
        return

    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }

    for attempt in range(1, 4):          # max 3 tentativi
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.post(api_url, json=payload)
            if resp.status_code == 200:
                log.info(f"Telegram ✓ — {text[:70]}…")
                return
            log.warning(f"Telegram HTTP {resp.status_code} (tentativo {attempt}): {resp.text[:200]}")
        except httpx.RequestError as exc:
            log.warning(f"Telegram errore di rete (tentativo {attempt}): {exc}")
        await asyncio.sleep(3 * attempt)

    log.error("Telegram — impossibile inviare il messaggio dopo 3 tentativi.")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def matches_keywords(text: str, keywords: list[str]) -> bool:
    """True se almeno una keyword è presente nel testo (case-insensitive)."""
    t = text.lower()
    return any(kw.lower() in t for kw in keywords)


def excluded_by_keywords(text: str, excludes: list[str]) -> bool:
    """True se il testo contiene almeno una delle keyword di esclusione."""
    t = text.lower()
    return any(ex.lower() in t for ex in excludes)


_MESI_IT = {
    "gen": 1, "gennaio": 1,
    "feb": 2, "febbraio": 2,
    "mar": 3, "marzo": 3,
    "apr": 4, "aprile": 4,
    "mag": 5, "maggio": 5,
    "giu": 6, "giugno": 6,
    "lug": 7, "luglio": 7,
    "ago": 8, "agosto": 8,
    "set": 9, "settembre": 9,
    "ott": 10, "ottobre": 10,
    "nov": 11, "novembre": 11,
    "dic": 12, "dicembre": 12,
}


def parse_date_from_text(text: str) -> datetime | None:
    """
    Prova a estrarre una data dal testo usando pattern comuni italiani.
    Usa re.search per trovare la data in qualsiasi posizione del testo.
    Restituisce un oggetto datetime oppure None se non trova nulla.
    """
    if not text:
        return None
    text = text.strip()

    # ISO 8601: 2026-07-23 o 2026-07-23T14:00:00
    m = re.search(r'(\d{4})-(\d{2})-(\d{2})', text)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    # Formato GG/MM/AAAA o GG-MM-AAAA
    m = re.search(r'(\d{1,2})[/\-](\d{1,2})[/\-](\d{2,4})', text)
    if m:
        try:
            day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if year < 100:
                year += 2000
            return datetime(year, month, day)
        except ValueError:
            pass

    # Formato testuale italiano: "23 luglio 2026" o "23 lug. 2026"
    m = re.search(
        r'(\d{1,2})\s+([a-zA-Zàèéìòù]+)\.?\s+(\d{4})',
        text,
        re.IGNORECASE,
    )
    if m:
        day_s, month_s, year_s = m.group(1), m.group(2).lower().rstrip('.'), m.group(3)
        month_num = _MESI_IT.get(month_s) or _MESI_IT.get(month_s[:3])
        if month_num:
            try:
                return datetime(int(year_s), month_num, int(day_s))
            except ValueError:
                pass

    return None


def is_recent(date_str: str, title: str = "", max_days: int = MAX_ITEM_AGE_DAYS) -> bool:
    """
    Restituisce True se la data estratta da date_str (o da title come fallback)
    e' entro gli ultimi max_days giorni rispetto ad oggi (cutoff esclusivo).
    Se non riesce a trovare alcuna data lascia passare l'elemento (safe default).
    """
    dt = parse_date_from_text(date_str) or parse_date_from_text(title)
    if dt is None:
        # Nessuna data trovata -> non filtriamo (lasciamo passare)
        return True
    cutoff = datetime.now() - timedelta(days=max_days)
    # dt >= cutoff significa "non piu' vecchio di max_days giorni"
    # Esattamente max_days fa cade sul boundary e viene escluso (< cutoff)
    return dt > cutoff


# JS snippet riutilizzabile: raccoglie tutti i link <a> visibili di una pagina
# Raccoglie anche l'attributo datetime dal tag <time> più vicino al link
_JS_COLLECT_LINKS = r"""
() => {
    const results = [];
    const seen = new Set();
    document.querySelectorAll('a').forEach(a => {
        const text = (a.innerText || a.textContent || '').trim();
        const href = a.href || '';
        if (text.length > 4 && href && !seen.has(href)) {
            seen.add(href);
            // Cerca un attributo datetime nel tag <time> vicino al link
            let dateStr = '';
            const timeEl = a.querySelector('time') ||
                           a.closest('article, li, div, td')?.querySelector('time');
            if (timeEl) {
                dateStr = timeEl.getAttribute('datetime') || timeEl.innerText || '';
            }
            // Fallback: cerca testo con pattern data nell'elemento parent
            if (!dateStr) {
                const parent = a.closest('article, li, div, tr, td') || a.parentElement;
                const parentText = parent ? (parent.innerText || parent.textContent || '') : '';
                const m = parentText.match(
                    /(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\.?\s+\d{4})/i
                );
                if (m) dateStr = m[0];
            }
            results.push({ text, href, dateStr });
        }
    });
    return results;
}
"""

# JS snippet: raccoglie testo da card/articoli (utile per SPA come concorsips)
_JS_COLLECT_CARDS = """
() => {
    const results = [];
    const seen = new Set();
    const selectors = [
        'article', '.card', '.concorso', '.bando', '.news-item',
        '[class*="result"]', '[class*="item"]', '[class*="entry"]'
    ];
    selectors.forEach(sel => {
        document.querySelectorAll(sel).forEach(el => {
            const text = (el.innerText || el.textContent || '').trim();
            const link = el.querySelector('a');
            const href = link ? link.href : '';
            if (text.length > 10 && !seen.has(text.slice(0, 80))) {
                seen.add(text.slice(0, 80));
                results.push({ text: text.slice(0, 300), href });
            }
        });
    });
    return results;
}"""

# ---------------------------------------------------------------------------
# TARGET 0 — USP Rimini
# ---------------------------------------------------------------------------

USP_URLS = [
    # Sito provinciale Rimini (verificato 200 OK)
    "https://rn.istruzioneer.gov.it/",
    "https://rn.istruzioneer.gov.it/?s=interpello",
    "https://rn.istruzioneer.gov.it/?s=B-16",
    # Homepage USR Emilia-Romagna (www. obbligatorio — senza www da 404)
    "https://www.istruzioneer.gov.it/",
    # Sezione avvisi/incarichi dirigenziali (verificata OK)
    "https://www.istruzioneer.gov.it/category/avvisi-incarichi-dirigenziali-ii-fascia/",
    # Albo pretorio (verificato OK via Playwright)
    "https://www.istruzioneer.gov.it/albo-pretorio",
    # Amministrazione trasparente — bandi concorso
    "https://www.istruzioneer.gov.it/amministrazione-trasparente/",
    "https://www.istruzioneer.gov.it/amministrazione-trasparente/bandi-di-concorso",
    # Ricerche dirette sul sito per interpelli e bandi specifici
    "https://www.istruzioneer.gov.it/?s=interpello+rimini",
    "https://www.istruzioneer.gov.it/?s=B-16+rimini",
    "https://www.istruzioneer.gov.it/?s=assistente+tecnico+rimini",
]


async def check_usp_rimini(page, sent: set) -> None:
    """
    Monitora gli interpelli/avvisi dell'USP Rimini (Ambito Territoriale).
    Keywords: Interpello, B-16, Informatica, ADSS, Sostegno superiore, Assistente Tecnico.
    """
    target = "USP Rimini"

    for url in USP_URLS:
        try:
            log.info(f"[{target}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            items = await page.evaluate(_JS_COLLECT_LINKS)

            for item in items:
                title    = item.get("text", "").strip()
                href     = item.get("href", "").strip()
                date_str = item.get("dateStr", "").strip()

                if not matches_keywords(title, KEYWORDS_USP):
                    continue

                if not is_recent(date_str, title):
                    log.info(f"[{target}] SKIP (troppo vecchio): {title[:80]}")
                    continue

                slug = re.sub(r'\s+', ' ', title.lower()[:120])
                identifier = f"usp::{slug}"
                if not is_new(identifier, sent):
                    continue

                msg = (
                    f"🎓 <b>USP Rimini — Nuovo Avviso/Interpello</b>\n\n"
                    f"📌 <b>{title}</b>\n"
                    f"🔗 <a href='{href}'>{href}</a>\n\n"
                    f"#usp #interpello #scuola #rimini"
                )
                await send_telegram_message(msg)
                mark_sent(identifier, sent)

        except PlaywrightTimeoutError:
            log.warning(f"[{target}] Timeout su {url} — salto.")
        except Exception as exc:
            log.error(f"[{target}] Errore su {url}: {exc}")


# ---------------------------------------------------------------------------
# TARGET 1 — ISISS Gobetti De Gasperi
# ---------------------------------------------------------------------------

# Gobetti URLs — verificati OK via Playwright (check_sites.py)
GOBETTI_URLS = [
    # Homepage e sezioni principali
    "https://www.isissgobetti.edu.it",
    # Albo sindacale (sezione dedicata — verificata OK con contenuto)\
    "https://www.isissgobetti.edu.it/argomento/albo-sindacale/",
    # Sezione concorsi (verificata OK)
    "https://www.isissgobetti.edu.it/argomento/concorsi/",
    # Albo pretorio
    "https://www.isissgobetti.edu.it/albo-pretorio",
    # Personale scolastico
    "https://www.isissgobetti.edu.it/tipologia-servizio/personale-scolastico/",
    # Bandi di concorso (amm. trasparente)
    "https://www.isissgobetti.edu.it/amministrazione-trasparente/bandi-di-concorso",
    # Circolari e avvisi
    "https://www.isissgobetti.edu.it/index.php/avvisi",
    "https://www.isissgobetti.edu.it/index.php/circolari",
]


async def check_gobetti(page, sent: set) -> None:
    """
    Monitora News / Albo Pretorio dell'ISISS Gobetti De Gasperi.
    Keywords: B-16, Informatica, ADSS, Sostegno, Assistente Tecnico.
    """
    target = "ISISS Gobetti"

    for url in GOBETTI_URLS:
        try:
            log.info(f"[{target}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            items = await page.evaluate(_JS_COLLECT_LINKS)

            for item in items:
                title    = item.get("text", "").strip()
                href     = item.get("href", "").strip()
                date_str = item.get("dateStr", "").strip()

                if not matches_keywords(title, KEYWORDS_GOBETTI):
                    continue

                if not is_recent(date_str, title):
                    log.info(f"[{target}] SKIP (troppo vecchio): {title[:80]}")
                    continue

                slug = re.sub(r'\s+', ' ', title.lower()[:120])
                identifier = f"gobetti::{href or slug}"
                if not is_new(identifier, sent):
                    continue

                msg = (
                    f"🏫 <b>ISISS Gobetti — Nuovo Bando/Avviso</b>\n\n"
                    f"📌 <b>{title}</b>\n"
                    f"🔗 <a href='{href}'>{href}</a>\n\n"
                    f"#bandi #gobetti #scuola"
                )
                await send_telegram_message(msg)
                mark_sent(identifier, sent)

        except PlaywrightTimeoutError:
            log.warning(f"[{target}] Timeout su {url} — salto.")
        except Exception as exc:
            log.error(f"[{target}] Errore su {url}: {exc}")


# ---------------------------------------------------------------------------
# TARGET 2 — Portale InPA
# ---------------------------------------------------------------------------
#
# Strategia a due livelli:
#   1° — API JSON diretta (httpx, più veloce e affidabile)
#   2° — Fallback Playwright (rendering completo Angular/SPA)
#
# InPA espone una API REST pubblica sotto /wp-json/wp/v2/
# Le chiamate dirette evitano il rendering JS e gestiscono meglio la paginazione.
# ---------------------------------------------------------------------------

# URL base InPA
_INPA_BASE     = "https://www.inpa.gov.it"
# NOTA: /opportunita-di-lavoro/concorsi-pubblici restituisce 404
# URL corretto verificato via Playwright: /bandi-e-avvisi/
_INPA_SEARCH   = f"{_INPA_BASE}/bandi-e-avvisi/"
# regioneId verificati via DOM Angular:
#   -1 = Nazionale, 5 = Emilia Romagna
_INPA_REGION_EMILIA = "5"
_INPA_API_BASE = "https://api.inpa.gov.it"  # non usato (403)

# Selettori JS per il contenuto delle card InPA (Angular)
_JS_INPA_CARDS = """
() => {
    const results = [];
    const seen = new Set();
    // InPA usa tag personalizzati Angular + classi mat-card / card-concorso
    const selectors = [
        'app-card-concorso', 'app-concorso-card', 'mat-card',
        '.card-concorso', '.concorso-card', '.opportunity-card',
        '[class*="concorso"]', '[class*="bando"]', '[class*="card"]',
        'article', 'li.risultato', 'li.bando'
    ];
    selectors.forEach(sel => {
        try {
            document.querySelectorAll(sel).forEach(el => {
                const text = (el.innerText || el.textContent || '').trim();
                const link = el.querySelector('a[href]');
                const href = link ? link.href : '';
                const key  = (href || text).slice(0, 100);
                if (text.length > 15 && !seen.has(key)) {
                    seen.add(key);
                    results.push({ text: text.slice(0, 400), href });
                }
            });
        } catch(e) {}
    });
    return results;
}
"""


async def _inpa_api_search(
    keywords: list[str],
    include_kw: list[str],
    exclude_kw: list[str],
    prefix: str,
    label: str,
    sent: set,
    provincia: str = "",
    comune: str = "",
    max_pages: int = 3,
) -> list[dict]:
    """
    DISABILITATA: InPA blocca tutte le chiamate REST con 403 Forbidden.
    Restituisce subito lista vuota; il fallback Playwright gestirà la ricerca.
    """
    log.info(
        f"[InPA-API/{prefix}] REST API InPA risponde 403 — "
        f"salto direttamente a Playwright."
    )
    return []


async def _inpa_playwright_search(
    page,
    keywords: list[str],
    include_kw: list[str],
    exclude_kw: list[str],
    prefix: str,
    label: str,
    sent: set,
    provincia: str = "",
    comune: str = "",
    max_pages: int = 2,
) -> list[dict]:
    """
    Fallback: scansione InPA via Playwright.
    Supporta paginazione tramite parametro &page= nell'URL.
    """
    found: list[dict] = []

    for keyword in keywords:
        for page_num in range(1, max_pages + 1):
            # URL InPA con parametri verificati via DOM Angular:
            # - text=    ricerca testuale (input name='text')
            # - regioneId= filtro regione (select name='regioneId'; 5=Emilia Romagna, -1=Nazionale)
            # - ente=    filtro ente (input name='ente', testo libero)
            # - status=  OPEN|CLOSED (default: tutti)
            # - page_num= paginazione (hidden input)
            params_parts = [f"text={keyword.replace(' ', '+')}", f"page_num={page_num - 1}"]
            if provincia:
                # provincia viene passata come regioneId numerico
                params_parts.append(f"regioneId={_INPA_REGION_EMILIA}")
            if comune:
                params_parts.append(f"ente={comune.replace(' ', '+')}")
            search_url = f"{_INPA_SEARCH}?{'&'.join(params_parts)}"

            try:
                log.info(f"[InPA-PW/{prefix}] '{keyword}' pg.{page_num} → {search_url}")
                await page.goto(search_url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
                await page.wait_for_timeout(4000)  # lascia caricare Angular

                # Prova ad aspettare gli elementi card InPA
                try:
                    await page.wait_for_selector(
                        "app-card-concorso, mat-card, [class*='concorso'], "
                        "[class*='card'], article, h2, h3",
                        timeout=ELEMENT_TIMEOUT,
                    )
                except PlaywrightTimeoutError:
                    log.warning(f"[InPA-PW/{prefix}] Nessun elemento dopo attesa — '{keyword}' pg.{page_num}.")

                # Raccolta da entrambi gli estrattori
                links_data = await page.evaluate(_JS_COLLECT_LINKS)
                cards_data = await page.evaluate(_JS_INPA_CARDS)

                # Merge deduplicato per href
                seen_hrefs: set[str] = set()
                all_items: list[dict] = []
                for item in links_data + cards_data:
                    h = item.get("href", "")
                    key = h or item.get("text", "")[:80]
                    if key in seen_hrefs:
                        continue
                    seen_hrefs.add(key)
                    all_items.append(item)

                page_has_results = False
                for item in all_items:
                    title    = item.get("text", "").strip()
                    href     = item.get("href", "").strip()
                    date_str = item.get("dateStr", "").strip()

                    if not title or len(title) < 10:
                        continue
                    if not matches_keywords(title, include_kw):
                        continue
                    if excluded_by_keywords(title, exclude_kw):
                        log.info(f"[InPA-PW/{prefix}] ESCLUSO: {title[:80]}")
                        continue
                    if not is_recent(date_str, title):
                        log.info(f"[InPA-PW/{prefix}] SKIP (troppo vecchio): {title[:80]}")
                        continue

                    slug = re.sub(r'\s+', ' ', title.lower()[:120])
                    identifier = f"{prefix}::{href or slug}"
                    if not is_new(identifier, sent):
                        continue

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

                # Se la pagina non ha risultati rilevanti smetti di paginare
                if not page_has_results and page_num > 1:
                    break

            except PlaywrightTimeoutError:
                log.warning(f"[InPA-PW/{prefix}] Timeout — '{keyword}' pg.{page_num} — salto.")
                break  # timeout — inutile provare pagina successiva
            except Exception as exc:
                log.error(f"[InPA-PW/{prefix}] Errore — '{keyword}' pg.{page_num}: {exc}")
                break

            await asyncio.sleep(1.5)

    return found


def _build_inpa_message(
    item: dict,
    emoji: str,
    header: str,
    geo_label: str,
    hashtags: str,
) -> str:
    """Costruisce il messaggio Telegram per un bando InPA."""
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
        f"{geo_line}"
        f"{ente_line}"
        f"{scadenza_line}\n"
        f"\n🔎 Ricerca: <b>{keyword}</b>\n"
        f"📌 <b>{title}</b>\n"
        f"🔗 <a href='{href}'>{href or _INPA_SEARCH}</a>\n\n"
        f"{hashtags}"
    )


async def check_inpa_locale(page, sent: set) -> None:
    """
    InPA — Provincia di Rimini (con filtro geografico).
    Cerca bandi per istruttori, polizia locale, informatici a livello provinciale.

    Strategia:
      1° API JSON httpx (paginata, fino a 3 pagine)
      2° Fallback Playwright se API non disponibile
    """
    target = "InPA-Locale"
    log.info(f"[{target}] === Avvio scansione provincia Rimini ===")

    all_found: list[dict] = []

    # --- 1° tentativo: API JSON (più veloce) ---
    try:
        api_results = await _inpa_api_search(
            keywords=KEYWORDS_INPA_LOCALE_INCLUDE,
            include_kw=KEYWORDS_INPA_LOCALE_INCLUDE,
            exclude_kw=KEYWORDS_INPA_EXCLUDE,
            prefix="inpa-locale",
            label="Provincia di Rimini",
            sent=sent,
            provincia="Rimini",
            max_pages=3,
        )
        if api_results:
            log.info(f"[{target}] API JSON: {len(api_results)} bandi nuovi trovati.")
            all_found = api_results
        else:
            log.info(f"[{target}] API JSON: nessun risultato — passo a Playwright.")
    except Exception as exc:
        log.warning(f"[{target}] API JSON errore ({exc}) — passo a Playwright.")

    # --- 2° tentativo: Playwright (fallback) ---
    if not all_found:
        pw_results = await _inpa_playwright_search(
            page=page,
            keywords=KEYWORDS_INPA_LOCALE_INCLUDE,
            include_kw=KEYWORDS_INPA_LOCALE_INCLUDE,
            exclude_kw=KEYWORDS_INPA_EXCLUDE,
            prefix="inpa-locale",
            label="Provincia di Rimini",
            sent=sent,
            provincia="Rimini",
            max_pages=2,
        )
        all_found = pw_results
        log.info(f"[{target}] Playwright: {len(pw_results)} bandi nuovi trovati.")

        # Ricerca aggiuntiva per comuni specifici via Playwright
        for comune in INPA_COMUNI:
            pw_comune = await _inpa_playwright_search(
                page=page,
                keywords=KEYWORDS_INPA_LOCALE_INCLUDE,
                include_kw=KEYWORDS_INPA_LOCALE_INCLUDE,
                exclude_kw=KEYWORDS_INPA_EXCLUDE,
                prefix="inpa-locale",
                label=f"Comune di {comune}",
                sent=sent,
                comune=comune,
                max_pages=1,
            )
            all_found.extend(pw_comune)

    # --- Notifica Telegram per ogni bando nuovo ---
    for item in all_found:
        msg = _build_inpa_message(
            item=item,
            emoji="🏛️",
            header="InPA — Nuovo Concorso (Provincia di Rimini)",
            geo_label=item.get("label", "Provincia di Rimini"),
            hashtags="#bandi #inpa #istruttore #concorsi #rimini",
        )
        await send_telegram_message(msg)
        mark_sent(item["identifier"], sent)
        log.info(f"[{target}] ✅ Notificato: {item['title'][:80]}")

    log.info(f"[{target}] === Fine — {len(all_found)} notifiche inviate ===")


async def check_inpa_polizia(page, sent: set) -> None:
    """
    InPA — Polizia di Stato / Polizia Locale (senza filtro geografico).
    I concorsi PS sono nazionali: cerca su tutto il territorio.

    Strategia:
      1° API JSON httpx (paginata, fino a 3 pagine)
      2° Fallback Playwright se API non disponibile
    """
    target = "InPA-Polizia"
    log.info(f"[{target}] === Avvio scansione nazionale Polizia ===")

    all_found: list[dict] = []

    # --- 1° tentativo: API JSON ---
    try:
        api_results = await _inpa_api_search(
            keywords=KEYWORDS_INPA_POLIZIA_INCLUDE,
            include_kw=KEYWORDS_INPA_POLIZIA_INCLUDE,
            exclude_kw=KEYWORDS_INPA_EXCLUDE,
            prefix="inpa-polizia",
            label="",
            sent=sent,
            max_pages=3,
        )
        if api_results:
            log.info(f"[{target}] API JSON: {len(api_results)} bandi nuovi trovati.")
            all_found = api_results
        else:
            log.info(f"[{target}] API JSON: nessun risultato — passo a Playwright.")
    except Exception as exc:
        log.warning(f"[{target}] API JSON errore ({exc}) — passo a Playwright.")

    # --- 2° tentativo: Playwright (fallback) ---
    if not all_found:
        pw_results = await _inpa_playwright_search(
            page=page,
            keywords=KEYWORDS_INPA_POLIZIA_INCLUDE,
            include_kw=KEYWORDS_INPA_POLIZIA_INCLUDE,
            exclude_kw=KEYWORDS_INPA_EXCLUDE,
            prefix="inpa-polizia",
            label="",
            sent=sent,
            max_pages=2,
        )
        all_found = pw_results
        log.info(f"[{target}] Playwright: {len(pw_results)} bandi nuovi trovati.")

    # --- Notifica Telegram per ogni bando nuovo ---
    for item in all_found:
        msg = _build_inpa_message(
            item=item,
            emoji="👮",
            header="InPA — Concorso Polizia / Sicurezza (Nazionale)",
            geo_label="",
            hashtags="#bandi #inpa #polizia #concorsi #PS",
        )
        await send_telegram_message(msg)
        mark_sent(item["identifier"], sent)
        log.info(f"[{target}] ✅ Notificato: {item['title'][:80]}")

    log.info(f"[{target}] === Fine — {len(all_found)} notifiche inviate ===")


# ---------------------------------------------------------------------------
# TARGET 3 — Siti Comunali
# ---------------------------------------------------------------------------

COMUNI_CONFIG: list[dict] = [
    {
        "name":  "Comune di San Clemente",
        "emoji": "\U0001f3d8\ufe0f",
        # NOTA: www.comune.sanclemente.rn.it dà ERR_CERT_COMMON_NAME_INVALID
        # L'URL corretto è senza www (verificato 200 OK)
        "urls": [
            "https://comune.sanclemente.rn.it/albo-pretorio",
            "https://comune.sanclemente.rn.it/amministrazione-trasparente/bandi-di-concorso",
            "https://comune.sanclemente.rn.it/it-it/amministrazione-trasparente",
            "https://comune.sanclemente.rn.it/tipi_notizia/avvisi",
            "https://comune.sanclemente.rn.it/",
        ],
    },
    {
        "name":  "Comune di Morciano di Romagna",
        "emoji": "\U0001f3d9\ufe0f",
        # URL corretto confermato dall'utente: comune.morcianodiromagna.rn.it
        # (senza www, senza trattini)
        # NOTA: /albo-pretorio da 404 — solo homepage disponibile al momento
        "urls": [
            "https://comune.morcianodiromagna.rn.it/",
            "https://comune.morcianodiromagna.rn.it/albo-pretorio",
            "https://comune.morcianodiromagna.rn.it/amministrazione-trasparente",
        ],
    },
    {
        "name":  "Comune di Misano Adriatico",
        "emoji": "\U0001f3d6\ufe0f",
        # NOTA: URL corretto è www.comune.misano-adriatico.rn.it (CON trattino)
        # www.comune.misanoadriatico.rn.it (senza trattino) dà ERR_NAME_NOT_RESOLVED
        "urls": [
            # Sezione bandi di concorso (link diretto dalla homepage verificato)
            "https://www.comune.misano-adriatico.rn.it/it-it/amministrazione/bandi-di-concorso",
            "https://www.comune.misano-adriatico.rn.it/albo-pretorio",
            "https://www.comune.misano-adriatico.rn.it/it-it/novita/avvisi",
            "https://www.comune.misano-adriatico.rn.it/it-it/home",
        ],
    },
]

# Link che portano a sezioni interne rilevanti (usati per crawl di 1° livello)
_RELEVANT_SECTIONS = ["albo", "bandi", "concorsi", "trasparente", "avvisi", "notizie"]

_JS_COLLECT_INTERNAL = """
() => {
    const relevant = ['albo', 'bandi', 'concorsi', 'trasparente', 'avvisi', 'notizie'];
    const results = [];
    const seen = new Set();
    document.querySelectorAll('a').forEach(a => {
        const text = (a.innerText || a.textContent || '').trim().toLowerCase();
        const href = a.href || '';
        if (!seen.has(href) && relevant.some(kw => text.includes(kw) || href.toLowerCase().includes(kw))) {
            seen.add(href);
            results.push({ text: a.innerText.trim(), href });
        }
    });
    return results;
}
"""


async def _scan_page_for_bandi(page, name: str, emoji: str, source_url: str, sent: set) -> None:
    """Raccoglie i link di una pagina già caricata e notifica i match."""
    items = await page.evaluate(_JS_COLLECT_LINKS)
    for item in items:
        title    = item.get("text", "").strip()
        href     = item.get("href", "").strip()
        date_str = item.get("dateStr", "").strip()

        if not matches_keywords(title, KEYWORDS_COMUNI):
            continue

        if not is_recent(date_str, title):
            log.info(f"[{name}] SKIP (troppo vecchio): {title[:80]}")
            continue

        slug = re.sub(r'\s+', ' ', title.lower()[:120])
        identifier = f"comune::{name}::{href or slug}"
        if not is_new(identifier, sent):
            continue

        msg = (
            f"{emoji} <b>{name} — Nuovo Bando/Avviso</b>\n\n"
            f"📌 <b>{title}</b>\n"
            f"🔗 <a href='{href}'>{href}</a>\n\n"
            f"#bandi #comune #concorsi"
        )
        await send_telegram_message(msg)
        mark_sent(identifier, sent)


async def check_comune(page, cfg: dict, sent: set) -> None:
    """
    Scansiona un comune: prova le URL in ordine, naviga la prima che risponde
    poi esplora fino a 4 sotto-sezioni interne rilevanti.
    """
    name  = cfg["name"]
    emoji = cfg["emoji"]

    for url in cfg["urls"]:
        try:
            log.info(f"[{name}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            # Scansiona la pagina di atterraggio
            await _scan_page_for_bandi(page, name, emoji, url, sent)

            # Individua link interni a sezioni rilevanti
            internal = await page.evaluate(_JS_COLLECT_INTERNAL)

            for link in internal[:4]:   # max 4 sotto-pagine per evitare loop
                inner_url = link.get("href", "").strip()
                if not inner_url or inner_url == url:
                    continue
                try:
                    log.info(f"[{name}] Sotto-sezione → {inner_url}")
                    await page.goto(inner_url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
                    await page.wait_for_timeout(1500)
                    await _scan_page_for_bandi(page, name, emoji, inner_url, sent)
                except PlaywrightTimeoutError:
                    log.warning(f"[{name}] Timeout sotto-sezione {inner_url} — salto.")
                except Exception as exc:
                    log.error(f"[{name}] Errore sotto-sezione {inner_url}: {exc}")

            # Prima URL valida trovata: usciamo dal loop delle URL alternative
            break

        except PlaywrightTimeoutError:
            log.warning(f"[{name}] Timeout su {url} — provo URL alternativo.")
        except Exception as exc:
            log.error(f"[{name}] Errore su {url}: {exc}")


async def check_all_comuni(page, sent: set) -> None:
    """Esegue il controllo per tutti i comuni configurati."""
    for cfg in COMUNI_CONFIG:
        await check_comune(page, cfg, sent)
        await asyncio.sleep(2)


# ---------------------------------------------------------------------------
# TARGET 4 — Istituti Comprensivi locali (elementari + medie)
# ---------------------------------------------------------------------------


async def check_ic(page, cfg: dict, sent: set) -> None:
    """
    Scansiona il sito di un Istituto Comprensivo locale cercando:
    - Interpelli B-16 (Assistente Tecnico area informatica)
    - Avvisi ATA per profilo AT
    """
    name  = cfg["name"]
    emoji = cfg["emoji"]

    for url in cfg["urls"]:
        try:
            log.info(f"[{name}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(2000)

            items = await page.evaluate(_JS_COLLECT_LINKS)

            for item in items:
                title    = item.get("text", "").strip()
                href     = item.get("href", "").strip()
                date_str = item.get("dateStr", "").strip()

                if not matches_keywords(title, KEYWORDS_IC):
                    continue

                # Esclusioni: se 'AT' è l'unica keyword che matcha, verifica
                # che non sia un contesto non pertinente (altre categorie)
                if excluded_by_keywords(title, KEYWORDS_IC_EXCLUDE):
                    log.info(f"[{name}] ESCLUSO: {title[:80]}")
                    continue

                if not is_recent(date_str, title):
                    log.info(f"[{name}] SKIP (troppo vecchio): {title[:80]}")
                    continue

                slug = re.sub(r'\s+', ' ', title.lower()[:120])
                identifier = f"ic::{name}::{href or slug}"
                if not is_new(identifier, sent):
                    continue

                msg = (
                    f"{emoji} <b>{name} — Nuovo Avviso/Interpello ATA</b>\n\n"
                    f"📌 <b>{title}</b>\n"
                    f"🔗 <a href='{href}'>{href}</a>\n\n"
                    f"#bandi #scuola #AT #B16 #interpello"
                )
                await send_telegram_message(msg)
                mark_sent(identifier, sent)

            # Prima URL valida → esci dal loop
            break

        except PlaywrightTimeoutError:
            log.warning(f"[{name}] Timeout su {url} — provo URL alternativo.")
        except Exception as exc:
            log.error(f"[{name}] Errore su {url}: {exc}")


async def check_all_ic(page, sent: set) -> None:
    """Esegue il controllo per tutti gli IC configurati."""
    for cfg in IC_CONFIG:
        await check_ic(page, cfg, sent)
        await asyncio.sleep(2)


# ---------------------------------------------------------------------------
# TARGET 5 — Polizia di Stato (concorsips.interno.gov.it)
# ---------------------------------------------------------------------------


async def check_polizia_di_stato(page, sent: set) -> None:
    """
    Scansiona il portale concorsi della Polizia di Stato.

    URL primario : https://concorsips.interno.gov.it/
    URL fallback : sezione concorsi pubblici su poliziadistato.it

    Keywords: Tecnico, Ispettore Tecnico, Agente, Telematica, Informatica.

    In caso di timeout o errore il ciclo continua sull'URL successivo;
    lo script non crasha mai — l'errore viene registrato nel log.
    """
    target = "Polizia di Stato"

    for url in POLIZIA_URLS:
        try:
            log.info(f"[{target}] → {url}")
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)

            # Attendi eventuali caricamenti dinamici (SPA)
            try:
                await page.wait_for_selector(
                    "article, .concorso, .bando, [class*='card'], "
                    "[class*='result'], [class*='item'], li, h2, h3",
                    timeout=ELEMENT_TIMEOUT,
                )
            except PlaywrightTimeoutError:
                log.warning(f"[{target}] Nessun elemento dinamico su {url} — provo comunque.")

            # Raccoglie sia link <a> che card/articoli
            links_data = await page.evaluate(_JS_COLLECT_LINKS)
            cards_data = await page.evaluate(_JS_COLLECT_CARDS)

            # Unisci eliminando duplicati per href
            seen_hrefs: set[str] = set()
            all_items: list[dict] = []
            for item in links_data + cards_data:
                h = item.get("href", "")
                if h and h in seen_hrefs:
                    continue
                seen_hrefs.add(h)
                all_items.append(item)

            found_any = False
            for item in all_items:
                title    = item.get("text", "").strip()
                href     = item.get("href", "").strip()
                date_str = item.get("dateStr", "").strip()

                if not title:
                    continue

                if not matches_keywords(title, KEYWORDS_POLIZIA):
                    continue

                # Filtra le notizie di cronaca (falsi positivi dal sito PS)
                if excluded_by_keywords(title, KEYWORDS_POLIZIA_EXCLUDE):
                    log.info(f"[{target}] ESCLUSO (notizia/non-bando): {title[:80]}")
                    continue

                if not is_recent(date_str, title):
                    log.info(f"[{target}] SKIP (troppo vecchio): {title[:80]}")
                    continue

                slug = re.sub(r'\s+', ' ', title.lower()[:120])
                identifier = f"polizia::{href or slug}"
                if not is_new(identifier, sent):
                    continue

                found_any = True
                display_url = href if href else url
                msg = (
                    f"👮‍♂️ <b>Polizia di Stato — Nuovo Concorso/Bando</b>\n\n"
                    f"📌 <b>{title}</b>\n"
                    f"🔗 <a href='{display_url}'>{display_url}</a>\n\n"
                    f"#bandi #poliziadistato #concorsi #PS"
                )
                await send_telegram_message(msg)
                mark_sent(identifier, sent)
                log.info(f"[{target}] ✅ Notificato: {title[:80]}")

            if not found_any:
                log.info(f"[{target}] Nessun bando rilevante su {url}.")

        except PlaywrightTimeoutError:
            # Timeout: logga e vai avanti — NO crash
            log.warning(f"[{target}] ⏱ Timeout su {url} — continuo con URL successivo.")
        except Exception as exc:
            # Qualsiasi altro errore: logga e vai avanti — NO crash
            log.error(f"[{target}] ❌ Errore su {url}: {exc} — continuo.")

        await asyncio.sleep(2)


# ---------------------------------------------------------------------------
# Ciclo principale
# ---------------------------------------------------------------------------


async def run_check_cycle() -> None:
    """Esegue un ciclo completo di monitoraggio su tutti i target."""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log.info("=" * 65)
    log.info(f"AVVIO CICLO — {ts}")
    log.info("=" * 65)

    sent = load_sent_alerts()

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36"
            ),
            locale="it-IT",
            viewport={"width": 1280, "height": 800},
            # Necessario per i siti comunali con certificati SSL non aggiornati
            ignore_https_errors=True,
        )
        page = await context.new_page()
        page.set_default_timeout(PAGE_TIMEOUT)

        try:
            log.info(">>> TARGET 0: USP Rimini")
            await check_usp_rimini(page, sent)

            log.info(">>> TARGET 1: ISISS Gobetti De Gasperi")
            await check_gobetti(page, sent)

            log.info(">>> TARGET 2a: Portale InPA — Valconca / Provincia di Rimini")
            await check_inpa_locale(page, sent)

            log.info(">>> TARGET 2b: Portale InPA — Polizia di Stato / Locale (nazionale)")
            await check_inpa_polizia(page, sent)

            log.info(">>> TARGET 3: Siti Comunali (Albo Pretorio)")
            await check_all_comuni(page, sent)

            log.info(">>> TARGET 4: Istituti Comprensivi locali (IC Valle del Conca + IC Misano)")
            await check_all_ic(page, sent)

            log.info(">>> TARGET 5: Polizia di Stato — concorsips.interno.gov.it")
            await check_polizia_di_stato(page, sent)

        except Exception as exc:
            log.error(f"Errore inatteso nel ciclo: {exc}", exc_info=True)
        finally:
            await context.close()
            await browser.close()

    log.info(f"CICLO COMPLETATO — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    log.info(f"Totale identificatori in archivio: {len(sent)}")


# ---------------------------------------------------------------------------
# Entry point — loop h24
# ---------------------------------------------------------------------------


async def main() -> None:
    """Loop infinito: esegue il ciclo di monitoraggio ogni 12 ore."""
    log.info("🚀 Bandi Monitor v3.0 avviato.")
    await send_telegram_message(
        "🚀 <b>Bandi Monitor v3.0 avviato!</b>\n"
        "Cicli ogni 12 ore — Target attivi:\n"
        "• USP Rimini (interpelli B-16 / AT)\n"
        "• ISISS Gobetti De Gasperi (superiori)\n"
        "• InPA Locale (Area Istruttori — Rimini/Valconca)\n"
        "• InPA Polizia (nazionale — Polizia di Stato/Locale)\n"
        "• Comuni: San Clemente, Morciano, Misano\n"
        "• IC Valle del Conca (el.+medie Morciano/S.Clemente)\n"
        "• IC Misano Adriatico (el.+medie)\n"
        "• 🆕 Polizia di Stato — concorsips.interno.gov.it\n\n"
        "#bandi #monitor #avvio"
    )

    while True:
        try:
            await run_check_cycle()
        except Exception as exc:
            log.error(f"Errore critico nel ciclo principale: {exc}", exc_info=True)
            await send_telegram_message(
                f"⚠️ <b>Errore critico nel ciclo di monitoraggio</b>\n\n"
                f"<code>{str(exc)[:300]}</code>\n\n"
                f"Prossimo ciclo tra 12 ore."
            )

        log.info(f"⏳ Prossimo ciclo tra {CHECK_INTERVAL_SECONDS // 3600} ore.")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)


if __name__ == "__main__":
    asyncio.run(main())
