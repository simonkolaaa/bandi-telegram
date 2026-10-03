import re
from datetime import datetime, timedelta
from core.config import MAX_ITEM_AGE_DAYS

def matches_keywords(text: str, keywords: list[str]) -> bool:
    """True se almeno una keyword è presente nel testo (case-insensitive)."""
    t = text.lower()
    return any(kw.lower() in t for kw in keywords)

def excluded_by_keywords(text: str, excludes: list[str]) -> bool:
    """True se il testo contiene almeno una delle keyword di esclusione."""
    t = text.lower()
    return any(ex.lower() in t for ex in excludes)

_MESI_IT = {
    "gen": 1, "gennaio": 1, "feb": 2, "febbraio": 2, "mar": 3, "marzo": 3,
    "apr": 4, "aprile": 4, "mag": 5, "maggio": 5, "giu": 6, "giugno": 6,
    "lug": 7, "luglio": 7, "ago": 8, "agosto": 8, "set": 9, "settembre": 9,
    "ott": 10, "ottobre": 10, "nov": 11, "novembre": 11, "dic": 12, "dicembre": 12,
}

def parse_date_from_text(text: str) -> datetime | None:
    """Prova a estrarre una data dal testo usando pattern comuni italiani."""
    if not text:
        return None
    text = text.strip()

    m = re.search(r'(\d{4})-(\d{2})-(\d{2})', text)
    if m:
        try: return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError: pass

    m = re.search(r'(\d{1,2})[/\-](\d{1,2})[/\-](\d{2,4})', text)
    if m:
        try:
            day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if year < 100: year += 2000
            return datetime(year, month, day)
        except ValueError: pass

    m = re.search(r'(\d{1,2})\s+([a-zA-Zàèéìòù]+)\.?\s+(\d{4})', text, re.IGNORECASE)
    if m:
        day_s, month_s, year_s = m.group(1), m.group(2).lower().rstrip('.'), m.group(3)
        month_num = _MESI_IT.get(month_s) or _MESI_IT.get(month_s[:3])
        if month_num:
            try: return datetime(int(year_s), month_num, int(day_s))
            except ValueError: pass

    return None

def is_recent(date_str: str, title: str = "", max_days: int = MAX_ITEM_AGE_DAYS) -> bool:
    """Verifica se la data trovata è recente."""
    dt = parse_date_from_text(date_str) or parse_date_from_text(title)
    if dt is None: return True
    cutoff = datetime.now() - timedelta(days=max_days)
    return dt > cutoff
