import asyncio
import logging
import sys
from datetime import datetime
from playwright.async_api import async_playwright

from core.config import CHECK_INTERVAL_SECONDS, PAGE_TIMEOUT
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

async def run_check_cycle() -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log.info("=" * 65)
    log.info(f"AVVIO CICLO — {ts}")
    log.info("=" * 65)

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
            await check_usp_rimini(page)

            log.info(">>> TARGET 1: ISISS Gobetti De Gasperi")
            await check_gobetti(page)

            log.info(">>> TARGET 2a: Portale InPA — Valconca / Provincia di Rimini")
            await check_inpa_locale(page)

            log.info(">>> TARGET 2b: Portale InPA — Polizia (nazionale)")
            await check_inpa_polizia(page)

            log.info(">>> TARGET 3: Siti Comunali (Albo Pretorio)")
            await check_all_comuni(page)

            log.info(">>> TARGET 4: Istituti Comprensivi locali")
            await check_all_ic(page)

            log.info(">>> TARGET 5: Polizia di Stato")
            await check_polizia_di_stato(page)

        except Exception as exc:
            log.error(f"Errore inatteso nel ciclo: {exc}", exc_info=True)
        finally:
            await context.close()
            await browser.close()

    log.info(f"CICLO COMPLETATO — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

async def main() -> None:
    log.info("🚀 Bandi Monitor Modulare avviato.")
    await send_telegram_message(
        "🚀 <b>Bandi Monitor Modulare avviato!</b>\n"
        "Cicli ogni 12 ore."
    )

    while True:
        try:
            await run_check_cycle()
        except Exception as exc:
            log.error(f"Errore critico: {exc}", exc_info=True)
            await send_telegram_message(f"⚠️ <b>Errore critico</b>\n\n<code>{str(exc)[:300]}</code>")

        log.info(f"⏳ Prossimo ciclo tra {CHECK_INTERVAL_SECONDS // 3600} ore.")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)

if __name__ == "__main__":
    asyncio.run(main())
