"""
Bandi Monitor — Monitoraggio automatico bandi, interpelli e concorsi pubblici.
Anno Scolastico 2026/2027 — Versione 2.0

Gestito da PM2, gira h24 con 2 cicli al giorno (ogni 12 ore).

Target:
  0. USP Rimini — Ufficio Scolastico Provinciale (interpelli/avvisi)
  1. ISISS Gobetti De Gasperi (Morciano) — News / Albo Pretorio
  2. Portale InPA — Provincia di Rimini / Valconca (solo Area Istruttori)
  3. Comuni: San Clemente, Morciano di Romagna, Misano Adriatico
"""

import asyncio
import json
import logging
import os
import re
import sys
from datetime import datetime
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

PAGE_TIMEOUT    = 30_000   # navigazione pagina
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
        "emoji": "🏫",
        "cod":   "RNIC80800C",
        "urls": [
            "https://icvalledelconca.edu.it",
            "https://icvalledelconca.edu.it/avvisi/",
            "https://icvalledelconca.edu.it/circolari/",
            "https://icvalledelconca.edu.it/albo-pretorio/",
            "https://icvalledelconca.edu.it/interpelli/",
            "https://icvalledelconca.edu.it/ata/",
        ],
    },
    {
        "name":  "IC Misano Adriatico",
        "emoji": "🏖️",
        "cod":   "RNIC80700L",
        "urls": [
            "https://www.icmisano.edu.it",
            "https://www.icmisano.edu.it/avvisi/",
            "https://www.icmisano.edu.it/circolari/",
            "https://www.icmisano.edu.it/albo-pretorio/",
            "https://www.icmisano.edu.it/interpelli/",
            "https://www.icmisano.edu.it/ata/",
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

# TARGET 2 — InPA
KEYWORDS_INPA_INCLUDE = [
    "Istruttore Informatico",
    "Istruttore Amministrativo",
    "Polizia Locale",
    "Vigile",
    "Informatico",
]
# Parole che, se presenti nel titolo, escludono il bando (richiesta laurea)
KEYWORDS_INPA_EXCLUDE = [
    "Funzionario",
    "Categoria D",
    "Cat. D",
    "Cat D",
    "Direttore",
    "Dirigente",
]
INPA_COMUNI = ["San Clemente", "Morciano di Romagna", "Misano Adriatico"]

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


# JS snippet riutilizzabile: raccoglie tutti i link <a> visibili di una pagina
_JS_COLLECT_LINKS = """
() => {
    const results = [];
    const seen = new Set();
    document.querySelectorAll('a').forEach(a => {
        const text = (a.innerText || a.textContent || '').trim();
        const href = a.href || '';
        if (text.length > 4 && href && !seen.has(href)) {
            seen.add(href);
            results.push({ text, href });
        }
    });
    return results;
}
"""

# ---------------------------------------------------------------------------
# TARGET 0 — USP Rimini
# ---------------------------------------------------------------------------

USP_URLS = [
    # Pagina principale ambito territoriale Rimini (MIUR / USR Emilia-Romagna)
    "https://istruzioneer.gov.it/at-rimini/",
    "https://istruzioneer.gov.it/at-rimini/interpelli/",
    "https://istruzioneer.gov.it/at-rimini/avvisi/",
    "https://istruzioneer.gov.it/at-rimini/bandi/",
    # Pagina generica interpelli USP Rimini sull'USR regionale
    "https://istruzioneer.gov.it/?s=interpello+rimini",
    "https://istruzioneer.gov.it/?s=B-16+rimini",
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
                title = item.get("text", "").strip()
                href  = item.get("href", "").strip()

                if not matches_keywords(title, KEYWORDS_USP):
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

GOBETTI_URLS = [
    "https://www.isissgobetti.edu.it",
    "https://www.isissgobetti.edu.it/index.php/avvisi",
    "https://www.isissgobetti.edu.it/index.php/circolari",
    "https://www.isissgobetti.edu.it/index.php/albo-pretorio",
    "https://www.isissgobetti.edu.it/it/albo-pretorio",
    "https://www.isissgobetti.edu.it/it/news",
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
                title = item.get("text", "").strip()
                href  = item.get("href", "").strip()

                if not matches_keywords(title, KEYWORDS_GOBETTI):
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


async def check_inpa(page, sent: set) -> None:
    """
    Monitora InPA filtrando per Provincia di Rimini / comuni Valconca.
    Include solo ruoli Area Istruttori (ex Cat. C).
    Esclude tassativamente: Funzionario, Categoria D, Direttore, Dirigente.
    """
    target = "InPA"
    base   = "https://www.inpa.gov.it"

    for comune in INPA_COMUNI:
        # Ricerca testuale sul portale InPA per keyword + comune
        for keyword in KEYWORDS_INPA_INCLUDE:
            search_url = (
                f"{base}/opportunita-di-lavoro/concorsi-pubblici"
                f"?keyword={keyword.replace(' ', '+')}"
                f"&comune={comune.replace(' ', '+')}"
            )

            try:
                log.info(f"[{target}] {comune} / '{keyword}' → {search_url}")
                await page.goto(search_url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
                await page.wait_for_timeout(3500)

                # Attendi caricamento dinamico dei risultati
                try:
                    await page.wait_for_selector(
                        "article, [class*='card'], [class*='result'], h2, h3",
                        timeout=ELEMENT_TIMEOUT,
                    )
                except PlaywrightTimeoutError:
                    log.warning(f"[{target}] Nessun risultato visibile per '{keyword}' / {comune}.")

                items = await page.evaluate(_JS_COLLECT_LINKS)

                for item in items:
                    title = item.get("text", "").strip()
                    href  = item.get("href", "").strip()

                    # Filtro inclusione
                    if not matches_keywords(title, KEYWORDS_INPA_INCLUDE):
                        continue

                    # Filtro esclusione (laurea richiesta)
                    if excluded_by_keywords(title, KEYWORDS_INPA_EXCLUDE):
                        log.info(f"[{target}] ESCLUSO (laurea richiesta): {title[:80]}")
                        continue

                    slug = re.sub(r'\s+', ' ', title.lower()[:120])
                    identifier = f"inpa::{comune}::{href or slug}"
                    if not is_new(identifier, sent):
                        continue

                    msg = (
                        f"🏛️ <b>InPA — Nuovo Concorso (Valconca/Rimini)</b>\n\n"
                        f"📍 Comune: <b>{comune}</b>\n"
                        f"🔎 Profilo cercato: <b>{keyword}</b>\n"
                        f"📌 <b>{title}</b>\n"
                        f"🔗 <a href='{href}'>{href}</a>\n\n"
                        f"#bandi #inpa #istruttore #concorsi"
                    )
                    await send_telegram_message(msg)
                    mark_sent(identifier, sent)

            except PlaywrightTimeoutError:
                log.warning(f"[{target}] Timeout — {comune} / '{keyword}' — salto.")
            except Exception as exc:
                log.error(f"[{target}] Errore — {comune} / '{keyword}': {exc}")

            await asyncio.sleep(1)  # cortesia verso il server


# ---------------------------------------------------------------------------
# TARGET 3 — Siti Comunali
# ---------------------------------------------------------------------------

COMUNI_CONFIG: list[dict] = [
    {
        "name":  "Comune di San Clemente",
        "emoji": "🏘️",
        "urls": [
            "https://www.comune.sanclemente.rn.it/albo-pretorio",
            "https://www.comune.sanclemente.rn.it/bandi-di-concorso",
            "https://www.comune.sanclemente.rn.it/concorsi",
            "https://www.comune.sanclemente.rn.it/amministrazione-trasparente/bandi-di-concorso",
            "https://www.comune.sanclemente.rn.it",
        ],
    },
    {
        "name":  "Comune di Morciano di Romagna",
        "emoji": "🏙️",
        "urls": [
            "https://www.comune.morciano-di-romagna.rn.it/albo-pretorio",
            "https://www.comune.morciano-di-romagna.rn.it/concorsi",
            "https://www.comune.morciano-di-romagna.rn.it/bandi",
            "https://www.comune.morcianidiromagna.rn.it/albo-pretorio",
            "https://www.comune.morcianidiromagna.rn.it",
        ],
    },
    {
        "name":  "Comune di Misano Adriatico",
        "emoji": "🏖️",
        "urls": [
            "https://www.comune.misanoadriatico.rn.it/amministrazione-trasparente/bandi-di-concorso",
            "https://www.comune.misanoadriatico.rn.it/albo-pretorio",
            "https://www.comune.misanoadriatico.rn.it/concorsi",
            "https://www.comune.misanoadriatico.rn.it",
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
        title = item.get("text", "").strip()
        href  = item.get("href", "").strip()

        if not matches_keywords(title, KEYWORDS_COMUNI):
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
                title = item.get("text", "").strip()
                href  = item.get("href", "").strip()

                if not matches_keywords(title, KEYWORDS_IC):
                    continue

                # Esclusioni: se 'AT' è l'unica keyword che matcha, verifica
                # che non sia un contesto non pertinente (altre categorie)
                if excluded_by_keywords(title, KEYWORDS_IC_EXCLUDE):
                    log.info(f"[{name}] ESCLUSO: {title[:80]}")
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
        )
        page = await context.new_page()
        page.set_default_timeout(PAGE_TIMEOUT)

        try:
            log.info(">>> TARGET 0: USP Rimini")
            await check_usp_rimini(page, sent)

            log.info(">>> TARGET 1: ISISS Gobetti De Gasperi")
            await check_gobetti(page, sent)

            log.info(">>> TARGET 2: Portale InPA — Valconca / Provincia di Rimini")
            await check_inpa(page, sent)

            log.info(">>> TARGET 3: Siti Comunali (Albo Pretorio)")
            await check_all_comuni(page, sent)

            log.info(">>> TARGET 4: Istituti Comprensivi locali (IC Valle del Conca + IC Misano)")
            await check_all_ic(page, sent)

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
    log.info("🚀 Bandi Monitor v2.0 avviato.")
    await send_telegram_message(
        "🚀 <b>Bandi Monitor v2.1 avviato!</b>\n"
        "Cicli ogni 12 ore — Target attivi:\n"
        "• USP Rimini (interpelli B-16 / AT)\n"
        "• ISISS Gobetti De Gasperi (superiori)\n"
        "• InPA (solo Area Istruttori)\n"
        "• Comuni: San Clemente, Morciano, Misano\n"
        "• IC Valle del Conca (el.+medie Morciano/S.Clemente)\n"
        "• IC Misano Adriatico (el.+medie)\n\n"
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
