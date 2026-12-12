from datetime import date, datetime, timezone

from overhang.calendar import _defillama_events, _group
from overhang.models import TokenConfig


def ts(d):
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()


class FakeHttp:
    def get(self, url, **kw):
        days = [date(2026, 12, d) for d in range(1, 32)]
        linear = [{"timestamp": ts(d), "unlocked": i * 10.0} for i, d in enumerate(days)]
        cliff = [{"timestamp": ts(date(2026, 12, 1)), "unlocked": 0.0},
                 {"timestamp": ts(date(2026, 12, 10)), "unlocked": 0.0},
                 {"timestamp": ts(date(2026, 12, 11)), "unlocked": 500.0}]
        return {"categories": {"insiders": ["Team"], "privateSale": ["Investors"], "noncirculating": ["Ecosystem"]},
                "documentedData": {"data": [{"label": "Team", "data": cliff},
                                            {"label": "Ecosystem", "data": linear}]}}


def test_cliff_and_linear_split():
    tok = TokenConfig(symbol="X", name="X", chain="solana", defillama_slug="x")
    evs = _defillama_events(FakeHttp(), tok, date(2026, 12, 2), 60)
    cliffs = [e for e in evs if e["kind"] == "cliff"]
    lin = [e for e in evs if e["kind"] == "linear"]
    assert cliffs == [{"date": "2026-12-10", "kind": "cliff", "amount": 500.0, "recipients": ["Team"],
                       "group": "INSIDERS", "source": "DefiLlama"}]
    assert lin and lin[0]["group"] == "COMMUNITY" and lin[0]["amount"] > 0


def test_labels_filter_and_group():
    tok = TokenConfig(symbol="X", name="X", chain="solana", defillama_slug="x", defillama_labels=["Ecosystem"])
    evs = _defillama_events(FakeHttp(), tok, date(2026, 12, 2), 60)
    assert all(e["kind"] == "linear" for e in evs)
    assert _group(["Team", "Community"]) == "MIXED"


def test_snap_day_to_official_day():
    from overhang.calendar import _snap_day
    assert _snap_day(date(2027, 1, 19), 20) == date(2027, 1, 20)
    assert _snap_day(date(2026, 12, 20), 20) == date(2026, 12, 20)
    assert _snap_day(date(2027, 2, 27), 30) == date(2027, 2, 28)
    assert _snap_day(date(2027, 3, 1), 30) == date(2027, 2, 28)
    assert _snap_day(date(2027, 1, 10), 20) == date(2027, 1, 10)
    assert _snap_day(date(2027, 1, 19), None) == date(2027, 1, 19)


def test_unlock_window_moves_cliff_to_end():
    from overhang.models import UnlockWindow
    tok = TokenConfig(symbol="X", name="X", chain="solana", defillama_slug="x",
                      unlock_window=UnlockWindow(from_date=date(2026, 12, 9), to_date=date(2026, 12, 12),
                                                 note="Dec 9 to 12, date unconfirmed", source="test"))
    evs = _defillama_events(FakeHttp(), tok, date(2026, 12, 2), 60)
    c = [e for e in evs if e["kind"] == "cliff"]
    assert c[0]["date"] == "2026-12-12" and c[0]["date_note"] == "Dec 9 to 12, date unconfirmed"
    # depois do início da janela, o evento continua aparecendo
    evs2 = _defillama_events(FakeHttp(), tok, date(2026, 12, 11), 60)
    assert [e["date"] for e in evs2 if e["kind"] == "cliff"] == ["2026-12-12"]
