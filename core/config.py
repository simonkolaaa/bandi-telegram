import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")
CHECK_INTERVAL_SECONDS = 43200
MAX_ITEM_AGE_DAYS = 15

# TARGET 0 — USP Rimini
KEYWORDS_USP = ["Interpello", "B-16", "Informatica", "ADSS", "Sostegno superiore", "Assistente Tecnico", "AT informatica", "AT area informatica"]
USP_URLS = [
    "https://rn.istruzioneer.gov.it/",
    "https://rn.istruzioneer.gov.it/?s=interpello",
    "https://rn.istruzioneer.gov.it/?s=B-16",
    "https://www.istruzioneer.gov.it/",
    "https://www.istruzioneer.gov.it/category/avvisi-incarichi-dirigenziali-ii-fascia/",
    "https://www.istruzioneer.gov.it/albo-pretorio",
    "https://www.istruzioneer.gov.it/amministrazione-trasparente/",
    "https://www.istruzioneer.gov.it/amministrazione-trasparente/bandi-di-concorso",
    "https://www.istruzioneer.gov.it/?s=interpello+rimini",
    "https://www.istruzioneer.gov.it/?s=B-16+rimini",
    "https://www.istruzioneer.gov.it/?s=assistente+tecnico+rimini",
]

# TARGET 1 — ISISS Gobetti
KEYWORDS_GOBETTI = ["B-16", "Informatica", "ADSS", "Sostegno", "Assistente Tecnico"]
GOBETTI_URLS = [
    "https://www.isissgobetti.edu.it",
    "https://www.isissgobetti.edu.it/argomento/albo-sindacale/",
    "https://www.isissgobetti.edu.it/argomento/concorsi/",
    "https://www.isissgobetti.edu.it/albo-pretorio",
    "https://www.isissgobetti.edu.it/tipologia-servizio/personale-scolastico/",
    "https://www.isissgobetti.edu.it/amministrazione-trasparente/bandi-di-concorso",
    "https://www.isissgobetti.edu.it/index.php/avvisi",
    "https://www.isissgobetti.edu.it/index.php/circolari",
]

# TARGET 2 — INPA
INPA_PROVINCE_LOCALE = ["Rimini"]
INPA_COMUNI = ["San Clemente", "Morciano di Romagna", "Misano Adriatico", "Rimini"]
KEYWORDS_INPA_LOCALE_INCLUDE = ["Istruttore Informatico", "Istruttore Amministrativo", "Polizia Locale", "Agente di Polizia Locale", "Vigile", "Informatico", "Istruttore", "Operatore", "Assistente"]
KEYWORDS_INPA_POLIZIA_INCLUDE = ["Polizia di Stato", "Polizia Locale", "Vigile", "Istruttore Informatico", "Istruttore Amministrativo", "Vice Ispettore", "Sovrintendente", "Ispettore Tecnico", "Assistente Tecnico", "Agente Tecnico", "Telematica", "Informatica Polizia", "Operatore Tecnico Polizia"]
KEYWORDS_INPA_EXCLUDE = ["Funzionario", "Categoria D", "Cat. D", "Cat D", "Direttore", "Dirigente"]
INPA_BASE = "https://www.inpa.gov.it"
INPA_SEARCH = f"{INPA_BASE}/bandi-e-avvisi/"
INPA_REGION_EMILIA = "5"

# TARGET 3 — Comuni
KEYWORDS_COMUNI = ["Polizia Locale", "Istruttore", "Amministrativo", "Informatico", "Ufficio"]
COMUNI_CONFIG = [
    {
        "name":  "Comune di San Clemente",
        "emoji": "\U0001f3d8\ufe0f",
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
        "urls": [
            "https://comune.morcianodiromagna.rn.it/",
            "https://comune.morcianodiromagna.rn.it/albo-pretorio",
            "https://comune.morcianodiromagna.rn.it/amministrazione-trasparente",
        ],
    },
    {
        "name":  "Comune di Misano Adriatico",
        "emoji": "\U0001f3d6\ufe0f",
        "urls": [
            "https://www.comune.misano-adriatico.rn.it/it-it/amministrazione/bandi-di-concorso",
            "https://www.comune.misano-adriatico.rn.it/albo-pretorio",
            "https://www.comune.misano-adriatico.rn.it/it-it/novita/avvisi",
            "https://www.comune.misano-adriatico.rn.it/it-it/home",
        ],
    },
]

# TARGET 4 — IC
KEYWORDS_IC = ["B-16", "Informatica", "Assistente Tecnico", "AT", "Interpello", "ATA"]
KEYWORDS_IC_EXCLUDE = ["Laurea", "Categoria A", "Cat. A", "Categoria B", "Cat. B"]
IC_CONFIG = [
    {
        "name":  "IC Valle del Conca (Morciano / San Clemente)",
        "emoji": "\U0001f3eb",
        "cod":   "RNIC80800C",
        "urls": [
            "https://icvalledelconca.edu.it/",
            "https://icvalledelconca.edu.it/servizio/albo-pretorio/",
            "https://icvalledelconca.edu.it/albo-pretorio",
            "https://icvalledelconca.edu.it/argomento/personale-ata/",
            "https://icvalledelconca.edu.it/la-segreteria-comunica/",
            "https://icvalledelconca.edu.it/amministrazione-trasparente/bandi-di-concorso",
        ],
    },
    {
        "name":  "IC Misano Adriatico",
        "emoji": "\U0001f3d6\ufe0f",
        "cod":   "RNIC80700L",
        "urls": [
            "https://www.icmisano.edu.it/",
            "https://www.icmisano.edu.it/albo-pretorio",
            "https://www.icmisano.edu.it/argomento/personale-ata/",
            "https://www.icmisano.edu.it/la-segreteria-comunica/",
            "https://www.icmisano.edu.it/amministrazione-trasparente/bandi-di-concorso",
        ],
    },
]

# TARGET 5 — Polizia di Stato
KEYWORDS_POLIZIA = ["Ispettore Tecnico", "Agente Tecnico", "Telematica", "concorso", "bando", "selezione", "reclutamento", "posti"]
KEYWORDS_POLIZIA_EXCLUDE = ["notizia", "fermata", "frode", "comunicato", "operazione", "blitz", "sequestro", "arresti", "criminalit", "detenuto", "indagine"]
POLIZIA_URLS = [
    "https://www.poliziadistato.it/articolo/concorsi-pubblici",
    "https://www.poliziadistato.it/articolo/view/20028",
    "https://www.poliziadistato.it/concorsi",
]

PAGE_TIMEOUT = 35_000
ELEMENT_TIMEOUT = 15_000
