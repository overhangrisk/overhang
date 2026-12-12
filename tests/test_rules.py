from datetime import date

import pytest

from overhang.models import ManualEvent
from overhang.signals import rules
from overhang.sources.unlocks import linear_amount, upcoming
from overhang.models import TokenConfig

T = date(2026, 12, 2)


def ev(kind, d=date(2026, 11, 20), **kw):
    return ManualEvent(date=d, kind=kind, text=kw.pop("text", "x"), source="test", **kw)


# ---------------- unlocks

def _up(amount, recurring=False, any12=True):
    return {"configured": True, "amount": amount, "items": [{"recipients": ["Team"]}], "sources": ["s"],
            "recurring": recurring, "schedule_end": "2028-01-01", "any_in_12m": any12}


@pytest.mark.parametrize("amount,rec,expected", [
    (5.0, False, "HIGH"),      # exatamente 5% -> HIGH
    (4.99, False, "MEDIUM"),
    (1.0, False, "MEDIUM"),    # exatamente 1% -> MEDIUM
    (0.99, False, "LOW"),
    (0.5, True, "MEDIUM"),     # recorrente mensal -> MEDIUM mesmo abaixo de 1%
])
def test_unlocks_bands(amount, rec, expected):
    r = rules.unlocks("X", _up(amount, rec), 100.0, "CoinGecko", T)
    assert r.level == expected


def test_unlocks_none_12m():
    assert rules.unlocks("X", _up(0, any12=False), 100.0, "c", T).level == "LOW"


def test_unlocks_unknown_without_circ_or_schedule():
    assert rules.unlocks("X", _up(3), None, None, T).level == "UNKNOWN"
    assert rules.unlocks("X", {"configured": False}, 100, "c", T).level == "UNKNOWN"


# ---------------- loans

def test_loans_bands():
    assert rules.loans("X", [ev("loan_liquidation_risk", amount_usd=31e6)], [], None, T).level == "HIGH"
    assert rules.loans("X", [], [{"label": "a", "debt_usd": 10, "health_factor": 0.99}], None, T).level == "HIGH"
    assert rules.loans("X", [], [{"label": "a", "debt_usd": 10, "health_factor": 1.5}], None, T).level == "MEDIUM"
    assert rules.loans("X", [ev("loan_exists")], [], None, T).level == "MEDIUM"
    assert rules.loans("X", [], [], None, T).level == "LOW"
    assert rules.loans("X", [], [], "rpc down", T).level == "UNKNOWN"


def test_loans_old_risk_event_ignored():
    old = ev("loan_liquidation_risk", d=date(2026, 10, 1))
    assert rules.loans("X", [old], [], None, T).level == "LOW"


# ---------------- treasury

def _tr(**kw):
    base = dict(wallets_configured=1, holdings_now=100.0, holdings_30d_ago=100.0, exchange_outflow_30d=0.0,
                circulating=1000.0, large_transfer_pct=0.5, large_holdings_pct=10, holdings_unlocked=False,
                today=T, data_errors=[])
    base.update(kw)
    return rules.treasury("X", kw.pop("manual", []), **{k: v for k, v in base.items() if k != "manual"})


def test_treasury_bands():
    assert rules.treasury("X", [ev("confirmed_sale", amount_usd=20e6)], **{k: v for k, v in dict(
        wallets_configured=1, holdings_now=1.0, holdings_30d_ago=1.0, exchange_outflow_30d=0.0, circulating=1000.0,
        large_transfer_pct=0.5, large_holdings_pct=10, holdings_unlocked=False, today=T, data_errors=[]).items()}).level == "HIGH"
    assert _tr(exchange_outflow_30d=5.0).level == "MEDIUM"        # 0,5% de 1000 = 5 -> grande
    assert _tr(exchange_outflow_30d=4.9).level == "LOW"
    assert _tr(holdings_30d_ago=106.0).level == "MEDIUM"          # saída de 6 tokens
    assert _tr(holdings_now=100.0, holdings_unlocked=True).level == "MEDIUM"  # 10% do circulante
    assert _tr(wallets_configured=0, holdings_now=None, holdings_30d_ago=None, exchange_outflow_30d=None).level == "UNKNOWN"
    assert _tr(holdings_30d_ago=None, exchange_outflow_30d=None).level == "UNKNOWN"


def test_exchange_deposit_is_never_high():
    r = rules.treasury("X", [ev("exchange_deposit", amount_tokens=8.4e6)], wallets_configured=0, holdings_now=None,
                       holdings_30d_ago=None, exchange_outflow_30d=None, circulating=None, large_transfer_pct=0.5,
                       large_holdings_pct=10, holdings_unlocked=False, today=T, data_errors=[])
    assert r.level == "MEDIUM"


# ---------------- stablecoin and buybacks

def _sb(**kw):
    base = dict(stable_symbol="USD1", stable_price=1.0, stable_supply_now=100.0, stable_supply_30d=100.0,
                manual=[], has_buyback=False, buybacks=[], today=T)
    base.update(kw)
    return rules.stable_buyback("X", **base)


def test_stable_bands():
    assert _sb(stable_price=0.979).level == "HIGH"        # 2,1% fora
    assert _sb(stable_price=0.98).level == "LOW"          # exatamente 2% -> não é HIGH
    assert _sb(stable_supply_now=74.9).level == "HIGH"    # queda > 25%
    assert _sb(stable_supply_now=75.0).level == "MEDIUM"  # exatamente 25% -> MEDIUM
    assert _sb(stable_supply_now=90.0).level == "MEDIUM"  # exatamente 10% -> MEDIUM
    assert _sb(stable_supply_now=90.1).level == "LOW"
    assert _sb(manual=[ev("depeg")]).level == "MEDIUM"
    assert _sb(stable_price=None).level == "UNKNOWN"


def test_buyback_bands():
    bb = lambda a, b: [{"month": "2026-10", "usd": a, "source": "s"}, {"month": "2026-11", "usd": b, "source": "s"}]
    assert _sb(stable_symbol=None, has_buyback=True, buybacks=bb(100, 69)).level == "MEDIUM"   # -31%
    assert _sb(stable_symbol=None, has_buyback=True, buybacks=bb(100, 70)).level == "LOW"      # exatamente -30%
    assert _sb(stable_symbol=None, has_buyback=True, buybacks=bb(100, 70)[1:]).level == "UNKNOWN"
    assert _sb(stable_symbol=None, has_buyback=False).level == "LOW"


# ---------------- vesting math

def test_linear_daily():
    assert linear_amount(date(2026, 1, 1), date(2026, 1, 11), 100, "daily", date(2026, 1, 1), date(2026, 1, 6)) == 50


def test_linear_monthly():
    amt = linear_amount(date(2026, 1, 15), date(2026, 5, 15), 400, "monthly", date(2026, 2, 1), date(2026, 3, 1))
    assert amt == 100


def test_upcoming_from_yaml():
    tok = TokenConfig(symbol="X", name="X", chain="solana", unlock_events=[
        {"date": "2026-12-12", "amount": 10, "recipients": ["Team"], "source": "s"}])
    up = upcoming(tok, T)
    assert up["amount"] == 10 and up["configured"] and up["any_in_12m"]


def test_overall_with_unknown():
    from overhang.models import worst
    assert worst(["LOW", "UNKNOWN", "LOW", "LOW"]) == "UNKNOWN"
    assert worst(["HIGH", "UNKNOWN", "LOW", "LOW"]) == "HIGH"
    assert worst(["LOW", "MEDIUM", "LOW", "LOW"]) == "MEDIUM"


def test_skeletons_skipped_in_daily_run():
    from overhang.config import load_tokens
    syms = {t.symbol for t in load_tokens()}
    assert {"WLFI", "PUMP", "TRUMP", "ENA"} <= syms and "BTW" not in syms and "SUI" not in syms


def test_solana_transfers_net_flow_and_completeness():
    import time
    from overhang.sources.solana import Solana

    now = int(time.time())
    owner, mint = "OWNER", "MINT"

    class Stub:
        def __init__(self, pages):
            self.pages = pages
        def get(self, url, params=None, **kw):
            return self.pages.pop(0) if self.pages else []

    txs = [
        {"timestamp": now - 86400, "signature": "a", "tokenTransfers": [
            {"mint": mint, "fromUserAccount": owner, "toUserAccount": "KRAKEN", "tokenAmount": 300}]},
        {"timestamp": now - 2 * 86400, "signature": "b", "tokenTransfers": [
            {"mint": mint, "fromUserAccount": "X", "toUserAccount": owner, "tokenAmount": 100},
            {"mint": "OTHER", "fromUserAccount": owner, "toUserAccount": "Y", "tokenAmount": 999}]},
        {"timestamp": now - 40 * 86400, "signature": "c", "tokenTransfers": [
            {"mint": mint, "fromUserAccount": owner, "toUserAccount": "Z", "tokenAmount": 5000}]},
    ]
    r = Solana(Stub([txs]), helius_key="k").transfers(owner, mint)
    assert r["complete"] is True
    assert sum(t["amount"] for t in r["items"] if t["dir"] == "out") == 300  # a de 40 dias fica de fora
    assert sum(t["amount"] for t in r["items"] if t["dir"] == "in") == 100
    full_page = [{"timestamp": now - 3600, "signature": str(i), "tokenTransfers": []} for i in range(100)]
    r2 = Solana(Stub([full_page] * 3), helius_key="k").transfers(owner, mint, max_pages=3)
    assert r2["complete"] is False
    assert Solana(Stub([]), helius_key="").transfers(owner, mint) is None


def test_defillama_unlocks_insiders_only():
    from datetime import datetime, timezone
    from overhang.sources.unlocks import from_defillama
    day = 86400
    t0 = datetime(2026, 12, 2, tzinfo=timezone.utc).timestamp()
    def series(steps):  # steps: {offset_days: cumulative}
        pts, v = [], 0.0
        for k in range(-5, 400):
            v = steps.get(k, v)
            pts.append({"timestamp": t0 + k * day, "unlocked": v})
        return pts
    data = {"categories": {"insiders": ["Team"], "privateSale": ["Investors"], "airdrop": ["Airdrop"]},
            "gecko_id": "abc",
            "documentedData": {"data": [
                {"label": "Team", "data": series({0: 100, 10: 150, 40: 200, 70: 250, 100: 300})},
                {"label": "Investors", "data": series({0: 50, 20: 80})},
                {"label": "Airdrop", "data": series({0: 0, 5: 999})}]}}
    class H:
        def get(self, url, **kw):
            assert url.endswith("/abc")
            return data
    r = from_defillama(H(), "abc", date(2026, 12, 2))
    assert r["amount"] == 80            # Team +50 e Investors +30 em 30 dias; Airdrop fica de fora
    assert r["recurring"] and r["any_in_12m"] and r["gecko_id"] == "abc"
    only_team = from_defillama(H(), "abc", date(2026, 12, 2), labels=["Team"])
    assert only_team["amount"] == 50
