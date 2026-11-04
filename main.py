import asyncio
import logging
import sys
import time
from datetime import datetime, timedelta
from playwright.async_api import async_playwright

from core.config import CHECK_INTERVAL_SECONDS, PAGE_TIMEOUT, SEND_CYCLE_REPORT
from core.notifier import send_telegram_message

from scrapers.usp import check_usp_rimini
from scrapers.schools import check_gobetti, check_all_ic
from scrapers.municipalities import check_all_comuni
from scrapers.polizia import check_polizia_di_stato
from scrapers.inpa import check_inpa_locale, check_inpa_polizia

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("monitor.log", encoding="utf-8"),
    ],
)
log = logging.getLogger("bandi-monitor")


async def run_check_cycle() -> dict[str, int]:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log.info("=" * 65)
    log.info(f"AVVIO CICLO — {ts}")
    log.info("=" * 65)

    stats: dict[str, int] = {
        "USP Rimini": 0,
        "ISISS Gobetti": 0,
        "InPA (Rimini/Valconca)": 0,
        "InPA (Polizia Naz.)": 0,
        "Comuni (Albo/Bandi)": 0,
        "Istituti Comprensivi": 0,
        "Polizia di Stato": 0,
    }

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox", "--disable-setuid-sandbox",
                "--disable-dev-shm-usage", "--disable-gpu",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            locale="it-IT", viewport={"width": 1280, "height": 800},
            ignore_https_errors=True,
        )
        page = await context.new_page()
        page.set_default_timeout(PAGE_TIMEOUT)

        try:
            log.info(">>> TARGET 0: USP Rimini")
            stats["USP Rimini"] = await check_usp_rimini(page) or 0

            log.info(">>> TARGET 1: ISISS Gobetti De Gasperi")
            stats["ISISS Gobetti"] = await check_gobetti(page) or 0

            log.info(">>> TARGET 2a: Portale InPA — Valconca / Provincia di Rimini")
            stats["InPA (Rimini/Valconca)"] = await check_inpa_locale(page) or 0

            log.info(">>> TARGET 2b: Portale InPA — Polizia (nazionale)")
            stats["InPA (Polizia Naz.)"] = await check_inpa_polizia(page) or 0

            log.info(">>> TARGET 3: Siti Comunali (Albo Pretorio)")
            stats["Comuni (Albo/Bandi)"] = await check_all_comuni(page) or 0

            log.info(">>> TARGET 4: Istituti Comprensivi locali")
            stats["Istituti Comprensivi"] = await check_all_ic(page) or 0

            log.info(">>> TARGET 5: Polizia di Stato")
            stats["Polizia di Stato"] = await check_polizia_di_stato(page) or 0

        except Exception as exc:
            log.error(f"Errore inatteso nel ciclo: {exc}", exc_info=True)
        finally:
            await context.close()
            await browser.close()

    total_new = sum(stats.values())
    now_dt = datetime.now()
    next_dt = now_dt + timedelta(seconds=CHECK_INTERVAL_SECONDS)
    log.info(f"CICLO COMPLETATO — {now_dt.strftime('%Y-%m-%d %H:%M:%S')} (Nuovi avvisi: {total_new})")

    if SEND_CYCLE_REPORT:
        lines = [
            f"📊 <b>Riepilogo Feed 12h — {now_dt.strftime('%d/%m/%Y %H:%M')}</b>",
            "",
        ]
        for label, count in stats.items():
            icon = "🟢" if count > 0 else "⚪"
            lines.append(f"{icon} {label}: <b>{count}</b> nuovi")

        lines.append("")
        if total_new == 0:
            lines.append("<i>Nessun nuovo bando pubblicato nelle ultime 12 ore.</i>")
        else:
            lines.append(f"✅ <b>Totale notificati nel ciclo: {total_new}</b>")
        lines.append(f"⏳ Prossimo controllo: <code>{next_dt.strftime('%d/%m/%Y %H:%M')}</code>")
        await send_telegram_message("\n".join(lines))

    return stats


async def sleep_wall_clock(seconds: int) -> None:
    """
    Attende `seconds` secondi usando l'orologio reale (wall-clock).
    Su Windows asyncio.sleep() si congela durante la Sospensione/Standby del PC:
    controllando l'ora reale ogni 60 secondi, appena il PC si risveglia e sono
    passate 12 ore, il ciclo parte subito senza restare bloccato.
    """
    target_ts = time.time() + seconds
    while True:
        remaining = target_ts - time.time()
        if remaining <= 0:
            break
        await asyncio.sleep(min(60.0, remaining))


async def main() -> None:
    log.info("🚀 Bandi Monitor Modulare avviato.")
    await send_telegram_message(
        "🚀 <b>Bandi Monitor Modulare attivo!</b>\n"
        "⏱️ Controllo automatico ogni <b>12 ore</b> con riepilogo di stato."
    )

    while True:
        try:
            await run_check_cycle()
        except Exception as exc:
            log.error(f"Errore critico: {exc}", exc_info=True)
            await send_telegram_message(f"⚠️ <b>Errore critico</b>\n\n<code>{str(exc)[:300]}</code>")

        log.info(f"⏳ Prossimo ciclo tra {CHECK_INTERVAL_SECONDS // 3600} ore.")
        await sleep_wall_clock(CHECK_INTERVAL_SECONDS)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--once":
        asyncio.run(run_check_cycle())
    else:
        asyncio.run(main())
