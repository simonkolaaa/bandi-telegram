import argparse
import asyncio
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from core.ai_judge import filter_candidates_with_ai
from core.config import CHECK_INTERVAL_SECONDS
from core.helpers import format_telegram_alert
from core.html_parser import create_http_client
from core.notifier import (
    format_cycle_summary,
    format_failure_alert,
    format_weekly_heartbeat,
    send_telegram_message,
)
from core.state import DEFAULT_DATA_DIR, StateManager

from scrapers.inpa import check_inpa_locale, check_inpa_polizia
from scrapers.municipalities import check_all_comuni
from scrapers.polizia import check_polizia_di_stato
from scrapers.schools import check_all_ic, check_gobetti
from scrapers.usp import check_usp_rimini

BASE_DIR = Path(__file__).parent
LOG_FILE = BASE_DIR / "monitor.log"
TARGET_TIMEOUT_SECONDS = 120

_log_handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
if sys.stdout is not None:
    _log_handlers.append(logging.StreamHandler(sys.stdout))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=_log_handlers,
)
log = logging.getLogger("bandi-monitor")

# Registro ordinato dei 7 target
TARGET_REGISTRY = [
    ("usp",          "USP Rimini",             check_usp_rimini,       {"usp", "usr"}),
    ("gobetti",      "ISISS Gobetti",          check_gobetti,          {"gobetti", "schools", "scuole"}),
    ("inpa-locale",  "InPA (Rimini/Valconca)", check_inpa_locale,      {"inpa", "inpa-locale", "inpa_locale"}),
    ("inpa-polizia", "InPA (Polizia Rimini)",  check_inpa_polizia,     {"inpa", "inpa-polizia", "inpa_polizia"}),
    ("comuni",       "Comuni (Albo/Bandi)",    check_all_comuni,       {"comuni", "municipalities", "albo"}),
    ("ic",           "Istituti Comprensivi",   check_all_ic,           {"ic", "schools", "scuole"}),
    ("polizia",      "Polizia di Stato (RN)",  check_polizia_di_stato, {"polizia", "ps"}),
]


def resolve_targets(target_filter: str | None):
    if not target_filter:
        return TARGET_REGISTRY
    token = target_filter.strip().lower()
    selected = [t for t in TARGET_REGISTRY if token == t[0] or token in t[3]]
    if not selected:
        valid = ", ".join(sorted({t[0] for t in TARGET_REGISTRY} | {"inpa", "schools"}))
        raise ValueError(f"Target sconosciuto '{target_filter}'. Valori validi: {valid}")
    return selected


def _print_summary_table(rows: list[dict], total_elapsed: float, dry_run: bool) -> None:
    mode = "DRY-RUN (sola lettura)" if dry_run else "ESECUZIONE REALE"
    print(f"\n=== RIEPILOGO CICLO — {mode} ===")
    header = f"{'Target':<25} | {'Tempo':>7} | {'Stato':<10} | {'Grezzi':>6} | {'Filtrati':>8} | {'Nuovi':>5}"
    print(header)
    print("-" * len(header))
    for r in rows:
        stato = "OK" if r["ok"] else "ERRORE"
        if r["ok"] and r["errors"]:
            stato = f"WARN({len(r['errors'])})"
        print(
            f"{r['label']:<25} | {r['elapsed']:>6.2f}s | {stato:<10} | "
            f"{r['raw']:>6} | {r['filtered']:>8} | {r['sent']:>5}"
        )
    print("-" * len(header))
    print(
        f"{'TOTALE':<25} | {total_elapsed:>6.2f}s | "
        f"{sum(1 for r in rows if r['ok'])}/{len(rows)} OK   | "
        f"{sum(r['raw'] for r in rows):>6} | {sum(r['filtered'] for r in rows):>8} | "
        f"{sum(r['sent'] for r in rows):>5}"
    )


async def run_check_cycle(
    *,
    dry_run: bool = False,
    send_summary: bool = False,
    target_filter: str | None = None,
    data_dir: Path | str = DEFAULT_DATA_DIR,
) -> list[dict]:
    selected_targets = resolve_targets(target_filter)
    state = StateManager(data_dir=data_dir, read_only=dry_run)

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log.info("=" * 65)
    log.info(f"AVVIO CICLO — {ts} (dry_run={dry_run}, target={target_filter or 'ALL'})")
    log.info("=" * 65)

    rows: list[dict] = []
    total_t0 = time.perf_counter()
    now_utc = datetime.now(timezone.utc)

    async with create_http_client() as client:
        for key, label, fn, _ in selected_targets:
            t0 = time.perf_counter()
            log.info(f">>> TARGET [{key}]: {label}")
            try:
                res = await asyncio.wait_for(fn(client, state), timeout=TARGET_TIMEOUT_SECONDS)
                ok = bool(res.get("ok"))
                raw_cnt = int(res.get("raw", 0))
                flt_cnt = int(res.get("filtered", 0))
                candidates = list(res.get("candidates", []))
                errors = list(res.get("errors", []))
                err_summary = "; ".join(errors[:2]) if not ok else None
            except asyncio.TimeoutError:
                ok, raw_cnt, flt_cnt, candidates = False, 0, 0, []
                err_summary = f"Timeout ({TARGET_TIMEOUT_SECONDS}s)"
                errors = [err_summary]
                log.warning(f"⏱ {label}: {err_summary}")
            except Exception as exc:
                ok, raw_cnt, flt_cnt, candidates = False, 0, 0, []
                err_summary = str(exc)[:250]
                errors = [err_summary]
                log.error(f"❌ Errore nel target '{label}': {exc}", exc_info=True)

            # Giudice AI opzionale (solo sui nuovi candidati, fail-open se senza GEMINI_API_KEY)
            promoted = await filter_candidates_with_ai(candidates, client=client) if candidates else []

            sent_count = 0
            if dry_run:
                sent_count = len(promoted)
                for cand in promoted:
                    badge = f" [{cand['ai_badge']}]" if cand.get("ai_badge") else ""
                    log.info(f"[{label}] (dry-run) NUOVO{badge}: {cand['title'][:90]}")
            else:
                for cand in promoted:
                    msg = format_telegram_alert(
                        header=cand["header"],
                        emoji=cand["emoji"],
                        title=cand["title"],
                        href=cand["href"],
                        matched_kw=cand.get("matched_kw"),
                        date_str=cand.get("dateStr", ""),
                        ente=cand.get("ente", ""),
                        scadenza=cand.get("scadenza", ""),
                        preview=cand.get("preview", ""),
                        hashtags=cand.get("hashtags", ""),
                        ai_badge=cand.get("ai_badge", ""),
                    )
                    delivered = await send_telegram_message(msg, client=client)
                    if delivered:
                        state.mark_alert_sent(cand["identifier"], title=cand["title"])
                        sent_count += 1
                        log.info(f"[{label}] ✅ Notificato: {cand['title'][:80]}")

                health_entry = state.record_target_result(
                    key,
                    ok=ok,
                    raw_count=raw_cnt,
                    new_alerts=sent_count,
                    error=err_summary,
                    now=now_utc,
                )

                # Alert tecnico dopo 3 fallimenti consecutivi (cooldown 24h)
                if not ok and state.should_send_failure_alert(key, threshold=3, cooldown_hours=24, now=now_utc):
                    alert_msg = format_failure_alert(
                        label,
                        health_entry["consecutive_failures"],
                        health_entry.get("last_error") or "",
                    )
                    if await send_telegram_message(alert_msg, client=client):
                        state.mark_failure_alert_sent(key, now=now_utc)

            elapsed = time.perf_counter() - t0
            rows.append({
                "key": key,
                "label": label,
                "elapsed": elapsed,
                "ok": ok,
                "raw": raw_cnt,
                "filtered": flt_cnt,
                "sent": sent_count,
                "errors": errors,
            })

        total_elapsed = time.perf_counter() - total_t0
        total_sent = sum(r["sent"] for r in rows)
        log.info(f"CICLO COMPLETATO in {total_elapsed:.2f}s (Nuovi avvisi: {total_sent})")

        if not dry_run:
            # Riepilogo esplicito SOLO se richiesto con --send-summary (stop spam a 0 nuovi)
            if send_summary:
                await send_telegram_message(format_cycle_summary(rows, total_sent), client=client)
            # Heartbeat settimanale (Lunedì, >= 7 giorni dall'ultimo) sui run completi
            elif target_filter is None and state.should_send_weekly_heartbeat(now=now_utc, min_days=7):
                active_ok = sum(1 for r in rows if r["ok"])
                hb_msg = format_weekly_heartbeat(active_ok, len(rows), state.alert_count)
                if await send_telegram_message(hb_msg, client=client):
                    state.mark_weekly_heartbeat_sent(now=now_utc)

            state.save()

    _print_summary_table(rows, total_elapsed, dry_run=dry_run)
    return rows


async def sleep_wall_clock(seconds: int) -> None:
    target_ts = time.time() + seconds
    while True:
        remaining = target_ts - time.time()
        if remaining <= 0:
            break
        await asyncio.sleep(min(30.0, remaining))


async def run_daemon() -> None:
    log.info("🚀 Bandi Monitor avviato in modalità daemon locale.")
    while True:
        try:
            await run_check_cycle(dry_run=False, send_summary=False)
        except Exception as exc:
            log.error(f"Errore critico nel ciclo daemon: {exc}", exc_info=True)
            await asyncio.sleep(120)
            continue
        log.info(f"⏳ Prossimo ciclo tra {CHECK_INTERVAL_SECONDS // 3600} ore.")
        await sleep_wall_clock(CHECK_INTERVAL_SECONDS)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bandi Monitor — Monitoraggio concorsi/interpelli (httpx + BeautifulSoup)"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Esegue un singolo ciclo completo ed esce con codice 0 (modalità GitHub Actions).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Sola lettura: nessun invio Telegram e nessuna scrittura su data/.",
    )
    parser.add_argument(
        "--send-summary",
        action="store_true",
        help="Forza l'invio del riepilogo su Telegram anche con 0 nuovi bandi.",
    )
    parser.add_argument(
        "--target",
        type=str,
        default=None,
        help="Esegue solo un target specifico (es. usp, gobetti, inpa, inpa-locale, inpa-polizia, comuni, ic, polizia).",
    )
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Modalità ciclo continuo locale ogni 12 ore.",
    )
    return parser


def main_cli(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.daemon and not args.once and not args.dry_run:
        asyncio.run(run_daemon())
        return 0

    asyncio.run(
        run_check_cycle(
            dry_run=args.dry_run,
            send_summary=args.send_summary,
            target_filter=args.target,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
