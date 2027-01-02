from datetime import date

from overhang import v2
from overhang.models import BuybackMonth, TokenConfig


def tok(**kw):
    base = dict(symbol="TST", name="Test", chain="solana")
    base.update(kw)
    return TokenConfig(**base)


def test_days_to_absorb_uses_insider_items_only():
    up = {"amount": 300.0, "items": [
        {"amount": 100.0, "recipients": ["Team"], "type": "cliff"},
        {"amount": 50.0, "recipients": ["Team", "Ecosystem"], "type": "cliff"},
        {"amount": 150.0, "recipients": ["Community"], "type": "cliff"}]}
    r = v2.compute(tok(), date(2026, 12, 3), up, price=2.0, circulating=10_000.0,
                   volume={"avg_usd": 400.0, "days": 30}, all_amount_30d=None)
    assert r["insider_tokens_30d"] == 100.0 and r["insider_tokens_30d_incl_mixed"] == 150.0
    assert r["days_to_absorb"] == 0.5          # 100 tokens / (400 USD / 2 USD)
    assert r["net_issuance_pct"] == 3.0        # 300 / 10 000
    assert r["notes"] == []


def test_defillama_items_count_as_insiders_and_all_amount_is_used():
    up = {"amount": 80.0, "items": [{"amount": 80.0, "recipients": ["Private Sale"], "type": "defillama"}]}
    r = v2.compute(tok(), date(2026, 12, 3), up, price=1.0, circulating=1_000.0,
                   volume={"avg_usd": 40.0, "days": 30}, all_amount_30d=200.0)
    assert r["days_to_absorb"] == 2.0
    assert r["net_issuance_pct"] == 20.0 and r["gross_basis"] == "all groups"


def test_buyback_from_last_closed_month_is_subtracted():
    t = tok(has_buyback=True, buybacks=[BuybackMonth(month="2026-10", usd=50.0, source="x"),
                                         BuybackMonth(month="2026-11", usd=100.0, source="x"),
                                         BuybackMonth(month="2026-12", usd=999.0, source="x")])
    up = {"amount": 300.0, "items": []}
    r = v2.compute(t, date(2026, 12, 3), up, price=2.0, circulating=1_000.0,
                   volume={"avg_usd": None, "days": 0, "note": "x"}, all_amount_30d=None)
    assert r["buyback_tokens_30d"] == 50.0      # 100 USD de novembro / 2 USD
    assert r["net_issuance_pct"] == 25.0        # (300 - 50) / 1000
    assert r["days_to_absorb"] is None and any("não medido" in n for n in r["notes"])


def test_missing_circulating_is_not_measured():
    r = v2.compute(tok(), date(2026, 12, 3), {"amount": 10.0, "items": []}, price=1.0, circulating=None,
                   volume={"avg_usd": 10.0, "days": 12}, all_amount_30d=None)
    assert r["net_issuance_pct"] is None
    assert any("12 dias" in n for n in r["notes"])
