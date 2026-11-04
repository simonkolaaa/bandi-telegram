JS_COLLECT_LINKS = r"""
() => {
    const results = [];
    const seen = new Set();
    const dateRe = /(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\.?\s+\d{4})/i;

    // 1. NuvolaPA / Italsoft Bandi cards (.italsoft-alert)
    document.querySelectorAll('.italsoft-alert').forEach(box => {
        const h2 = box.querySelector('h2, h3');
        if (!h2) return;
        const title = (h2.innerText || h2.textContent || '').trim();
        const linkEl = box.querySelector('a[href*="vediAllegato"], a[href^="http"]');
        const href = linkEl ? linkEl.href : window.location.href;
        const boxText = (box.innerText || '').trim();
        const m = boxText.match(/dal\s+(\d{1,2}\/\d{1,2}\/\d{4})/i) || boxText.match(dateRe);
        const dateStr = m ? m[1] || m[0] : '';
        const key = title.slice(0, 120);
        if (title.length > 10 && !seen.has(key)) {
            seen.add(key);
            results.push({ text: title, href, dateStr, content: boxText.slice(0, 350) });
        }
    });

    // 2. NuvolaPA / Albo Pretorio table rows (tr)
    document.querySelectorAll('table tr').forEach(tr => {
        const tds = tr.querySelectorAll('td');
        if (tds.length >= 5) {
            const rowText = (tr.innerText || '').replace(/\s+/g, ' ').trim();
            const m = rowText.match(dateRe);
            const dateStr = m ? m[0] : '';
            const linkEl = tr.querySelector('a[href]');
            const href = linkEl ? linkEl.href : window.location.href;
            if (rowText.length > 25 && !rowText.startsWith('N. Reg') && !seen.has(rowText.slice(0, 120))) {
                seen.add(rowText.slice(0, 120));
                results.push({ text: rowText.slice(0, 260), href, dateStr, content: '' });
            }
        }
    });

    // 3. Articoli / blocchi notizia standard (stile school-feed-monitor) e link in main/article
    const hasItalsoftCards = document.querySelectorAll('.italsoft-alert').length > 0;
    document.querySelectorAll('a[href]').forEach(a => {
        // Ignora link dentro nav, header, footer o dentro card NuvolaPA già estratte al punto 1
        if (a.closest('nav, header, footer, #footer-widget, #social-nav-footer, .menu-item, .italsoft-alert')) return;
        if (hasItalsoftCards && a.href.includes('event=vediAllegato')) return;
        const href = a.href || '';
        if (!href || href.startsWith('javascript:') || href.startsWith('mailto:') || href.includes('facebook.com/sharer')) return;
        // Ignora ancore interne di layout
        if (href.includes('#')) {
            const frag = href.split('#')[1] || '';
            if (['', 'content', 'main-container', 'main-nav', 'footer', 'footer-widget', 'menuconcorsi'].includes(frag)) return;
        }
        const text = (a.innerText || a.textContent || '').replace(/\s+/g, ' ').trim();
        if (text.length <= 8 || seen.has(href)) return;
        seen.add(href);

        let dateStr = '';
        const container = a.closest('article, li, .card, .news-item, tr, td, div');
        const timeEl = a.querySelector('time') || container?.querySelector('time, [class*="date"], [class*="data"]');
        if (timeEl) {
            dateStr = timeEl.getAttribute('datetime') || timeEl.innerText || '';
        }
        if (!dateStr && container) {
            const parentText = (container.innerText || container.textContent || '');
            const m = parentText.match(dateRe);
            if (m) dateStr = m[0];
        }
        results.push({ text, href, dateStr, content: '' });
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
            if (el.closest('nav, header, footer')) return;
            const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
            const link = el.querySelector('a[href]');
            const href = link ? link.href : '';
            if (text.length > 15 && !seen.has(text.slice(0, 80))) {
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
    document.querySelectorAll('#dro-results > div, app-card-concorso, mat-card, .bando-title').forEach(el => {
        const card = el.classList.contains('bando-title') ? el.parentElement : el;
        if (!card) return;
        const titleEl = card.querySelector('.bando-title a, a[href*="dettaglio-bando"]') || card.querySelector('a[href]');
        const title = (titleEl ? titleEl.innerText : card.innerText || '').replace(/\\s+/g, ' ').trim();
        const href = titleEl ? titleEl.href : '';
        const fullText = (card.innerText || '').trim();
        const key = (href || title).slice(0, 120);
        if (title.length > 12 && !seen.has(key)) {
            seen.add(key);
            results.push({ text: title.slice(0, 350), href, content: fullText.slice(0, 500) });
        }
    });
    return results;
}
"""

JS_COLLECT_INTERNAL = """
() => {
    const relevant = ['albo', 'bandi', 'concorsi', 'trasparente', 'avvisi'];
    const results = [];
    const seen = new Set();
    const curBase = window.location.href.split('#')[0];
    document.querySelectorAll('a[href]').forEach(a => {
        if (a.closest('footer, #social-nav-footer')) return;
        const text = (a.innerText || a.textContent || '').trim().toLowerCase();
        const href = (a.href || '').split('#')[0];
        if (!href || href === curBase || href.includes('/en-us/') || href.startsWith('mailto:') || href.startsWith('javascript:')) return;
        if (!seen.has(href) && relevant.some(kw => text.includes(kw) || href.toLowerCase().includes(kw))) {
            seen.add(href);
            results.push({ text: a.innerText.trim(), href });
        }
    });
    return results;
}
"""
