#!/usr/bin/env python3
"""Fast page-fit check for a single-page saga.

Uploads the saga to an anonymous Homebrewery brew, renders headless,
and inspects the rendered DOM. Reports:

  - page count (must be 1)
  - gap between last body-paragraph bottom and page bottom

A body paragraph is any `<p>` whose text contains at least 40 characters
(filters out footer/pageNumber stubs).

Exit 0 = fits one page with >=15px gap below last line.
Exit 1 = content spans multiple pages.
Exit 2 = fits one page but gap is too small (TIGHT).

Usage:

    python3 .claude/skills/saga/check_pagefit.py sessions/session-58/saga-58.md
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from render_pdf import HOMEBREWERY_BASE, extract_title, hb_create, hb_delete
from playwright.sync_api import sync_playwright

MIN_GAP_PX = 15
MIN_PARA_CHARS = 40

INSPECT = f"""
() => {{
    const pages = Array.from(document.querySelectorAll('.page'));
    const result = {{ pageCount: pages.length, pageInfo: [] }};
    pages.forEach((pg, i) => {{
        const pr = pg.getBoundingClientRect();
        const paras = Array.from(pg.querySelectorAll('p'));
        let maxBottom = pr.top;
        let lastP = null;
        paras.forEach(p => {{
            const txt = p.textContent.replace(/\\s+/g, ' ').trim();
            if (txt.length < {MIN_PARA_CHARS}) return;
            const r = p.getBoundingClientRect();
            if (r.width > 0 && r.height > 0 && r.bottom > maxBottom) {{
                maxBottom = r.bottom;
                lastP = p;
            }}
        }});
        result.pageInfo.push({{
            idx: i,
            pageBottom: Math.round(pr.bottom),
            contentBottom: Math.round(maxBottom),
            gap: Math.round(pr.bottom - maxBottom),
            lastParaSnippet: lastP ? lastP.textContent.slice(-80) : null,
        }});
    }});
    return result;
}}
"""


def main(path: str) -> int:
    src = Path(path)
    text = src.read_text(encoding="utf-8")
    title = extract_title(text, fallback=src.stem)
    share_id, edit_id = hb_create(title, text)
    try:
        url = f"{HOMEBREWERY_BASE}/share/{share_id}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(url, wait_until="load", timeout=60_000)
                page.wait_for_selector("iframe#BrewRenderer", timeout=30_000)
                frame = next(f for f in page.frames if f.name == "BrewRenderer")
                frame.wait_for_selector(".page", timeout=30_000)
                frame.evaluate(
                    "document.querySelectorAll('img[loading=\"lazy\"]')"
                    ".forEach(i => i.loading = 'eager')"
                )
                page.wait_for_timeout(2500)
                page.evaluate("""
                    () => {
                        const frame = document.getElementById('BrewRenderer');
                        const src = frame.contentDocument;
                        document.head.innerHTML = src.head.innerHTML;
                        document.body.innerHTML = src.body.innerHTML;
                    }
                """)
                page.wait_for_selector(".page", timeout=30_000)
                page.evaluate("document.fonts.ready")
                page.wait_for_timeout(2500)
                page.emulate_media(media="print")
                data = page.evaluate(INSPECT)
                print(f"Page count: {data['pageCount']}")
                for p in data["pageInfo"]:
                    print(
                        f"  Page {p['idx']+1}: last-para-bottom={p['contentBottom']}, "
                        f"page-bottom={p['pageBottom']}, gap={p['gap']}px"
                    )
                    if p["lastParaSnippet"]:
                        print(f"  Last para ends: ...{p['lastParaSnippet']!r}")
                if data["pageCount"] > 1:
                    print("OVERFLOW: content spans multiple pages")
                    return 1
                gap = data["pageInfo"][0]["gap"]
                if gap < MIN_GAP_PX:
                    print(f"TIGHT: gap of {gap}px too small (need >={MIN_GAP_PX})")
                    return 2
                print(f"OK: fits one page with {gap}px gap")
                return 0
            finally:
                browser.close()
    finally:
        hb_delete(edit_id)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: check_pagefit.py <saga-NN.md>", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
