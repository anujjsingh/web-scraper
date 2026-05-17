"""
Playwright-based scraper that handles static and dynamic pages.
Strategies (tried in order): table → repeated-elements → raw-text.
Pagination: follows rel=next / aria-label=next / text-next links, up to max_pages.
"""

import asyncio
import re
from typing import Callable, Optional
from urllib.parse import urljoin, urlparse, parse_qs, urlencode, urlunparse

from playwright.async_api import async_playwright, Page, BrowserContext

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# JS run inside the browser to extract structured data from the current page
EXTRACT_JS = """
() => {
  function clean(t) { return (t || '').replace(/\\s+/g, ' ').trim(); }

  // ── Strategy 1: tables ──────────────────────────────────────────────────
  const tables = [...document.querySelectorAll('table')];
  if (tables.length) {
    const rows = [];
    for (const table of tables) {
      const headers = [];
      const hCells = table.querySelectorAll('thead th, thead td');
      if (hCells.length) {
        hCells.forEach(h => headers.push(clean(h.innerText) || `col_${headers.length+1}`));
      } else {
        const firstRow = table.querySelector('tr');
        if (firstRow) firstRow.querySelectorAll('th,td').forEach(h => headers.push(clean(h.innerText) || `col_${headers.length+1}`));
      }

      const bodyRows = table.querySelectorAll('tbody tr, tr');
      bodyRows.forEach((tr, ri) => {
        if (ri === 0 && !table.querySelector('tbody')) return; // skip header row
        const cells = tr.querySelectorAll('td, th');
        if (!cells.length) return;
        const obj = {};
        cells.forEach((td, i) => {
          const key = headers[i] || `col_${i+1}`;
          obj[key] = clean(td.innerText);
        });
        if (Object.values(obj).some(v => v.length > 0)) rows.push(obj);
      });
    }
    if (rows.length) return { strategy: 'table', rows };
  }

  // ── Strategy 2: repeated structural elements ────────────────────────────
  const CARD_SELECTORS = [
    'article',
    '[class*="product"]',
    '[class*="listing"]',
    '[class*="result"]',
    '[class*="card"]:not(nav *)',
    '[class*="item"]:not(nav *):not(header *):not(footer *)',
    'ul > li:not(nav li):not(header li):not(footer li)',
    'ol > li:not(nav li)',
  ];
  for (const sel of CARD_SELECTORS) {
    try {
      const els = [...document.querySelectorAll(sel)].filter(
        el => el.innerText.trim().length > 15 &&
              !el.closest('nav') && !el.closest('header') && !el.closest('footer')
      );
      if (els.length >= 3) {
        const rows = els.map((el, i) => {
          const obj = { index: String(i + 1) };
          // Try to find sub-fields by common class names
          const title = el.querySelector('[class*="title"],[class*="name"],[class*="heading"],h1,h2,h3,h4,h5');
          if (title) obj.title = clean(title.innerText);
          const desc = el.querySelector('[class*="desc"],[class*="summary"],[class*="body"],[class*="text"],p');
          if (desc) obj.description = clean(desc.innerText).substring(0, 300);
          const price = el.querySelector('[class*="price"],[class*="cost"],[class*="amount"]');
          if (price) obj.price = clean(price.innerText);
          const date = el.querySelector('[class*="date"],[class*="time"],time');
          if (date) obj.date = clean(date.innerText || date.getAttribute('datetime') || '');
          const link = el.querySelector('a[href]');
          if (link) obj.link = link.href;
          // Fallback: full text
          if (Object.keys(obj).length <= 1) obj.content = clean(el.innerText).substring(0, 500);
          return obj;
        }).filter(o => Object.keys(o).length > 1);
        if (rows.length >= 3) return { strategy: 'elements:' + sel, rows };
      }
    } catch(e) {}
  }

  // ── Strategy 3: raw text blocks ─────────────────────────────────────────
  const seen = new Set();
  const rows = [];
  document.querySelectorAll('p, h1, h2, h3, h4, li, dt, dd, blockquote').forEach((el, i) => {
    if (el.closest('nav') || el.closest('footer') || el.closest('header')) return;
    const text = clean(el.innerText);
    if (text.length > 20 && !seen.has(text)) {
      seen.add(text);
      rows.push({ index: String(rows.length + 1), tag: el.tagName.toLowerCase(), content: text.substring(0, 800) });
    }
  });
  return { strategy: 'raw_text', rows };
}
"""

NEXT_PAGE_JS = """
(currentUrl) => {
  // rel=next
  const relNext = document.querySelector('link[rel="next"], a[rel="next"]');
  if (relNext) return relNext.href || relNext.getAttribute('href');

  // aria-label next
  const ariaNext = document.querySelector('[aria-label="Next"], [aria-label="next page"], [aria-label="Next page"]');
  if (ariaNext && ariaNext.tagName === 'A' && ariaNext.href) return ariaNext.href;

  // text-based next links (anchors only)
  const nextPattern = /^(next|›|»|→|>|next page|load more)$/i;
  const allLinks = [...document.querySelectorAll('a[href]')];
  for (const a of allLinks) {
    if (a.closest('nav') || a.closest('[class*="paginat"]') || a.closest('[class*="page"]') || true) {
      const txt = (a.innerText || a.getAttribute('aria-label') || '').trim();
      if (nextPattern.test(txt) && a.href && !a.href.startsWith('javascript')) {
        return a.href;
      }
    }
  }

  // numbered pagination: find active page number, return next numbered link
  const activeSelectors = [
    '.active a', '[aria-current="page"]', '.current', '[class*="active"]'
  ];
  for (const sel of activeSelectors) {
    try {
      const active = document.querySelector(sel);
      if (active) {
        const num = parseInt(active.innerText.trim(), 10);
        if (!isNaN(num)) {
          const nextNum = num + 1;
          const nextLink = [...document.querySelectorAll('a[href]')]
            .find(a => a.innerText.trim() === String(nextNum));
          if (nextLink) return nextLink.href;
        }
      }
    } catch(e) {}
  }

  return null;
}
"""


async def scrape(
    url: str,
    max_pages: int = 20,
    wait_ms: int = 2000,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> list[dict]:
    """
    Returns a list of row dicts: {page_num, row_index, data: {...}}.
    """
    all_rows: list[dict] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",  # avoids /dev/shm exhaustion in containers
                "--disable-gpu",
            ],
        )
        ctx: BrowserContext = await browser.new_context(
            user_agent=UA,
            viewport={"width": 1440, "height": 900},
            ignore_https_errors=True,
        )
        # Block unnecessary resources to speed up scraping
        await ctx.route(
            "**/*.{png,jpg,jpeg,gif,svg,webp,woff,woff2,ttf,otf}",
            lambda r: r.abort(),
        )

        page: Page = await ctx.new_page()
        current_url = url
        visited: set[str] = set()
        page_num = 0

        while current_url and page_num < max_pages:
            norm = _norm_url(current_url)
            if norm in visited:
                break
            visited.add(norm)
            page_num += 1

            try:
                await page.goto(current_url, wait_until="networkidle", timeout=30_000)
            except Exception:
                # Fallback: just wait for DOM
                try:
                    await page.goto(current_url, wait_until="domcontentloaded", timeout=20_000)
                except Exception as e:
                    raise RuntimeError(f"Failed to load {current_url}: {e}")

            # Extra wait for JS-heavy pages
            await asyncio.sleep(wait_ms / 1000)

            result = await page.evaluate(EXTRACT_JS)
            raw_rows: list[dict] = result.get("rows", [])

            for i, row in enumerate(raw_rows):
                all_rows.append({"page_num": page_num, "row_index": i + 1, "data": row})

            if progress_cb:
                progress_cb(page_num, len(all_rows))

            # Find next page
            next_url = await page.evaluate(NEXT_PAGE_JS, current_url)
            if next_url:
                next_url = urljoin(current_url, next_url)
                if _norm_url(next_url) == norm:
                    break
                current_url = next_url
            else:
                break

        await browser.close()

    return all_rows


def _norm_url(url: str) -> str:
    p = urlparse(url)
    return p.scheme + "://" + p.netloc + p.path + ("?" + p.query if p.query else "")
