"""As 4 regras da metodologia (overhangrisk.com/method), como funções puras.

Cada função recebe dados já coletados e devolve um SignalResult. Nenhuma faz chamada de rede.
A nota de cada sinal é o nível mais alto cuja condição for atendida."""
from __future__ import annotations

from datetime import date, timedelta

from .. import fmt
from ..models import ManualEvent, SignalResult


def _recent(events: list[ManualEvent], kinds: set[str], today: date, days: int = 30) -> list[ManualEvent]:
    return [e for e in events if e.kind in kinds and today - timedelta(days=days) <= e.date <= today]


def _month(ym: str) -> str:
    """'2026-11' -> 'November'."""
    try:
        return date(int(ym[:4]), int(ym[5:7]), 1).strftime("%B")
    except (ValueError, TypeError):
        return str(ym)


def _src(events: list[ManualEvent]) -> list[str]:
    return [e.source + (f" ({e.source_url})" if e.source_url else "") for e in events]


# ---------------------------------------------------------------- 1. Loans

def loans(symbol: str, manual: list[ManualEvent], positions: list[dict], positions_error: str | None,
          today: date) -> SignalResult:
    """positions: [{label, debt_usd, health_factor}] lidas onchain (ex.: Aave v3)."""
    name = f"Loans backed by {symbol}"
    risk = _recent(manual, {"loan_liquidation_risk"}, today)
    eligible = [p for p in positions if p.get("debt_usd", 0) > 0 and p.get("health_factor", 99) < 1.0]
    if risk or eligible:
        debt = sum(p["debt_usd"] for p in eligible) + sum(e.amount_usd or 0 for e in risk)
        text = risk[0].text if risk else f"Position eligible for liquidation (health factor {eligible[0]['health_factor']:.2f})."
        return SignalResult(key="loans", name=name, level="HIGH", headline=fmt.usd(debt) if debt else "Yes",
                            text=text, inputs={"positions": positions}, sources=_src(risk) + (["onchain"] if eligible else []))
    exists = [e for e in manual if e.kind == "loan_exists" and e.date <= today]
    healthy = [p for p in positions if p.get("debt_usd", 0) > 0]
    if exists or healthy:
        debt = sum(p["debt_usd"] for p in healthy) + (exists[-1].amount_usd or 0 if exists else 0)
        text = exists[-1].text if exists else f"Debt outstanding, health factor {healthy[0]['health_factor']:.2f}."
        return SignalResult(key="loans", name=name, level="MEDIUM", headline=fmt.usd(debt) if debt else "Yes",
                            text=text, inputs={"positions": positions}, sources=_src(exists) + (["onchain"] if healthy else []))
    if positions_error:
        return SignalResult(key="loans", name=name, level="UNKNOWN", headline="n/a",
                            text="Could not read configured lending positions.", needs_review=True,
                            review_notes=[f"loans: {positions_error}"])
    return SignalResult(key="loans", name=name, level="LOW", headline="None",
                        text=f"No {symbol}-backed loans by the issuer found in public sources.",
                        sources=["onchain" if positions else "public sources"])


# ---------------------------------------------------------------- 2. Treasury and team wallets

def treasury(symbol: str, manual: list[ManualEvent], *, wallets_configured: int, holdings_now: float | None,
             holdings_30d_ago: float | None, exchange_outflow_30d: float | None, circulating: float | None,
             large_transfer_pct: float, large_holdings_pct: float, holdings_unlocked: bool,
             today: date, data_errors: list[str]) -> SignalResult:
    name = "Treasury and team wallets"
    sales = _recent(manual, {"confirmed_sale"}, today)
    if sales:
        e = sales[-1]
        head = fmt.usd(e.amount_usd) if e.amount_usd else (fmt.num(e.amount_tokens) if e.amount_tokens else "Sold")
        return SignalResult(key="treasury", name=name, level="HIGH", headline=head, text=e.text, sources=_src(sales))

    reasons, sources = [], []
    big = (circulating or 0) * large_transfer_pct / 100 if circulating else None
    manual_med = _recent(manual, {"exchange_deposit", "non_sale_transfer"}, today) + \
        _recent(manual, {"large_holdings"}, today, days=90)
    if manual_med:
        reasons.append(("manual", manual_med[-1]))
        sources += _src(manual_med)
    if exchange_outflow_30d and big is not None and exchange_outflow_30d >= big:
        reasons.append(("exchange", exchange_outflow_30d))
        sources.append("onchain transfers")
    drop = None
    if holdings_now is not None and holdings_30d_ago is not None:
        drop = holdings_30d_ago - holdings_now
        if big is not None and drop >= big:
            reasons.append(("drop", drop))
            sources.append("onchain balances")
    if holdings_unlocked and holdings_now and circulating and holdings_now / circulating * 100 >= large_holdings_pct:
        reasons.append(("holdings", holdings_now))
        sources.append("onchain balances")

    if reasons:
        kind, val = reasons[0]
        if kind == "manual":
            return SignalResult(key="treasury", name=name, level="MEDIUM",
                                headline=fmt.usd(val.amount_usd) if val.amount_usd else fmt.num(val.amount_tokens),
                                text=val.text, sources=sources)
        if kind == "exchange":
            return SignalResult(key="treasury", name=name, level="MEDIUM", headline=fmt.num(val),
                                text=f"{symbol} sent from tracked team wallets to exchange addresses in 30 days. Sale not confirmed.",
                                sources=sources, inputs={"threshold_tokens": big})
        if kind == "drop":
            return SignalResult(key="treasury", name=name, level="MEDIUM", headline=fmt.num(val),
                                text=f"{symbol} left tracked team wallets in 30 days. Destination and sale not confirmed.",
                                sources=sources, inputs={"threshold_tokens": big})
        return SignalResult(key="treasury", name=name, level="MEDIUM", headline=fmt.num(val),
                            text=f"Held by tracked team wallets, {fmt.pct(val / circulating * 100)} of circulating. No lock found.",
                            sources=sources, estimate=False)

    if wallets_configured == 0:
        return SignalResult(key="treasury", name=name, level="UNKNOWN", headline="n/a",
                            text="Team wallets not mapped yet.", needs_review=True,
                            review_notes=["treasury: nenhuma carteira do time cadastrada no YAML"])
    if data_errors or holdings_30d_ago is None:
        notes = data_errors + ([] if holdings_30d_ago is not None else ["treasury: sem histórico de 30 dias (insufficient history)"])
        if exchange_outflow_30d is None and holdings_30d_ago is None:
            return SignalResult(key="treasury", name=name, level="UNKNOWN", headline=fmt.num(holdings_now),
                                text="Not enough history yet to compare 30-day moves.", needs_review=True,
                                review_notes=notes)
    if holdings_now == 0 and not holdings_30d_ago:
        return SignalResult(key="treasury", name=name, level="UNKNOWN", headline="n/a",
                            text=f"Tracked team wallets hold no {symbol}. Team holdings can't be measured yet.",
                            needs_review=True,
                            review_notes=["treasury: carteiras cadastradas estão vazias; achar onde ficam os tokens do time"])
    return SignalResult(key="treasury", name=name, level="LOW", headline=fmt.num(holdings_now) if holdings_now else "None",
                        text="No notable moves from tracked team wallets in 30 days.", sources=["onchain"])


# ---------------------------------------------------------------- 3. Unlocks and vesting

def unlocks(symbol: str, up: dict, circulating: float | None, circ_source: str | None, today: date) -> SignalResult:
    name = "Unlocks and vesting"
    if not up.get("configured"):
        return SignalResult(key="unlocks", name=name, level="UNKNOWN", headline="n/a",
                            text="Vesting schedule not configured.", needs_review=True,
                            review_notes=["unlocks: cronograma não cadastrado no YAML"])
    amt = up["amount"]
    if not up["any_in_12m"]:
        return SignalResult(key="unlocks", name=name, level="LOW", headline="None",
                            text=("No team or investor unlocks in the next 12 months."
                                  if any(str(x).startswith("DefiLlama unlocks") for x in up["sources"])
                                  else "No scheduled unlocks in the next 12 months."), sources=up["sources"])
    if not circulating:
        return SignalResult(key="unlocks", name=name, level="UNKNOWN", headline=fmt.num(amt),
                            text="Circulating supply unavailable.", needs_review=True,
                            review_notes=["unlocks: oferta circulante indisponível"])
    p = round(amt / circulating * 100, 6)
    who = ", ".join(sorted({r for i in up["items"] for r in i["recipients"]})) or "recipients not listed"
    end = up.get("schedule_end", "")[:4]
    tail = f" Vesting runs to {end}." if up["recurring"] and end else ""
    text = f"Of circulating: {fmt.num(amt)} {symbol} unlock in the next 30 days to {who}.{tail}"
    srcs = up["sources"] + ([circ_source] if circ_source else [])
    if p >= 5:
        level = "HIGH"
    elif p >= 1 or up["recurring"]:
        level = "MEDIUM"
    else:
        level = "LOW"
    return SignalResult(key="unlocks", name=name, level=level, headline=fmt.pct(p), text=text, sources=srcs,
                        inputs={"amount_30d": amt, "circulating": circulating, "pct": p})


# ---------------------------------------------------------------- 4. Stablecoin and buybacks

def stable_buyback(symbol: str, *, stable_symbol: str | None, stable_price: float | None,
                   stable_supply_now: float | None, stable_supply_30d: float | None,
                   manual: list[ManualEvent], has_buyback: bool, buybacks: list[dict],
                   today: date) -> SignalResult:
    """buybacks: [{month:'2026-11', usd:16.7e6, source:..}] em ordem cronológica."""
    name = "Stablecoin and buybacks"
    if not stable_symbol and not has_buyback:
        return SignalResult(key="stable_buyback", name=name, level="LOW", headline="None",
                            text="No issuer stablecoin and no buyback program.", sources=["project docs"])
    level, headline, text, srcs, review = "LOW", "OK", "", [], []
    supply_drop = None
    if stable_symbol:
        if stable_price is None:
            return SignalResult(key="stable_buyback", name=name, level="UNKNOWN", headline="n/a",
                                text="Stablecoin price unavailable.", needs_review=True,
                                review_notes=["stable: preço indisponível"])
        off = round(abs(stable_price - 1) * 100, 6)
        if stable_supply_now and stable_supply_30d:
            supply_drop = round((stable_supply_30d - stable_supply_now) / stable_supply_30d * 100, 6)
        else:
            review.append("stable: sem histórico de oferta de 30 dias")
        depegs = _recent(manual, {"depeg"}, today)
        headline = f"${stable_price:.2f}"
        srcs += ["DefiLlama price"] + _src(depegs)
        if off > 2 or (supply_drop is not None and supply_drop > 25):
            level = "HIGH"
            text = f"Off peg by {off:.1f}% now." if off > 2 else f"Supply down {supply_drop:.0f}% in 30 days."
        elif depegs or (supply_drop is not None and 10 <= supply_drop <= 25):
            level = "MEDIUM"
            text = depegs[-1].text if depegs else f"Near $1. Supply down {supply_drop:.0f}% in 30 days."
        else:
            text = "Peg and supply stable." if supply_drop is not None else "Near $1 now. Supply history building."
    if has_buyback:
        if len(buybacks) >= 2:
            prev, cur = buybacks[-2], buybacks[-1]
            change = round((cur["usd"] - prev["usd"]) / prev["usd"] * 100, 6) if prev["usd"] else None
            srcs += [cur["source"], prev["source"]]
            if not stable_symbol:
                headline = fmt.usd(cur["usd"])
                text = (f"No project stablecoin. Bought back in {_month(cur['month'])}, "
                        f"vs {fmt.usd(prev['usd'])} the month before.")
            if change is not None and change < -30 and level == "LOW":
                level = "MEDIUM"
                if stable_symbol:
                    text += f" Buybacks down {abs(change):.0f}% m/m."
        else:
            review.append("buyback: menos de 2 meses de recompras cadastrados")
            if not stable_symbol:
                return SignalResult(key="stable_buyback", name=name, level="UNKNOWN", headline="n/a",
                                    text="Not enough buyback history.", needs_review=True, review_notes=review)
    return SignalResult(key="stable_buyback", name=name, level=level, headline=headline, text=text,
                        sources=srcs, needs_review=bool(review), review_notes=review,
                        inputs={"supply_drop_pct": supply_drop})
