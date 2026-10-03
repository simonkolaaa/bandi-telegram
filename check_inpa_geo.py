"""
Testa InPA via Playwright per scoprire:
1. Il vero URL con filtro geografico Rimini che funziona
2. I selettori CSS/Angular corretti per le card dei bandi
3. La struttura dei link ai bandi

Poi verifica tutti gli URL del monitor.
"""
import asyncio
import re
from playwright.async_api import async_playwright, TimeoutError as PWT

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")

INPA_URLS_TEST = [
    # URL base già noto che funziona
    "https://www.inpa.gov.it/bandi-e-avvisi/?text=Istruttore&page_num=0",
    # Prova con parametro ente (nome comune/provincia)
    "https://www.inpa.gov.it/bandi-e-avvisi/?text=Istruttore&ente=Rimini&page_num=0",
    # Prova status=OPEN per vedere solo bandi aperti
    "https://www.inpa.gov.it/bandi-e-avvisi/?text=Istruttore&status=OPEN&page_num=0",
]

JS_COUNT = """
() => {
    // Conta i link a pagine bando/avviso
    const links = [...document.querySelectorAll('a[href]')];
    const bandoLinks = links.filter(a => 
        a.href.includes('dettaglio-bando') || 
        a.href.includes('/bandi-e-avvisi/') && a.href.length > 50
    );
    // Cerca anche testo 'Rimini' nella pagina
    const body = document.body.innerText;
    const hasRimini = body.toLowerCase().includes('rimini');
    
    // Ottieni struttura card (prime 3)
    const cards = [];
    const selectors = [
        'app-card', '.card', 'article', 
        '[class*="bando"]', '[class*="avviso"]',
        '.listing-item', '.job-card', 'li'
    ];
    for (const sel of selectors) {
        const els = document.querySelectorAll(sel);
        if (els.length > 0 && els.length < 200) {
            cards.push({sel, count: els.length, 
                sample: els[0] ? els[0].innerText.slice(0, 100) : ''});
            break;
        }
    }
    
    return {
        bandoLinksCount: bandoLinks.length,
        bandoLinkSamples: bandoLinks.slice(0, 3).map(a => ({text: a.innerText.slice(0, 60), href: a.href})),
        hasRimini,
        totalLinks: links.length,
        cards,
        currentUrl: window.location.href,
    };
}
"""

async def test_inpa():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-gpu"]
        )
        ctx = await browser.new_context(
            user_agent=UA, locale="it-IT",
            viewport={"width": 1280, "height": 800},
            ignore_https_errors=True,
        )
        page = await ctx.new_page()

        for url in INPA_URLS_TEST:
            print(f"\n=== TEST: {url[:90]} ===")
            try:
                await page.goto(url, timeout=35000, wait_until="domcontentloaded")
                await page.wait_for_timeout(6000)  # Angular ha bisogno di tempo
                
                res = await page.evaluate(JS_COUNT)
                print(f"  URL corrente : {res['currentUrl'][:90]}")
                print(f"  Link a bandi : {res['bandoLinksCount']}")
                print(f"  Total links  : {res['totalLinks']}")
                print(f"  Contiene 'Rimini': {res['hasRimini']}")
                if res['bandoLinkSamples']:
                    print("  Campioni bandi:")
                    for s in res['bandoLinkSamples']:
                        print(f"    - {s['text']!r:50} -> {s['href'][:60]}")
                if res['cards']:
                    print(f"  Card selector: {res['cards']}")
            except PWT:
                print("  TIMEOUT")
            except Exception as e:
                print(f"  ERRORE: {e}")

        # Ora cerca regioni nel DOM dopo caricamento Angular
        print("\n=== SELETTORI REGIONE/PROVINCIA nel DOM ===")
        try:
            await page.goto("https://www.inpa.gov.it/bandi-e-avvisi/", timeout=35000, wait_until="domcontentloaded")
            await page.wait_for_timeout(6000)
            
            js_select = """
            () => {
                const res = {};
                document.querySelectorAll('select, ng-select, mat-select').forEach(el => {
                    const name = el.name || el.id || el.getAttribute('formcontrolname') || 'unknown';
                    const opts = [...el.querySelectorAll('option')].map(o => ({val: o.value, text: o.innerText.trim()}));
                    if (opts.length > 1) res[name] = opts.slice(0, 30);
                });
                // Cerca anche input con placeholder geografici
                const inputs = [...document.querySelectorAll('input')].map(i => ({
                    name: i.name, id: i.id, ph: i.placeholder, type: i.type
                })).filter(i => i.ph || i.name);
                return {selects: res, inputs};
            }
            """
            dom_info = await page.evaluate(js_select)
            print("SELECTS trovati:")
            for sel_name, opts in dom_info.get('selects', {}).items():
                if opts:
                    print(f"  [{sel_name}]")
                    for o in opts[:20]:
                        if o['val'] and o['text']:
                            print(f"    value={o['val']!r:20}  {o['text']}")
            print("\nINPUTS trovati:", dom_info.get('inputs', []))
        except Exception as e:
            print(f"ERRORE: {e}")

        await ctx.close()
        await browser.close()

asyncio.run(test_inpa())
