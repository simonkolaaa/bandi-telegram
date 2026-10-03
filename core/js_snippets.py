JS_COLLECT_LINKS = r"""
() => {
    const results = [];
    const seen = new Set();
    document.querySelectorAll('a').forEach(a => {
        const text = (a.innerText || a.textContent || '').trim();
        const href = a.href || '';
        if (text.length > 4 && href && !seen.has(href)) {
            seen.add(href);
            let dateStr = '';
            const timeEl = a.querySelector('time') || a.closest('article, li, div, td')?.querySelector('time');
            if (timeEl) {
                dateStr = timeEl.getAttribute('datetime') || timeEl.innerText || '';
            }
            if (!dateStr) {
                const parent = a.closest('article, li, div, tr, td') || a.parentElement;
                const parentText = parent ? (parent.innerText || parent.textContent || '') : '';
                const m = parentText.match(/(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\.?\s+\d{4})/i);
                if (m) dateStr = m[0];
            }
            results.push({ text, href, dateStr });
        }
    });
    return results;
}
"""

JS_COLLECT_CARDS = """
() => {
    const results = [];
    const seen = new Set();
    const selectors = ['article', '.card', '.concorso', '.bando', '.news-item', '[class*="result"]', '[class*="item"]', '[class*="entry"]'];
    selectors.forEach(sel => {
        document.querySelectorAll(sel).forEach(el => {
            const text = (el.innerText || el.textContent || '').trim();
            const link = el.querySelector('a');
            const href = link ? link.href : '';
            if (text.length > 10 && !seen.has(text.slice(0, 80))) {
                seen.add(text.slice(0, 80));
                results.push({ text: text.slice(0, 300), href });
            }
        });
    });
    return results;
}"""

JS_INPA_CARDS = """
() => {
    const results = [];
    const seen = new Set();
    const selectors = ['app-card-concorso', 'app-concorso-card', 'mat-card', '.card-concorso', '.concorso-card', '.opportunity-card', '[class*="concorso"]', '[class*="bando"]', '[class*="card"]', 'article', 'li.risultato', 'li.bando'];
    selectors.forEach(sel => {
        try {
            document.querySelectorAll(sel).forEach(el => {
                const text = (el.innerText || el.textContent || '').trim();
                const link = el.querySelector('a[href]');
                const href = link ? link.href : '';
                const key  = (href || text).slice(0, 100);
                if (text.length > 15 && !seen.has(key)) {
                    seen.add(key);
                    results.push({ text: text.slice(0, 400), href });
                }
            });
        } catch(e) {}
    });
    return results;
}
"""

JS_COLLECT_INTERNAL = """
() => {
    const relevant = ['albo', 'bandi', 'concorsi', 'trasparente', 'avvisi', 'notizie'];
    const results = [];
    const seen = new Set();
    document.querySelectorAll('a').forEach(a => {
        const text = (a.innerText || a.textContent || '').trim().toLowerCase();
        const href = a.href || '';
        if (!seen.has(href) && relevant.some(kw => text.includes(kw) || href.toLowerCase().includes(kw))) {
            seen.add(href);
            results.push({ text: a.innerText.trim(), href });
        }
    });
    return results;
}
"""
