"""Track record: cada nota geral registrada com o preço do dia, desde o primeiro dia do robô.
Não é backtest: só o que o robô realmente publicou, dia a dia, a partir de 02/12/2026."""
from __future__ import annotations

from datetime import date

from . import db
from .models import LEVEL_ORDER

NAMES = {v: k for k, v in LEVEL_ORDER.items()}
START = date(2026, 12, 2)


def _pct(a, b):
    return (b / a - 1) * 100 if a and b else None


def build(con, tokens: list[dict], today: date) -> dict:
    """tokens: linhas do board (symbol, name, overall, card_no, card_published)."""
    out = []
    for t in tokens:
        sym = t["symbol"]
        lv = [(d, NAMES.get(int(v), "UNKNOWN")) for d, v in db.series(con, sym, "level_overall", START) if v is not None]
        px = dict(db.series(con, sym, "price", START))
        if not lv:
            continue
        periods = []
        for d, level in lv:
            if periods and periods[-1]["level"] == level:
                continue
            periods.append({"level": level, "since": d.isoformat(), "price_since": px.get(d)})
        price_now = px.get(lv[-1][0]) or (list(px.values())[-1] if px else None)
        for i, p in enumerate(periods):
            end_price = periods[i + 1]["price_since"] if i + 1 < len(periods) else price_now
            p["price_change_pct"] = _pct(p["price_since"], end_price)
        first_d, first_l = lv[0]
        card = None
        if t.get("card_published"):
            cd = date.fromisoformat(t["card_published"])
            cp = px.get(cd) or next((v for d, v in sorted(px.items()) if d >= cd), None)
            card_level = next((l for d, l in reversed(lv) if d <= cd), first_l)
            card = {"no": t.get("card_no"), "date": cd.isoformat(), "level": card_level, "price": cp,
                    "price_change_pct": _pct(cp, price_now)}
        out.append({"symbol": sym, "name": t.get("name"), "overall": t.get("overall"),
                    "first": {"date": first_d.isoformat(), "level": first_l, "price": px.get(first_d)},
                    "price_now": price_now, "change_since_first_pct": _pct(px.get(first_d), price_now),
                    "periods": periods, "card": card, "days_tracked": (today - first_d).days + 1})
    return {"start": START.isoformat(), "as_of": today.isoformat(), "tokens": out}
