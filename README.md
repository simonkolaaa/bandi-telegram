# 📡 Bandi Monitor

Sistema leggero in Python (**100% `httpx` + `BeautifulSoup`**, senza browser headless) per il monitoraggio automatico di bandi di concorso, selezioni pubbliche e interpelli scolastici nella **Provincia di Rimini e Comune di Gabicce Mare**, progettato per girare H24 a PC spento su **GitHub Actions**.

---

## 🎯 Target monitorati (7 target)

| # | Target | Fonte | Metodo |
|---|---|---|---|
| 0 | **USP Rimini / USR ER** | `rn.istruzioneer.gov.it`, `istruzioneer.gov.it` | RSS + HTML concorrente (`httpx` + `bs4`) |
| 1 | **ISISS Gobetti De Gasperi** | `isissgobetti.edu.it` | RSS + HTML concorrente (`httpx` + `bs4`) |
| 2a | **InPA Locale (RN / Valconca / Gabicce)** | `portale.inpa.gov.it` | REST API ufficiale `search-better` (`httpx`) |
| 2b | **InPA Polizia (Provincia di Rimini / Gabicce)** | `portale.inpa.gov.it` | REST API ufficiale `search-better` (`httpx`) |
| 3 | **Comuni (San Clemente, Morciano, Misano, Gabicce Mare)** | Siti comunali + Albi Pretori NuvolaPA | RSS + HTML concorrente (`httpx` + `bs4`) |
| 4 | **Istituti Comprensivi (IC Valle del Conca, IC Misano)** | `icvalledelconca.edu.it`, `icmisano.edu.it` | RSS + HTML concorrente (`httpx` + `bs4`) |
| 5 | **Polizia di Stato (Provincia di Rimini)** | `poliziadistato.it` | HTML concorrente (`httpx` + `bs4`) |

---

## 🛡️ Filtraggio ad alta precisione

1. **Doppio cancello obbligatorio** (`core/config.py`, `core/helpers.py`):
   - **Cancello A (`RECRUITMENT_INTENT_KEYWORDS`)**: sui target non nativi di reclutamento (`usp`, `schools`, `municipalities`, `polizia`), un avviso passa solo se esprime un reale intento di reclutamento (`concorso`, `selezione pubblica`, `interpello`, `graduatoria`, `supplenza`, `b016`, `ata`, ecc.). Su `InPA` il cancello A è implicito.
   - **Cancello B (`KEYWORDS`)**: matching regex a parola intera sulle keyword di profilo/ruolo.
2. **Blacklist frasale anti-rumore PA (`PA_NOISE_EXCLUSIONS`)**: blocca automaticamente avvisi di orari sportello/viabilità, saldi IMU/TARI, bilanci, determine di liquidazione/affidamento diretto, forniture e gare d'appalto senza penalizzare avvisi reali come *"Calendario e orari prove scritte Concorso..."*.
3. **Filtro geografico e temporale**: solo enti della **Provincia di Rimini + Gabicce Mare** (`GEO_RIMINI_TERMS`) e avvisi pubblicati negli ultimi **15 giorni** (`MAX_ITEM_AGE_DAYS`).
4. **Giudice AI opzionale (`core/ai_judge.py`)**: se imposti `GEMINI_API_KEY` (default `gemini-3.5-flash-lite`), i nuovi bandi vengono valutati in batch via REST API (modalità **fail-open**): solo i bandi reali accessibili con diploma (`score >= 6`) vengono promossi con intestazione `🤖 AI {score}/10 — {summary}`.

---

## ⚡ Esecuzione locale e CLI

```bash
pip install -r requirements.txt
```

Configura `.env` (non committato):
```env
TELEGRAM_BOT_TOKEN=123456789:AAxxxxxxxxxxxxxxxxxxxxxxxx
TELEGRAM_CHAT_ID=987654321
# Opzionale — attiva il giudice AI Gemini (fail-open):
# GEMINI_API_KEY=AIza...
# GEMINI_MODEL=gemini-3.5-flash-lite
```

Comandi disponibili:
```bash
# Ciclo singolo (modalità GitHub Actions: notifica solo nuovi bandi, nessun riepilogo a 0)
python main.py --once

# Sola lettura: zero invii Telegram, zero scritture su data/, stampa tabella tempi/match
python main.py --once --dry-run

# Forza l'invio del riepilogo su Telegram anche con 0 nuovi bandi
python main.py --once --send-summary

# Debug di un singolo target (usp, gobetti, inpa, inpa-locale, inpa-polizia, comuni, ic, polizia)
python main.py --once --dry-run --target=inpa

# Test automatici (zero chiamate di rete)
python -m unittest discover -s tests -v
```

---

## ☁️ Esecuzione H24 su GitHub Actions (`bot-state`)

Il workflow [`.github/workflows/bandi-monitor.yml`](.github/workflows/bandi-monitor.yml) gira automaticamente **3 volte al giorno** (`07:00`, `13:00`, `19:00` UTC → ~08:00, 14:00, 20:00 ora italiana) e supporta l'avvio manuale (`workflow_dispatch`) con opzioni `dry_run`, `send_summary` e `target`.

### Secrets da configurare su GitHub
In **Settings → Secrets and variables → Actions**:
- `TELEGRAM_BOT_TOKEN` *(obbligatorio)*
- `TELEGRAM_CHAT_ID` *(obbligatorio)*
- `GEMINI_API_KEY` *(opzionale, attiva il giudice AI)*

### Persistenza stato senza sporcare `main`
Lo stato (`data/sent_alerts.json` e `data/health.json`) viene salvato esclusivamente su un **branch orfano dedicato `bot-state`**:
- Zero commit automatici su `main`.
- **Alert tecnico**: notifica Telegram solo dopo **3 fallimenti consecutivi** su uno stesso target (con cooldown di 24 ore).
- **Heartbeat settimanale**: una conferma automatica il **lunedì** (`7/7 target attivi`) se sono trascorsi almeno 7 giorni dal precedente heartbeat.

---

## 📁 Struttura del progetto

```text
bandi-telegram/
├── .github/workflows/
│   └── bandi-monitor.yml   ← Workflow GitHub Actions (3x/giorno + branch bot-state)
├── core/
│   ├── config.py           ← Target, URL, keyword, esclusioni PA e filtro geo
│   ├── helpers.py          ← Doppio cancello, parser RSS/date, formattazione Telegram
│   ├── html_parser.py      ← Motore concorrente httpx + BeautifulSoup (NuvolaPA/WP/PA)
│   ├── ai_judge.py         ← Giudice AI opzionale Gemini REST (fail-open)
│   ├── state.py            ← Persistenza atomica JSON (sent_alerts.json + health.json)
│   └── notifier.py         ← Client Telegram con retry/429, alert tecnici e heartbeat
├── scrapers/
│   ├── usp.py              ← USP Rimini / USR Emilia-Romagna
│   ├── schools.py          ← ISISS Gobetti + IC Valle del Conca & IC Misano
│   ├── inpa.py             ← API REST InPA Locale e Polizia (RN + Gabicce Mare)
│   ├── municipalities.py   ← San Clemente, Morciano, Misano, Gabicce Mare
│   └── polizia.py          ← Polizia di Stato (filtrato su Provincia di Rimini)
├── data/                   ← Stato persistito su branch bot-state
│   ├── sent_alerts.json
│   └── health.json
├── tests/
│   └── test_bandi.py       ← Suite unittest offline (parsing, filtri, stato, regressioni)
├── main.py                 ← Entry point CLI (--once, --dry-run, --send-summary, --target)
└── requirements.txt        ← httpx, beautifulsoup4, python-dotenv
```
