from datetime import date
from overhang.models import SignalResult, TokenConfig, Wallet


def test_wallet_source_short_and_coverage_fields():
    t = TokenConfig(symbol="X", name="X", chain="ethereum", wallet_coverage="partial",
                    buyback_note="Buybacks stay off.",
                    team_wallets=[Wallet(address="0x1", label="a", attribution_source="long", source_short="Arkham")])
    assert t.wallet_coverage == "partial" and t.team_wallets[0].source_short == "Arkham"
    s = SignalResult(key="treasury", name="n", level="LOW", headline="1", text="t", sources=["onchain"])
    s.text += " more"
    assert s.text == "t more"


def test_empty_tracked_wallets_are_unknown():
    from overhang.signals import rules
    r = rules.treasury("WET", [], wallets_configured=3, holdings_now=0.0, holdings_30d_ago=0.0,
                       exchange_outflow_30d=0.0, circulating=230e6, large_transfer_pct=0.5,
                       large_holdings_pct=10, holdings_unlocked=False, today=date(2026, 12, 2), data_errors=[])
    assert r.level == "UNKNOWN"
