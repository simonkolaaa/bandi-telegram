# -*- coding: utf-8 -*-
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
"""
Investigazione completa dei siti Comuni e Scuole.
Per ogni sito:
  1. Carica la homepage
  2. Cerca link relativi ad 'albo', 'bandi', 'concorsi', 'trasparente', 'interpello', 'personale'
  3. Visita quei link e verifica se contengono contenuto utile
  4. Riporta URL funzionanti e struttura

Eseguire con: python check_sites.py
"""
import asyncio
import re
from urllib.parse import urljoin, urlparse
from playwright.async_api import async_playwright, TimeoutError as PWT

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")

KEYWORDS_LINK = [
    "albo", "bandi", "concorso", "concorsi", "trasparente",
    "interpello", "personale", "selezione", "lavora", "avvisi",
    "recruitment", "reclutamento", "opportunit",
]

SITES = [
    # (label, homepage, note)
    ("Comune San Clemente",         "https://comune.sanclemente.rn.it/"),
    ("Comune Morciano di Romagna",  "https://www.comune.morciano-di-romagna.rn.it/"),
    ("Comune Misano Adriatico",     "https://www.comune.misano-adriatico.rn.it/it-it/home"),
    ("ISISS Gobetti De Gasperi",    "https://www.isissgobetti.edu.it"),
    ("IC Valle del Conca",          "https://www.icvalledelconca.edu.it/"),
    ("IC Misano Adriatico",         "https://www.icmisano.edu.it"),
    ("USP Rimini (istruzioneer)",   "https://www.istruzioneer.gov.it/"),
]

JS_COLLECT = """
(baseUrl) => {
    const kw = ['albo', 'bandi', 'concorso', 'concorsi', 'trasparente',
                'interpello', 'personale', 'selezione', 'avvisi', 'lavora',
                'reclutamento', 'opportunit', 'recruitment'];
    const results = [];
    const seen = new Set();
    document.querySelectorAll('a[href]').forEach(a => {
        const href = a.href || '';
        const text = (a.innerText || a.textContent || '').trim().toLowerCase();
        const hrefLow = href.toLowerCase();
        const match = kw.some(k => hrefLow.includes(k) || text.includes(k));
        if (match && href && !seen.has(href) && 
            !href.includes('mailto') && !href.includes('javascript')) {
            seen.add(href);
            results.push({href, text: a.innerText.trim().slice(0, 80)});
        }
    });
    return results;
}
"""

JS_PAGE_CONTENT = """
() => {
    const body = document.body;
    if (!body) return {text: '', links: 0, hasContent: false};
    const text = body.innerText.slice(0, 500);
    const links = document.querySelectorAll('a[href]').length;
    return {text, links, hasContent: text.length > 100};
}
"""

async def investigate_site(page, label, homepage):
    print(f"\n{'='*60}")
    print(f"  {label}")
    print(f"  Homepage: {homepage}")
    print(f"{'='*60}")

    found_urls = []

    # 1. Carica homepage
    try:
        await page.goto(homepage, timeout=20000, wait_until="domcontentloaded")
        await page.wait_for_timeout(2500)
        content = await page.evaluate(JS_PAGE_CONTENT)
        print(f"  Homepage OK — links={content['links']}, content={content['hasContent']}")
        final_url = page.url
        if final_url != homepage:
            print(f"  → Redirect a: {final_url}")
            homepage = final_url
    except PWT:
        print(f"  TIMEOUT homepage")
        return found_urls
    except Exception as e:
        print(f"  ERRORE homepage: {str(e)[:80]}")
        return found_urls

    # 2. Raccogli link rilevanti
    try:
        links = await page.evaluate(JS_COLLECT, homepage)
        base_domain = urlparse(homepage).netloc
        
        # Filtra solo link dello stesso dominio o subdomini
        links = [l for l in links 
                 if base_domain in l['href'] or l['href'].startswith('/')]
        
        # Dedup e limita
        seen = set()
        unique_links = []
        for l in links:
            if l['href'] not in seen:
                seen.add(l['href'])
                unique_links.append(l)
        links = unique_links[:20]
        
        print(f"  Link rilevanti trovati: {len(links)}")
    except Exception as e:
        print(f"  ERRORE raccolta link: {e}")
        links = []

    # 3. Visita ogni link e verifica
    for link in links:
        url = link['href']
        text = link['text']
        try:
            await page.goto(url, timeout=12000, wait_until="domcontentloaded")
            await page.wait_for_timeout(1000)
            info = await page.evaluate(JS_PAGE_CONTENT)
            status = "[OK]   " if info['hasContent'] else "[vuoto]"
            print(f"  {status} [{text[:40]:40}]  {url[:70]}")
            if info['hasContent']:
                snippet = info['text'].replace('\n', ' ')[:120]
                print(f"         Preview: {snippet}")
                found_urls.append({'label': text, 'url': url, 'content': info['text']})
        except PWT:
            print(f"  [TIMEOUT]  [{text[:40]:40}]  {url[:60]}")
        except Exception as e:
            print(f"  [ERRORE]   [{text[:40]:40}]  {str(e)[:50]}")

    # 4. Tenta URL tipici dell'albo pretorio se non trovati
    albo_candidates = []
    parsed = urlparse(homepage)
    base = f"{parsed.scheme}://{parsed.netloc}"
    
    # Pattern comuni nei siti pubblici italiani
    for path in [
        "/albo-pretorio", "/albo_pretorio", "/albo",
        "/it-it/albo-pretorio", "/it-it/albo_pretorio",
        "/amministrazione-trasparente/bandi-di-concorso-0",
        "/amministrazione-trasparente/bandi-di-concorso",
        "/it-it/amministrazione-trasparente",
        "/bandi-di-concorso", "/concorsi", "/bandi",
        "/avvisi", "/news", "/notizie", "/comunicati",
        "/personale-ata", "/ata", "/interpelli",
        "/index.php/albo-pretorio", "/index.php/bandi",
        "/index.php/avvisi", "/index.php/circolari",
        "/it-it/home/concorsi-e-selezioni", 
    ]:
        candidate = base + path
        # Salta se già visitato
        if any(candidate in l['url'] for l in found_urls):
            continue
        albo_candidates.append(candidate)

    if albo_candidates:
        print(f"\n  Test {len(albo_candidates)} URL albo/bandi standard...")
        for url in albo_candidates:
            try:
                await page.goto(url, timeout=8000, wait_until="domcontentloaded")
                await page.wait_for_timeout(800)
                info = await page.evaluate(JS_PAGE_CONTENT)
                if info['hasContent'] and info['links'] > 2:
                    snippet = info['text'].replace('\n', ' ')[:100]
                    print(f"  [TROVATO] {url}")
                    print(f"            Preview: {snippet}")
                    found_urls.append({'label': 'albo/bandi', 'url': url, 'content': info['text']})
            except (PWT, Exception):
                pass  # Silenzioso per i 404

    return found_urls


async def main():
    results = {}
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"]
        )
        ctx = await browser.new_context(
            user_agent=UA, locale="it-IT",
            viewport={"width": 1280, "height": 900},
            ignore_https_errors=True,
        )
        page = await ctx.new_page()

        for label, homepage in SITES:
            found = await investigate_site(page, label, homepage)
            results[label] = found

        await ctx.close()
        await browser.close()

    # Riepilogo finale
    print("\n" + "="*60)
    print("RIEPILOGO URL FUNZIONANTI PER TARGET")
    print("="*60)
    for label, urls in results.items():
        print(f"\n### {label}")
        if urls:
            for u in urls:
                print(f"  [OK] {u['url']}")
        else:
            print("  [NON TROVATO] Nessun URL utile")


if __name__ == "__main__":
    asyncio.run(main())
