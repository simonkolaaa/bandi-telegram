import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")
GEMINI_API_KEY     = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL       = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
AI_MIN_SCORE       = 6

CHECK_INTERVAL_SECONDS = 43200  # 12 ore (usato solo in modalità daemon locale opzionale)
MAX_ITEM_AGE_DAYS = 15
SEND_CYCLE_REPORT = False       # In --once normale niente spam con 0 nuovi; usare --send-summary per forzarlo
EXCLUDE_SERVIZIO_CIVILE = True  # Configurabile: esclude bandi di Servizio Civile

# Timeout HTTP e concorrenza (puro httpx, senza browser)
HTTP_TIMEOUT = 20.0
HTTP_MAX_CONCURRENCY = 6
HTTP_RETRIES = 2

# ---------------------------------------------------------------------------
# FILTRI ANTI-RUMORE PA E DOPPIO CANCELLO RECLUTAMENTO
# ---------------------------------------------------------------------------
# Cancello A: intento esplicito di reclutamento (richiesto sui target non-InPA)
RECRUITMENT_INTENT_KEYWORDS = [
    "concorso",
    "concorsi",
    "selezione pubblica",
    "avviso di selezione",
    "bando di concorso",
    "interpello",
    "interpelli",
    "assunzione",
    "assunzioni",
    "reclutamento",
    "graduatoria",
    "graduatorie",
    "supplenza",
    "supplenze",
    "messa a disposizione",
    "mobilità volontaria",
    "ricerca di personale",
    "diario prove",
    "prova selettiva",
    "classe di concorso",
    "b016",
    "b-16",
    "ata",
    "itp",
    "posti a tempo",
]

# Blacklist frasale anti-rumore PA (evita parole singole ambigue come 'orari' o 'bilancio')
PA_NOISE_EXCLUSIONS = [
    # Sportelli / orari / viabilità
    "modifica orari",
    "variazione orari",
    "variazione orario",
    "orari sportello",
    "orario sportello",
    "orari di apertura",
    "chiusura sportello",
    "chiusura uffici",
    "apertura al pubblico",
    "divieto di sosta",
    "lavori stradali",
    "senso unico",
    "chiusura strada",
    # Contabilità / tributi / acquisti PA
    "saldo anno",
    "saldo imu",
    "saldo tari",
    "acconto imu",
    "acconto tari",
    "variazione di bilancio",
    "bilancio di previsione",
    "rendiconto di gestione",
    "determina di liquidazione",
    "liquidazione fattura",
    "liquidazione spese",
    "impegno di spesa",
    "affidamento diretto",
    "determina a contrarre",
    "fornitura di",
    "acquisto di",
    "servizio di manutenzione",
    "incarico professionale",
    # Bandi non lavorativi
    "bando di gara",
    "gara d'appalto",
    "contributi economici",
    "buoni spesa",
    "borse di studio",
    "asilo nido",
    "mensa scolastica",
    "trasporto scolastico",
    "centri estivi",
    "alloggi erp",
]
if EXCLUDE_SERVIZIO_CIVILE:
    PA_NOISE_EXCLUSIONS.append("servizio civile")

# ---------------------------------------------------------------------------
# TARGET 0 — USP Rimini / USR Emilia-Romagna (RSS + HTML)
# ---------------------------------------------------------------------------
KEYWORDS_USP = [
    "Interpello",
    "B-16",
    "B16",
    "B016",
    "Informatica",
    "ADSS",
    "Sostegno superiore",
    "Assistente Tecnico",
    "AT informatica",
    "AT area informatica",
]
USP_FEEDS = [
    "https://rn.istruzioneer.gov.it/feed/",
    "https://www.istruzioneer.gov.it/feed/",
]
USP_URLS = [
    "https://rn.istruzioneer.gov.it/",
    "https://rn.istruzioneer.gov.it/?s=interpello",
    "https://rn.istruzioneer.gov.it/?s=B-16",
    "https://www.istruzioneer.gov.it/tutte-le-notizie/",
    "https://www.istruzioneer.gov.it/?s=interpello+rimini",
    "https://www.istruzioneer.gov.it/?s=B-16+rimini",
    "https://www.istruzioneer.gov.it/?s=assistente+tecnico+rimini",
]

# ---------------------------------------------------------------------------
# TARGET 1 — ISISS Gobetti De Gasperi (RSS + HTML)
# ---------------------------------------------------------------------------
KEYWORDS_GOBETTI = [
    "B-16",
    "B16",
    "B016",
    "Informatica",
    "ADSS",
    "Sostegno",
    "Assistente Tecnico",
    "Interpello",
]
GOBETTI_FEEDS = [
    "https://www.isissgobetti.edu.it/feed/",
]
GOBETTI_URLS = [
    "https://www.isissgobetti.edu.it/argomento/concorsi/",
    "https://www.isissgobetti.edu.it/novita/le-notizie/",
    "https://www.isissgobetti.edu.it/tipologia-servizio/personale-scolastico/",
    "https://www.isissgobetti.edu.it/amministrazione-trasparente/bandi-di-concorso",
]

# ---------------------------------------------------------------------------
# TARGET 2 — Portale InPA (REST API search-better pura via httpx)
# ---------------------------------------------------------------------------
INPA_PROVINCE_LOCALE = ["Rimini"]
INPA_PROVINCE_CODE   = "RN"
INPA_COMUNI = [
    "San Clemente",
    "Morciano di Romagna",
    "Misano Adriatico",
    "Gabicce Mare",
    "Rimini",
    "Unione Valconca",
]
# Termini geografici ammessi (Provincia di Rimini + Comune di Gabicce Mare)
# Usati per bloccare i bandi nazionali o di altri comuni fuori zona su InPA e Polizia
GEO_RIMINI_TERMS = [
    "Rimini",
    "Gabicce",
    "Gabicce Mare",
    "San Clemente",
    "Morciano",
    "Morciano di Romagna",
    "Misano",
    "Misano Adriatico",
    "Riccione",
    "Cattolica",
    "Valconca",
    "Unione Valconca",
    "Valmarecchia",
    "Bellaria",
    "Igea Marina",
    "Santarcangelo",
    "Coriano",
    "San Giovanni in Marignano",
    "Saludecio",
    "Mondaino",
    "Montegridolfo",
    "Montefiore Conca",
    "Montescudo",
    "Montecolombo",
    "Gemmano",
    "Verucchio",
    "Poggio Torriana",
    "Novafeltria",
    "Pennabilli",
    "San Leo",
    "Sant'Agata Feltria",
    "Maiolo",
    "Talamello",
    "Casteldelci",
]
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
KEYWORDS_INPA_POLIZIA_INCLUDE = [
    "Polizia di Stato",
    "Polizia Locale",
    "Polizia Municipale",
    "Vigile",
    "Istruttore di Vigilanza",
    "Vice Ispettore",
    "Sovrintendente",
    "Ispettore Tecnico",
    "Agente Tecnico",
    "Informatica Polizia",
    "Operatore Tecnico Polizia",
]
KEYWORDS_INPA_EXCLUDE = [
    "Funzionario",
    "Categoria D",
    "Cat. D",
    "Cat D",
    "Direttore",
    "Dirigente",
    "Elevate Professionalità",
]
INPA_BASE = "https://www.inpa.gov.it"
INPA_SEARCH = f"{INPA_BASE}/bandi-e-avvisi/"
INPA_DETAIL_URL = f"{INPA_BASE}/bandi-e-avvisi/dettaglio-bando-avviso/?concorso_id="
INPA_API_SEARCH = "https://portale.inpa.gov.it/concorsi-smart/api/concorso-public-area/search-better"
INPA_REGION_EMILIA = "5"

# ---------------------------------------------------------------------------
# TARGET 3 — Siti Comunali (RSS + NuvolaPA Albo/Bandi + HTML)
# ---------------------------------------------------------------------------
KEYWORDS_COMUNI = [
    "Polizia Locale",
    "Istruttore",
    "Amministrativo",
    "Informatico",
    "Concorso",
    "Selezione pubblica",
    "Mobilità",
    "Bando di concorso",
]
KEYWORDS_COMUNI_EXCLUDE = [
    "Funzionario",
    "Dirigente",
    "Voucher",
    "Centri Estivi",
    "Bando di gara",
]
if EXCLUDE_SERVIZIO_CIVILE:
    KEYWORDS_COMUNI_EXCLUDE.append("Servizio Civile")

COMUNI_CONFIG = [
    {
        "name":  "Comune di San Clemente",
        "emoji": "\U0001f3d8\ufe0f",
        "feeds": [],
        "urls": [
            "https://sanclemente.nuvolapalitalsoft.it/?page_id=753&voceamt=34",
            "https://sanclemente.nuvolapalitalsoft.it/?page_id=35624",
            "https://comune.sanclemente.rn.it/novita/",
            "https://comune.sanclemente.rn.it/tipi_notizia/avvisi",
        ],
    },
    {
        "name":  "Comune di Morciano di Romagna",
        "emoji": "\U0001f3d9\ufe0f",
        "feeds": [
            "https://comune.morcianodiromagna.rn.it/feed/",
        ],
        "urls": [
            "https://morcianodiromagna.nuvolapalitalsoft.it/?page_id=753&voceamt=33",
            "https://morcianodiromagna.nuvolapalitalsoft.it/?page_id=35624",
            "https://comune.morcianodiromagna.rn.it/novita/",
            "https://comune.morcianodiromagna.rn.it/tipi_notizia/avvisi",
        ],
    },
    {
        "name":  "Comune di Misano Adriatico",
        "emoji": "\U0001f3d6\ufe0f",
        "feeds": [],
        "urls": [
            "https://www.comune.misano-adriatico.rn.it/it-it/amministrazione/bandi-di-concorso",
            "https://www.comune.misano-adriatico.rn.it/it-it/novita/avvisi",
        ],
    },
    {
        "name":  "Comune di Gabicce Mare",
        "emoji": "\u26f5",
        "feeds": [],
        "urls": [
            "https://www.comune.gabicce-mare.pu.it/EG0/EGSCHTST49.HBL?en=e1610&MESSA=PUBBLICA",
            "https://www.comune.gabicce-mare.pu.it/EG0/EGSCHTST50.HBL?en=e1610&MESSA=PUBBLICA",
            "https://www.comune.gabicce-mare.pu.it/EG0/EGSCHTST6.HBL?en=e1610&MESSA=PUBBLICA",
            "https://www.comune.gabicce-mare.pu.it/",
        ],
    },
]

# ---------------------------------------------------------------------------
# TARGET 4 — Istituti Comprensivi locali (RSS + HTML)
# ---------------------------------------------------------------------------
KEYWORDS_IC = [
    "B-16",
    "B16",
    "B016",
    "Informatica",
    "Assistente Tecnico",
    "AT",
    "Interpello",
    "ATA",
]
KEYWORDS_IC_EXCLUDE = [
    "Laurea",
    "Categoria A",
    "Cat. A",
    "Categoria B",
    "Cat. B",
    "Collaboratore Scolastico",
    "assemblea sindacale",
    "sciopero",
    "ricorso",
    "elezioni",
    "proclamazione degli eletti",
    "posizioni economiche",
]
IC_CONFIG = [
    {
        "name":  "IC Valle del Conca (Morciano / San Clemente)",
        "emoji": "\U0001f3eb",
        "cod":   "RNIC80800C",
        "feeds": [
            "https://icvalledelconca.edu.it/feed/",
        ],
        "urls": [
            "https://icvalledelconca.edu.it/servizio/albo-pretorio/",
            "https://icvalledelconca.edu.it/argomento/personale-ata/",
            "https://icvalledelconca.edu.it/la-segreteria-comunica/",
            "https://icvalledelconca.edu.it/amministrazione-trasparente/bandi-di-concorso",
        ],
    },
    {
        "name":  "IC Misano Adriatico",
        "emoji": "\U0001f3d6\ufe0f",
        "cod":   "RNIC80700L",
        "feeds": [
            "https://www.icmisano.edu.it/feed/",
        ],
        "urls": [
            "https://www.icmisano.edu.it/novita/le-notizie/",
            "https://www.icmisano.edu.it/argomento/personale-ata/",
            "https://www.icmisano.edu.it/la-segreteria-comunica/",
            "https://www.icmisano.edu.it/amministrazione-trasparente/bandi-di-concorso",
        ],
    },
]

# ---------------------------------------------------------------------------
# TARGET 5 — Polizia di Stato (HTML filtrato su Provincia di Rimini)
# ---------------------------------------------------------------------------
KEYWORDS_POLIZIA = [
    "Ispettore Tecnico",
    "Agente Tecnico",
    "Vice Ispettore",
    "Allievi Agenti",
    "Telematica",
    "concorso pubblico",
    "concorso interno",
    "bando di concorso",
    "Concorso Fiamme",
    "assunzione",
]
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
    "Bandi di gara",
    "Concorsi conclusi",
    "Requisiti per diventare",
]
POLIZIA_URLS = [
    "https://www.poliziadistato.it/articolo/1375d00a4c052d27179714394",  # Concorsi in atto
    "https://www.poliziadistato.it/archivio/category/1051",              # Archivio Concorsi
    "https://www.poliziadistato.it/articolo/concorsi-pubblici",
]
