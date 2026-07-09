# 📡 Bandi Monitor v2.0

Script Python per il monitoraggio automatico di bandi, interpelli e concorsi pubblici — Anno Scolastico 2026/2027.  
Usa **Playwright** per pagine dinamiche, **Telegram** per le notifiche, **PM2** per girare h24.

---

## 🎯 Target monitorati

| # | Target | Sito | Parole chiave incluse | Esclusioni |
|---|--------|------|-----------------------|------------|
| 0 | **USP Rimini** | istruzioneer.gov.it | Interpello, B-16, Informatica, ADSS, Sostegno superiore, Assistente Tecnico | — |
| 1 | **ISISS Gobetti De Gasperi** | isissgobetti.edu.it | B-16, Informatica, ADSS, Sostegno, Assistente Tecnico | — |
| 2 | **InPA** (Valconca/Rimini) | inpa.gov.it | Istruttore Informatico, Istruttore Amministrativo, Polizia Locale, Vigile, Informatico | Funzionario, Categoria D, Direttore, Dirigente |
| 3 | **Comune San Clemente** | comune.sanclemente.rn.it | Polizia Locale, Istruttore, Amministrativo, Informatico, Ufficio | — |
| 3 | **Comune Morciano di Romagna** | comune.morciano-di-romagna.rn.it | idem | — |
| 3 | **Comune Misano Adriatico** | comune.misanoadriatico.rn.it | idem | — |

---

## ⚙️ Setup iniziale

### 1. Installa le dipendenze Python

```bash
pip install -r requirements.txt
playwright install chromium
# Solo su server Linux:
playwright install-deps
```

### 2. Configura i token Telegram

```bash
copy .env.example .env
```

Modifica `.env` con i tuoi dati reali:

```env
TELEGRAM_BOT_TOKEN=123456789:AAxxxxxxxxxxxxxxxxxxxxxxxx
TELEGRAM_CHAT_ID=987654321
```

> Come ottenere i token:
> - **BOT_TOKEN** → parla con [@BotFather](https://t.me/BotFather) su Telegram
> - **CHAT_ID** → parla con [@userinfobot](https://t.me/userinfobot)

### 3. Crea la cartella log per PM2

```bash
mkdir logs
```

### 4. Test manuale (verifica tutto funzioni)

```bash
python monitor.py
```

Al primo avvio riceverai su Telegram il messaggio **"🚀 Bandi Monitor v2.0 avviato!"**.

---

## 🚀 Deployment con PM2 (background h24)

```bash
# Avvia il processo in background
pm2 start ecosystem.config.json

# Salva la configurazione (sopravvive ai reboot)
pm2 save

# Abilita avvio automatico all'accensione del sistema
pm2 startup
```

### Comandi PM2 utili

```bash
pm2 status                  # Stato di tutti i processi
pm2 logs bandi-monitor      # Log in tempo reale (Ctrl+C per uscire)
pm2 logs bandi-monitor --lines 50   # Ultime 50 righe di log
pm2 restart bandi-monitor   # Riavvia lo script
pm2 stop bandi-monitor      # Ferma il processo
pm2 delete bandi-monitor    # Rimuove dal registro PM2
```

---

## 📁 Struttura del progetto

```
bandi-telegram/
├── monitor.py              ← Script principale (v2.0)
├── requirements.txt        ← Dipendenze Python
├── ecosystem.config.json   ← Configurazione PM2
├── .env                    ← Token Telegram (NON committare!)
├── .env.example            ← Template .env
├── .gitignore              ← Esclude file sensibili
├── sent_alerts.json        ← Archivio anti-duplicati (auto-generato)
├── monitor.log             ← Log dello script (auto-generato)
└── logs/
    ├── pm2_out.log         ← Stdout PM2
    └── pm2_err.log         ← Stderr PM2
```

---

## 🔄 Logica di funzionamento

| Aspetto | Dettaglio |
|---------|-----------|
| **Frequenza** | 2 cicli/giorno (ogni 12 ore = 43200 s) |
| **Anti-duplicati** | `sent_alerts.json` — identificatore univoco per ogni bando |
| **Resilienza** | Timeout Playwright per sito, `try/except` su ogni URL — il crash di un sito non blocca gli altri |
| **Filtro InPA** | Esclude automaticamente bandi con "Funzionario", "Categoria D", ecc. |
| **Retry Telegram** | Fino a 3 tentativi con backoff progressivo in caso di errore di rete |

---

## 🛡️ Sicurezza

- Il file `.env` è in `.gitignore` — non verrà mai committato
- I token Telegram sono letti solo da variabili d'ambiente, mai hardcoded