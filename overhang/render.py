"""Renderiza as artes 1080x1350 com Playwright a partir dos templates HTML."""
from __future__ import annotations

import json
from pathlib import Path

from .config import ROOT

TEMPLATES = ROOT / "templates"


def _render(template: str, var: str, data: dict, out_png: Path, check_rows_selector: str | None) -> list[str]:
    from playwright.sync_api import sync_playwright

    issues: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1080, "height": 1350})
        pg.add_init_script(f"window.{var} = {json.dumps(data)};")
        pg.goto((TEMPLATES / template).as_uri())
        pg.wait_for_timeout(300)
        if check_rows_selector:
            # texto da linha não pode passar de 3 linhas nem estourar a caixa
            res = pg.evaluate(
                """(sel) => [...document.querySelectorAll(sel)].map((el,i) => {
                    const lh = parseFloat(getComputedStyle(el).lineHeight);
                    const row = el.closest('.row');
                    return {i, lines: Math.round(el.scrollHeight / lh), overflow: row.scrollHeight > row.clientHeight + 1};
                })""",
                check_rows_selector,
            )
            for r in res:
                if r["lines"] > 3 or r["overflow"]:
                    issues.append(f"linha {r['i'] + 1}: texto longo demais ({r['lines']} linhas)")
        out_png.parent.mkdir(parents=True, exist_ok=True)
        pg.locator("#card").screenshot(path=str(out_png))
        b.close()
    return issues


def render_card(card_data: dict, out_png: Path) -> list[str]:
    return _render("card.html", "__CARD__", card_data, out_png, ".row .txt")


def render_watch(watch_data: dict, out_png: Path) -> list[str]:
    return _render("unlocks.html", "__WATCH__", watch_data, out_png, ".row .det")
