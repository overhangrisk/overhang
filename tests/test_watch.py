import json
from datetime import datetime, timezone

from overhang import watch

NOW = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)


def _t(dir_, to, amt, hours_ago, sig):
    ts = NOW.replace(hour=15 - hours_ago).isoformat()
    return {"dir": dir_, "to": to, "amount": amt, "time": ts, "signature": sig}


def test_exchange_deposit_and_large_move():
    items = [_t("out", "EXCH1", 1_000_000, 1, "a"),       # corretora
             _t("out", "Unknown1111222233334444", 500_000, 2, "b"),  # 0.25% de 200M: grande
             _t("out", "Unknown5555", 10_000, 2, "c"),     # pequeno: ignora
             _t("in", None, 9_000_000, 1, "d"),            # entrada: ignora
             _t("out", "EXCH1", 5_000, 10, "e")]           # fora da janela de 6h
    al = watch.classify_transfers("WET", items, {"exch1": "Binance"}, 200_000_000, "Team wallet X", NOW)
    kinds = [a["kind"] for a in al]
    assert kinds == ["exchange_deposit", "team_move"]
    assert "Binance" in al[0]["message"] and "not a confirmed sale" in al[0]["message"]
    assert "0.25% of circulating" in al[1]["message"] and "Unkn…4444" in al[1]["message"]


def test_no_circulating_means_no_large_move_guess():
    items = [_t("out", "Somewhere", 10**9, 1, "x")]
    assert watch.classify_transfers("X", items, {}, None, "w", NOW) == []


def test_loan_levels_cross_once():
    al, gap = watch.loan_alerts("WLFI", 0.0105, 0.0086, "Loan.", "Src", None, NOW)
    assert len(al) == 1 and "within 25%" in al[0]["message"] and round(gap) == 22
    al2, gap2 = watch.loan_alerts("WLFI", 0.0104, 0.0086, "Loan.", "Src", gap, NOW)
    assert al2 == []
    al3, _ = watch.loan_alerts("WLFI", 0.0090, 0.0086, "Loan.", "Src", gap2, NOW)
    assert "within 10%" in al3[0]["message"]
    al4, _ = watch.loan_alerts("WLFI", 0.0080, 0.0086, "Loan.", "Src", 4.6, NOW)
    assert "at or below" in al4[0]["message"]


def test_save_live_dedupes_and_merge(tmp_path):
    live, daily = tmp_path / "live.json", tmp_path / "daily.json"
    a = {"id": "live:X:dep:1", "date": "2026-12-04", "time": "2026-12-04T14:00:00+00:00", "symbol": "X",
         "kind": "exchange_deposit", "message": "m"}
    assert watch.save_live([a], live) == [a]
    assert watch.save_live([a], live) == []
    daily.write_text(json.dumps([
        {"id": "d1", "date": "2026-12-04", "symbol": "X", "kind": "exchange_deposit", "message": "dup"},
        {"id": "d2", "date": "2026-12-04", "symbol": "X", "kind": "rating_change", "message": "keep"}]))
    m = watch.merged(daily, live)
    assert [x["id"] for x in m] == ["live:X:dep:1", "d2"]


def test_pool_alert_on_drop_only():
    from datetime import datetime, timezone
    from overhang.watch import pool_alert
    now = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    assert pool_alert("WET", "Labs pool", "AsEVCx4K", None, 250e6, 230e6, now) == []
    assert pool_alert("WET", "Labs pool", "AsEVCx4K", 250e6, 250e6, 230e6, now) == []
    al = pool_alert("WET", "Labs pool", "AsEVCx4K", 250e6, 200e6, 230e6, now)
    assert len(al) == 1 and al[0]["kind"] == "vesting_release"
    assert "released 50" in al[0]["message"] and "21.7% of circulating" in al[0]["message"]
