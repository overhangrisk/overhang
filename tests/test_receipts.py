from datetime import date

from overhang import db, receipts


def test_record_and_build(tmp_path):
    con = db.connect(tmp_path / "t.db")
    evs = [{"kind": "cliff", "date": "2026-12-05", "symbol": "X", "amount": 100, "pct_circ": 2.0, "group": "insiders"},
           {"kind": "cliff", "date": "2026-12-05", "symbol": "X", "amount": 50, "pct_circ": 1.0, "group": "community"},
           {"kind": "linear", "date": None, "symbol": "Y", "amount": 999},
           {"kind": "cliff", "date": "2026-12-20", "symbol": "Z", "amount": 10, "pct_circ": None, "group": "community"}]
    assert receipts.record(con, evs) == 2
    for d, p in [(date(2026, 12, 4), 1.0), (date(2026, 12, 8), 0.8), (date(2026, 12, 12), 0.7)]:
        db.save(con, d, "X", "price", p, "t")
    alerts = [{"id": "a", "symbol": "X", "kind": "exchange_deposit", "date": "2026-12-06"},
              {"id": "b", "symbol": "X", "kind": "rating_change", "date": "2026-12-06"},
              {"id": "c", "symbol": "X", "kind": "team_move", "date": "2026-11-20"}]
    r = receipts.build(con, date(2026, 12, 9), alerts, {"X": "Xcoin"})
    assert len(r) == 1  # Z ainda não passou
    x = r[0]
    assert x["amount"] == 150 and x["pct_circ"] == 3.0 and x["insider"] is True
    assert x["price_before"] == 1.0 and x["price_after"] == 0.8 and x["after_days"] == 4 and not x["complete"]
    assert round(x["price_change_pct"]) == -20 and x["team_moves"] == 1
    r2 = receipts.build(con, date(2026, 12, 20), alerts)
    assert r2[0]["complete"] and r2[0]["price_after"] == 0.7
