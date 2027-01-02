import json
import logging
import re
import httpx

from core.config import AI_MIN_SCORE, GEMINI_API_KEY, GEMINI_MODEL

log = logging.getLogger("bandi-monitor.ai")

_GEMINI_URL_TMPL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

_SYSTEM_PROMPT = """Sei un filtro di massima precisione per bandi pubblici italiani rivolti a un candidato con DIPLOMA (profili: ITP classe B016/B-16 informatica, Assistente Tecnico ATA, Istruttore Informatico/Amministrativo/Tecnico Cat. C, Agente di Polizia Locale, Operatore/Assistente).

Valuta ciascun elemento JSON fornito e decidi se va PROMOSSO (keep: true, score >= 6) o SCARTATO (keep: false, score < 6).

PROMUOVI (keep: true, score 6..10) SOLO:
- Reali bandi di concorso pubblico, selezioni pubbliche, mobilità, interpelli scolastici, supplenze o graduatorie accessibili con diploma o senza requisito di laurea obbligatoria.
- Calendari/diari prove di concorsi coerenti con i profili sopra.

SCARTA SEMPRE (keep: false, score 1..5):
- Avvisi su orari di apertura/sportelli, chiusura uffici, viabilità, lavori stradali.
- Tributi, saldi IMU/TARI, bilanci, determine di spesa/liquidazione/affidamento diretto, acquisti o forniture IT.
- Gare d'appalto, manifestazioni di interesse per aziende/P.IVA, contributi/buoni spesa/borse di studio/centri estivi/ERP.
- Bandi chiaramente riservati a laureati (Funzionari Cat. D, EQ, Dirigenti, Medici, Ingegneri con laurea).
- Notizie di cronaca, eventi, convegni, cerimonie o comunicati non di reclutamento.

Restituisci ESCLUSIVAMENTE un JSON valido con schema:
{"results": [{"id": "<stesso id>", "keep": true, "score": 8, "summary": "Breve sintesi (ruolo, titolo richiesto, scadenza se presente, max 110 caratteri)"}]}
"""


def _extract_json_block(text: str) -> dict | None:
    if not text:
        return None
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
    return None


async def filter_candidates_with_ai(
    candidates: list[dict],
    client: httpx.AsyncClient | None = None,
    *,
    api_key: str | None = None,
    model: str | None = None,
) -> list[dict]:
    """
    Giudice AI opzionale basato su Gemini REST API (fail-open).
    - Se GEMINI_API_KEY non è configurata (o candidates è vuoto), restituisce i candidati invariati.
    - Se attiva, valuta in batch i candidati e promuove solo quelli con keep=True e score >= AI_MIN_SCORE,
      aggiungendo il campo `ai_badge` ("🤖 AI {score}/10 — {summary}").
    - In caso di qualsiasi errore HTTP/timeout/parsing, opera in modalità fail-open (promuove tutti).
    """
    if not candidates:
        return []

    key = (api_key if api_key is not None else GEMINI_API_KEY).strip()
    if not key:
        return candidates

    mdl = (model or GEMINI_MODEL or "gemini-3.5-flash-lite").strip()
    url = _GEMINI_URL_TMPL.format(model=mdl)

    payload_items = [
        {
            "id": str(idx),
            "target": c.get("target", ""),
            "title": (c.get("title") or "")[:240],
            "ente": (c.get("ente") or "")[:120],
            "date": (c.get("dateStr") or "")[:40],
            "scadenza": (c.get("scadenza") or "")[:40],
            "preview": (c.get("preview") or "")[:260],
        }
        for idx, c in enumerate(candidates)
    ]

    body = {
        "systemInstruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
        "contents": [
            {
                "role": "user",
                "parts": [{"text": json.dumps({"items": payload_items}, ensure_ascii=False)}],
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=30.0)
    try:
        resp = await http.post(
            url,
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json=body,
        )
        resp.raise_for_status()
        log.info(f"[AI-Judge] Gemini OK (HTTP 200) — modello={mdl}, candidati={len(candidates)}")
        data = resp.json()
        raw_text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        )
        parsed = _extract_json_block(raw_text)
        if not parsed or not isinstance(parsed.get("results"), list):
            log.warning("[AI-Judge] Risposta JSON non valida da Gemini — fail-open applicato.")
            return candidates

        decisions = {str(r.get("id")): r for r in parsed["results"] if isinstance(r, dict)}
        promoted: list[dict] = []
        for idx, cand in enumerate(candidates):
            dec = decisions.get(str(idx))
            if dec is None:
                # Fail-open sul singolo elemento mancante
                promoted.append(cand)
                continue
            keep = bool(dec.get("keep"))
            try:
                score = int(dec.get("score", 0))
            except (TypeError, ValueError):
                score = 0
            summary = str(dec.get("summary") or "").strip()[:140]

            if keep and score >= AI_MIN_SCORE:
                enriched = dict(cand)
                badge = f"🤖 AI {score}/10 — {summary}" if summary else f"🤖 AI {score}/10"
                enriched["ai_badge"] = badge
                promoted.append(enriched)
            else:
                log.info(
                    f"[AI-Judge] SCARTATO ({score}/10): {cand.get('title', '')[:80]} | motivo: {summary}"
                )
        return promoted

    except Exception as exc:
        log.warning(f"[AI-Judge] Errore chiamata Gemini ({exc}) — fail-open applicato.")
        return candidates
    finally:
        if owns_client:
            await http.aclose()
