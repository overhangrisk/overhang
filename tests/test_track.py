from datetime import date

from overhang import db
from overhang.models import LEVEL_ORDER
from overhang.track import build


def test_periods_and_changes(tmp_path):
    con = db.connect(tmp_path / "t.db")
    seq = [(date(2026, 12, 2), "MEDIUM", 1.0), (date(2026, 12, 3), "MEDIUM", 1.1), (date(2026, 12, 4), "HIGH", 1.2),
           (date(2026, 12, 5), "HIGH", 0.9)]
    for d, l, p in seq:
        db.save(con, d, "X", "level_overall", LEVEL_ORDER[l], "robot")
        db.save(con, d, "X", "price", p, "DefiLlama")
    tr = build(con, [{"symbol": "X", "name": "X", "overall": "HIGH", "card_no": "#9", "card_published": "2026-12-03"}],
               date(2026, 12, 5))
    t = tr["tokens"][0]
    assert [p["level"] for p in t["periods"]] == ["MEDIUM", "HIGH"]
    assert round(t["periods"][0]["price_change_pct"]) == 20 and round(t["periods"][1]["price_change_pct"]) == -25
    assert t["card"]["level"] == "MEDIUM" and round(t["card"]["price_change_pct"]) == -18
    assert t["days_tracked"] == 4
