import asyncio
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from core.ai_judge import filter_candidates_with_ai
from core.config import (
    GEO_RIMINI_TERMS,
    KEYWORDS_COMUNI,
    KEYWORDS_COMUNI_EXCLUDE,
    KEYWORDS_GOBETTI,
    KEYWORDS_INPA_EXCLUDE,
    KEYWORDS_INPA_LOCALE_INCLUDE,
    KEYWORDS_POLIZIA,
    KEYWORDS_POLIZIA_EXCLUDE,
)
from core.helpers import (
    excluded_by_keywords,
    find_matching_keywords,
    format_telegram_alert,
    is_recent,
    passes_recruitment_gates,
)
from core.html_parser import parse_html_links
from core.state import StateManager, migrate_sqlite_to_json
from scrapers.inpa import _is_in_provincia_rimini, _parse_api_bando


class TestHtmlParser(unittest.TestCase):
    def test_nuvolapa_italsoft_cards_and_table_rows(self):
        sample_html = """
        <html><body>
          <header><a href="/home">Concorso finto in header</a></header>
          <nav><a href="/albo">Interpello finto in nav</a></nav>
          <main>
            <div class="italsoft-alert">
              <h2>Concorso pubblico per Istruttore Informatico Cat. C</h2>
              <p>Pubblicato dal 28/12/2026 al 28/01/2027</p>
              <a href="?event=vediAllegato&id=123">Scarica bando PDF</a>
            </div>
            <table>
              <tr><td>N. Reg</td><td>Ente</td><td>Tipo</td><td>Oggetto</td><td>Dal</td><td>Al</td></tr>
              <tr>
                <td>101/2026</td>
                <td>Comune di Morciano</td>
                <td>Bando</td>
                <td>Avviso di selezione pubblica per Agente di Polizia Locale</td>
                <td>29/12/2026</td>
                <td>15/01/2027</td>
                <td><a href="?page_id=35624&pub_token=abc123">Dettaglio</a></td>
              </tr>
            </table>
          </main>
          <footer><a href="/privacy">Concorso finto in footer</a></footer>
        </body></html>
        """
        items = parse_html_links(sample_html, "https://morcianodiromagna.nuvolapalitalsoft.it/?page_id=35624")
        titles = [i["text"] for i in items]

        self.assertTrue(any("Istruttore Informatico" in t for t in titles))
        self.assertTrue(any("Agente di Polizia Locale" in t for t in titles))
        # Verifica esclusione nav/header/footer
        self.assertFalse(any("finto in header" in t for t in titles))
        self.assertFalse(any("finto in nav" in t for t in titles))
        self.assertFalse(any("finto in footer" in t for t in titles))

        card = next(i for i in items if "Istruttore Informatico" in i["text"])
        self.assertEqual(card["dateStr"], "28/12/2026")
        self.assertIn("vediAllegato", card["href"])

        row = next(i for i in items if "Agente di Polizia Locale" in i["text"])
        self.assertEqual(row["dateStr"], "29/12/2026")

    def test_wordpress_school_links_exclude_layout_noise(self):
        sample_html = """
        <html><body>
          <nav class="menu-item"><a href="/concorsi">Concorso menu navigazione</a></nav>
          <main>
            <article>
              <time datetime="2026-12-30">30 Dicembre 2026</time>
              <a href="/interpello-b016/">Interpello classe di concorso B016 informatica</a>
            </article>
            <a href="#main-container">Salta al contenuto principale</a>
          </main>
          <div id="footer-widget"><a href="/footer-bando">Bando in footer widget</a></div>
        </body></html>
        """
        items = parse_html_links(sample_html, "https://www.isissgobetti.edu.it/")
        self.assertEqual(len(items), 1)
        self.assertIn("B016", items[0]["text"])
        self.assertEqual(items[0]["dateStr"], "2026-12-30")
        self.assertEqual(items[0]["href"], "https://www.isissgobetti.edu.it/interpello-b016/")


class TestFilteringAndRegression(unittest.TestCase):
    def test_whole_word_and_exclusions(self):
        # 'AT' non deve fare match dentro 'Stato' o 'Offerta'
        self.assertEqual(find_matching_keywords("Offerta formativa dello Stato", ["AT"]), [])
        self.assertEqual(find_matching_keywords("Interpello AT informatica", ["AT"]), ["AT"])
        self.assertTrue(excluded_by_keywords("Concorso per Dirigente Tecnico", KEYWORDS_INPA_EXCLUDE))
        self.assertTrue(excluded_by_keywords("Selezione Categoria D Funzionario", KEYWORDS_INPA_EXCLUDE))

    def test_geo_rimini_and_15_day_window(self):
        self.assertTrue(_is_in_provincia_rimini("Concorso Comune di Gabicce Mare", "Comune di Gabicce Mare", "Marche"))
        self.assertTrue(_is_in_provincia_rimini("Avviso Unione Valconca", "Unione Valconca", "Emilia Romagna, Rimini"))
        self.assertFalse(_is_in_provincia_rimini("Concorso Polizia Locale", "Comune di Capoliveri", "Nazionale"))
        self.assertFalse(_is_in_provincia_rimini("Mobilità Agente", "Comune di Pietragalla", "Nazionale"))

        now = datetime(2027, 1, 1, 12, 0, 0)
        self.assertTrue(is_recent("2026-12-25", max_days=15, now=now))
        self.assertFalse(is_recent("2026-12-10", max_days=15, now=now))

    def test_regression_rejected_pa_noise_cases(self):
        rejected_cases = [
            ("Modifica orari sportello Polizia Locale Rimini", KEYWORDS_COMUNI, KEYWORDS_COMUNI_EXCLUDE),
            ("Comune di San Clemente - Saldo anno 2026 IMU e TARI", KEYWORDS_COMUNI, KEYWORDS_COMUNI_EXCLUDE),
            ("Determina di affidamento diretto fornitura materiale informatico", KEYWORDS_COMUNI, KEYWORDS_COMUNI_EXCLUDE),
            ("Bando di gara per manutenzione impianti tecnici", KEYWORDS_COMUNI, KEYWORDS_COMUNI_EXCLUDE),
        ]
        for title, kw, excl in rejected_cases:
            with self.subTest(title=title):
                matched = passes_recruitment_gates(title, "", kw, excl, native_recruitment=False)
                self.assertEqual(matched, [], f"Doveva essere SCARTATO: {title}")

    def test_regression_promoted_real_recruitment_cases(self):
        promoted_cases = [
            (
                "Concorso pubblico per Istruttore Informatico Cat. C - Comune di Misano Adriatico",
                KEYWORDS_COMUNI,
                KEYWORDS_COMUNI_EXCLUDE,
                False,
            ),
            (
                "Avviso di selezione pubblica per Agente di Polizia Locale - Comune di Morciano",
                KEYWORDS_COMUNI,
                KEYWORDS_COMUNI_EXCLUDE,
                False,
            ),
            (
                "Interpello classe di concorso B016 laboratori di scienze e tecnologie informatiche - ISISS Gobetti",
                KEYWORDS_GOBETTI,
                None,
                True,
            ),
            (
                "Calendario e orari prove scritte Concorso Istruttore Tecnico - Rimini",
                KEYWORDS_COMUNI,
                KEYWORDS_COMUNI_EXCLUDE,
                False,
            ),
        ]
        for title, kw, excl, allow_interp in promoted_cases:
            with self.subTest(title=title):
                matched = passes_recruitment_gates(
                    title,
                    "",
                    kw,
                    excl,
                    native_recruitment=False,
                    allow_interpello_only=allow_interp,
                )
                self.assertTrue(len(matched) > 0, f"Doveva essere PROMOSSO: {title}")
                self.assertTrue(find_matching_keywords(title, GEO_RIMINI_TERMS) or "Gobetti" in title)

    def test_inpa_native_gate_and_geo(self):
        today_iso = datetime.now().strftime("%Y-%m-%dT09:00:00Z")
        raw_ok = {
            "id": "abc-1",
            "titolo": "Concorso pubblico per Istruttore Informatico",
            "figuraRicercata": "Istruttore Informatico",
            "entiRiferimento": ["Comune di Misano Adriatico"],
            "sedi": ["Emilia Romagna", "Rimini"],
            "dataPubblicazione": today_iso,
            "dataScadenza": "2027-02-01",
            "descrizioneBreve": "Assunzione a tempo indeterminato Area Istruttori.",
        }
        parsed = _parse_api_bando(
            raw_ok,
            KEYWORDS_INPA_LOCALE_INCLUDE,
            KEYWORDS_INPA_EXCLUDE,
            "inpa-locale",
            "Rimini",
            header="InPA",
            emoji="🏛️",
            hashtags="#inpa",
            target_name="InPA",
        )
        self.assertIsNotNone(parsed)

        raw_national = dict(raw_ok, id="abc-2", entiRiferimento=["Comune di Milano"], sedi=["Nazionale"])
        self.assertIsNone(
            _parse_api_bando(
                raw_national,
                KEYWORDS_INPA_LOCALE_INCLUDE,
                KEYWORDS_INPA_EXCLUDE,
                "inpa-locale",
                "Rimini",
                header="InPA",
                emoji="🏛️",
                hashtags="#inpa",
                target_name="InPA",
            )
        )


class TestStateHealthAndHeartbeat(unittest.TestCase):
    def test_sqlite_migration_and_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_file = tmp_path / "test.db"
            conn = sqlite3.connect(db_file)
            conn.execute("CREATE TABLE sent_alerts (id INTEGER PRIMARY KEY, alert_id TEXT UNIQUE, sent_at TEXT)")
            conn.execute("INSERT INTO sent_alerts (alert_id, sent_at) VALUES ('usp::a', '2026-12-20 10:00:00')")
            conn.execute("INSERT INTO sent_alerts (alert_id, sent_at) VALUES ('ic::b', '2026-12-21 11:00:00')")
            conn.commit()
            conn.close()

            data_dir = tmp_path / "data"
            src_cnt, dst_cnt = migrate_sqlite_to_json(db_path=db_file, data_dir=data_dir)
            self.assertEqual((src_cnt, dst_cnt), (2, 2))

            st = StateManager(data_dir=data_dir)
            self.assertTrue(st.is_alert_sent("usp::a"))
            self.assertTrue(st.is_alert_sent("ic::b"))
            self.assertFalse(st.is_alert_sent("usp::c"))
            st.mark_alert_sent("usp::c", title="Nuovo Interpello")
            st.save()

            st2 = StateManager(data_dir=data_dir)
            self.assertEqual(st2.alert_count, 3)
            self.assertTrue(st2.is_alert_sent("usp::c"))

    def test_failure_alert_3_runs_and_24h_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = StateManager(data_dir=Path(tmp) / "data")
            t0 = datetime(2027, 1, 4, 8, 0, 0, tzinfo=timezone.utc)

            # 1° e 2° errore: nessun alert
            st.record_target_result("comuni", ok=False, error="err1", now=t0)
            self.assertFalse(st.should_send_failure_alert("comuni", now=t0))
            st.record_target_result("comuni", ok=False, error="err2", now=t0 + timedelta(hours=6))
            self.assertFalse(st.should_send_failure_alert("comuni", now=t0 + timedelta(hours=6)))

            # 3° errore consecutivo: scatta l'alert
            t3 = t0 + timedelta(hours=12)
            st.record_target_result("comuni", ok=False, error="err3", now=t3)
            self.assertTrue(st.should_send_failure_alert("comuni", now=t3))
            st.mark_failure_alert_sent("comuni", now=t3)

            # 4° errore entro 24h: cooldown attivo -> NO alert
            t4 = t3 + timedelta(hours=6)
            st.record_target_result("comuni", ok=False, error="err4", now=t4)
            self.assertFalse(st.should_send_failure_alert("comuni", now=t4))

            # Dopo 24h: alert di nuovo consentito
            t5 = t3 + timedelta(hours=25)
            st.record_target_result("comuni", ok=False, error="err5", now=t5)
            self.assertTrue(st.should_send_failure_alert("comuni", now=t5))

            # Ripristino OK azzera consecutive_failures
            st.record_target_result("comuni", ok=True, raw_count=20, now=t5 + timedelta(hours=1))
            self.assertEqual(st.get_target_health("comuni")["consecutive_failures"], 0)
            self.assertFalse(st.should_send_failure_alert("comuni", now=t5 + timedelta(hours=1)))

    def test_weekly_heartbeat_monday_and_7_days(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = StateManager(data_dir=Path(tmp) / "data")
            monday_1 = datetime(2027, 1, 4, 8, 0, 0, tzinfo=timezone.utc)   # Lunedì
            tuesday_1 = datetime(2027, 1, 5, 8, 0, 0, tzinfo=timezone.utc)  # Martedì
            monday_2 = datetime(2027, 1, 11, 8, 0, 0, tzinfo=timezone.utc)  # Lunedì +7gg

            self.assertFalse(st.should_send_weekly_heartbeat(now=tuesday_1))
            self.assertTrue(st.should_send_weekly_heartbeat(now=monday_1))
            st.mark_weekly_heartbeat_sent(now=monday_1)

            # Stesso lunedì pomeriggio -> NO
            self.assertFalse(st.should_send_weekly_heartbeat(now=monday_1 + timedelta(hours=6)))
            # Lunedì successivo (+7 giorni esatti) -> SÌ
            self.assertTrue(st.should_send_weekly_heartbeat(now=monday_2))


class TestAiJudge(unittest.TestCase):
    def test_ai_judge_disabled_without_key(self):
        cands = [{"title": "Concorso Istruttore Informatico", "target": "Comuni"}]
        out = asyncio.run(filter_candidates_with_ai(cands, api_key=""))
        self.assertEqual(len(out), 1)
        self.assertNotIn("ai_badge", out[0])

    def test_ai_judge_promotes_and_rejects_with_badge(self):
        cands = [
            {"title": "Concorso Istruttore Informatico Cat. C", "target": "Comuni"},
            {"title": "Avviso generico non lavorativo", "target": "Comuni"},
        ]
        fake_resp = MagicMock()
        fake_resp.raise_for_status = MagicMock()
        fake_resp.json.return_value = {
            "candidates": [{
                "content": {
                    "parts": [{
                        "text": json.dumps({
                            "results": [
                                {"id": "0", "keep": True, "score": 9, "summary": "Istruttore Informatico Cat. C, diploma"},
                                {"id": "1", "keep": False, "score": 2, "summary": "Non è un bando di lavoro"},
                            ]
                        })
                    }]
                }
            }]
        }
        fake_client = MagicMock()
        fake_client.post = AsyncMock(return_value=fake_resp)

        with self.assertLogs("bandi-monitor.ai", level="INFO") as cm:
            out = asyncio.run(filter_candidates_with_ai(cands, client=fake_client, api_key="fake-key"))
        called_url = fake_client.post.call_args.args[0]
        self.assertIn("models/gemini-3.5-flash-lite:generateContent", called_url)
        self.assertTrue(any("Gemini OK (HTTP 200)" in line for line in cm.output))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["ai_badge"], "🤖 AI 9/10 — Istruttore Informatico Cat. C, diploma")

        msg = format_telegram_alert(
            header="Comune di Misano",
            emoji="🏖️",
            title=out[0]["title"],
            href="https://example.it/bando",
            ai_badge=out[0]["ai_badge"],
        )
        self.assertTrue(msg.startswith("<b>🤖 AI 9/10 — Istruttore Informatico Cat. C, diploma</b>"))

    def test_ai_judge_fail_open_on_error(self):
        cands = [{"title": "Concorso Istruttore Tecnico", "target": "Comuni"}]
        fake_client = MagicMock()
        fake_client.post = AsyncMock(side_effect=RuntimeError("network down"))
        out = asyncio.run(filter_candidates_with_ai(cands, client=fake_client, api_key="fake-key"))
        self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()
