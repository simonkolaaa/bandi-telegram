import asyncio
import logging
import socket
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from playwright.async_api import async_playwright

from core.config import CHECK_INTERVAL_SECONDS, PAGE_TIMEOUT, SEND_CYCLE_REPORT
from core.db import get_last_cycle_ts, set_last_cycle_ts
from core.notifier import send_telegram_message

from scrapers.usp import check_usp_rimini
from scrapers.schools import check_gobetti, check_all_ic
from scrapers.municipalities import check_all_comuni
from scrapers.polizia import check_polizia_di_stato
from scrapers.inpa import check_inpa_locale, check_inpa_polizia

BASE_DIR = Path(__file__).parent
LOG_FILE = BASE_DIR / "monitor.log"
LOCK_PORT = 47829
TARGET_TIMEOUT_SECONDS = 240   # Max 4 minuti per singolo target
CYCLE_TIMEOUT_SECONDS  = 900   # Max 15 minuti per intero ciclo

_log_handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
if sys.stdout is not None:
    _log_handlers.append(logging.StreamHandler(sys.stdout))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=_log_handlers,
)
log = logging.getLogger("bandi-monitor")

_instance_socket: socket.socket | None = None


def acquire_single_instance_lock() -> bool:
    """Garantisce che una sola istanza di main.py giri in background contemporaneamente."""
    global _instance_socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", LOCK_PORT))
        sock.listen(1)
        _instance_socket = sock
        return True
    except OSError:
        sock.close()
        return False


async def _run_target_safe(label: str, coro) -> int:
    """Esegue un singolo target con timeout di sicurezza per evitare blocchi infiniti."""
    try:
        res = await asyncio.wait_for(coro, timeout=TARGET_TIMEOUT_SECONDS)
        return res or 0
    except asyncio.TimeoutError:
        log.warning(f"⏱ Timeout di sicurezza ({TARGET_TIMEOUT_SECONDS}s) raggiunto per '{label}' — passo oltre.")
        return 0
    except Exception as exc:
        log.error(f"❌ Errore nel target '{label}': {exc}", exc_info=True)
        return 0


async def run_check_cycle() -> dict[str, int]:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log.info("=" * 65)
    log.info(f"AVVIO CICLO — {ts}")
    log.info("=" * 65)

    stats: dict[str, int] = {
        "USP Rimini": 0,
        "ISISS Gobetti": 0,
        "InPA (Rimini/Valconca)": 0,
        "InPA (Polizia Rimini)": 0,
        "Comuni (Albo/Bandi)": 0,
        "Istituti Comprensivi": 0,
        "Polizia di Stato (RN)": 0,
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
            stats["USP Rimini"] = await _run_target_safe("USP Rimini", check_usp_rimini(page))

            log.info(">>> TARGET 1: ISISS Gobetti De Gasperi")
            stats["ISISS Gobetti"] = await _run_target_safe("ISISS Gobetti", check_gobetti(page))

            log.info(">>> TARGET 2a: Portale InPA — Valconca / Provincia di Rimini")
            stats["InPA (Rimini/Valconca)"] = await _run_target_safe("InPA Locale", check_inpa_locale(page))

            log.info(">>> TARGET 2b: Portale InPA — Polizia (Provincia di Rimini)")
            stats["InPA (Polizia Rimini)"] = await _run_target_safe("InPA Polizia", check_inpa_polizia(page))

            log.info(">>> TARGET 3: Siti Comunali (Albo Pretorio)")
            stats["Comuni (Albo/Bandi)"] = await _run_target_safe("Comuni", check_all_comuni(page))

            log.info(">>> TARGET 4: Istituti Comprensivi locali")
            stats["Istituti Comprensivi"] = await _run_target_safe("Istituti Comprensivi", check_all_ic(page))

            log.info(">>> TARGET 5: Polizia di Stato (Provincia di Rimini)")
            stats["Polizia di Stato (RN)"] = await _run_target_safe("Polizia di Stato", check_polizia_di_stato(page))

        except Exception as exc:
            log.error(f"Errore inatteso nel ciclo: {exc}", exc_info=True)
        finally:
            try:
                await context.close()
            except Exception:
                pass
            try:
                await browser.close()
            except Exception:
                pass

    now_ts = time.time()
    set_last_cycle_ts(now_ts)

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
    controllando l'ora reale ogni 30 secondi, appena il PC si risveglia e sono
    passate 12 ore, il ciclo parte subito senza restare bloccato.
    """
    target_ts = time.time() + seconds
    while True:
        remaining = target_ts - time.time()
        if remaining <= 0:
            break
        await asyncio.sleep(min(30.0, remaining))


async def main() -> None:
    if not acquire_single_instance_lock():
        log.info("Un'altra istanza di Bandi Monitor è già attiva in background. Uscita.")
        return

    log.info("🚀 Bandi Monitor Modulare avviato.")

    last_ts = get_last_cycle_ts()
    elapsed = time.time() - last_ts if last_ts > 0 else CHECK_INTERVAL_SECONDS + 1

    # Se il processo viene riavviato dal watchdog ma l'ultimo ciclo è stato eseguito meno di 12h fa,
    # rispetta la scadenza reale delle 12 ore senza inviare messaggi di avvio duplicati
    if last_ts > 0 and 0 <= elapsed < CHECK_INTERVAL_SECONDS:
        remaining = int(CHECK_INTERVAL_SECONDS - elapsed)
        next_dt = datetime.fromtimestamp(last_ts + CHECK_INTERVAL_SECONDS)
        log.info(
            f"Ripresa pianificazione: ultimo ciclo {int(elapsed // 60)} min fa. "
            f"Prossimo ciclo alle {next_dt.strftime('%d/%m/%Y %H:%M')} (tra {remaining // 60} min)."
        )
        await sleep_wall_clock(remaining)
    else:
        await send_telegram_message(
            "🚀 <b>Bandi Monitor Modulare attivo!</b>\n"
            "⏱️ Controllo automatico ogni <b>12 ore</b> con riepilogo di stato."
        )

    while True:
        try:
            await asyncio.wait_for(run_check_cycle(), timeout=CYCLE_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            log.error(f"⏱ Ciclo interrotto per superamento tempo massimo ({CYCLE_TIMEOUT_SECONDS}s).")
        except Exception as exc:
            log.error(f"Errore critico nel ciclo: {exc}", exc_info=True)
            await send_telegram_message(f"⚠️ <b>Errore critico</b>\n\n<code>{str(exc)[:300]}</code>")
            await asyncio.sleep(120)
            continue

        log.info(f"⏳ Prossimo ciclo tra {CHECK_INTERVAL_SECONDS // 3600} ore.")
        await sleep_wall_clock(CHECK_INTERVAL_SECONDS)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--once":
        asyncio.run(run_check_cycle())
    else:
        while True:
            try:
                asyncio.run(main())
                break
            except KeyboardInterrupt:
                break
            except BaseException as fatal_exc:
                log.error(f"Crash imprevisto del loop principale ({fatal_exc}), riavvio tra 60s...", exc_info=True)
                time.sleep(60)
