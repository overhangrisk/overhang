"""Recibos dos unlocks: o que o Overhang avisou antes e o que aconteceu depois.

Todo dia, cada unlock com data marcada (cliff) que está no calendário fica gravado no histórico (data/overhang.db,
métrica flagged_unlock no dia do evento). Depois que a data passa, o recibo mostra:
- preço na véspera e 7 dias depois (ou hoje, se ainda não passaram 7 dias), do próprio histórico do robô;
- se as carteiras vigiadas do time mandaram token para corretora ou endereço novo entre 3 dias antes e 7 depois.
Não é previsão nem backtest: só o que estava publicado no calendário e o que o robô registrou."""
from __future__ import annotations

from datetime import date, timedelta

from . import db

AFTER_DAYS = 7


def record(con, events: list[dict]) -> int:
    """Grava os unlocks com data do calendário (soma por token e dia)."""
    agg: dict[tuple[str, str], dict] = {}
    for e in events:
        if e.get("kind") != "cliff" or not e.get("date") or not e.get("amount"):
            continue
        k = (e["date"], e["symbol"])
        a = agg.setdefault(k, {"amount": 0.0, "pct": 0.0, "pct_known": True, "insider": 0})
        a["amount"] += float(e["amount"])
        if e.get("pct_circ") is None:
            a["pct_known"] = False
        else:
            a["pct"] += float(e["pct_circ"])
        if e.get("group") in ("insiders", "mixed"):
            a["insider"] = 1
    for (d, sym), a in agg.items():
        day = date.fromisoformat(d)
        db.save(con, day, sym, "flagged_unlock", a["amount"], "calendar")
        if a["pct_known"]:
            db.save(con, day, sym, "flagged_unlock_pct", a["pct"], "calendar")
        db.save(con, day, sym, "flagged_unlock_insider", a["insider"], "calendar")
    return len(agg)


def _price_near(con, sym: str, day: date, forward: bool = False):
    if not forward:
        return db.value_on_or_before(con, sym, "price", day, max_gap_days=2)
    rows = db.series(con, sym, "price", day)
    rows = [(d, v) for d, v in rows if d <= day + timedelta(days=2)]
    return rows[0][1] if rows else None


def build(con, today: date, alerts: list[dict], names: dict[str, str] | None = None, limit: int = 60) -> list[dict]:
    rows = con.execute("SELECT day, symbol, value FROM snapshots WHERE metric='flagged_unlock' AND day<? "
                       "ORDER BY day DESC LIMIT ?", (today.isoformat(), limit)).fetchall()
    out = []
    for d, sym, amount in rows:
        day = date.fromisoformat(d)
        pct = db.value_on_or_before(con, sym, "flagged_unlock_pct", day, max_gap_days=0)
        ins = db.value_on_or_before(con, sym, "flagged_unlock_insider", day, max_gap_days=0)
        before = _price_near(con, sym, day - timedelta(days=1))
        target = min(day + timedelta(days=AFTER_DAYS), today)
        after = db.value_on_or_before(con, sym, "price", target, max_gap_days=2)
        lo, hi = (day - timedelta(days=3)).isoformat(), (day + timedelta(days=AFTER_DAYS)).isoformat()
        moves = [a for a in alerts if a.get("symbol") == sym and a.get("kind") in ("exchange_deposit", "team_move")
                 and lo <= a.get("date", "") <= hi]
        out.append({
            "date": d, "symbol": sym, "name": (names or {}).get(sym, sym), "amount": amount, "pct_circ": pct,
            "insider": bool(ins), "price_before": before, "price_after": after,
            "after_days": (target - day).days, "complete": target == day + timedelta(days=AFTER_DAYS),
            "price_change_pct": (after / before - 1) * 100 if before and after else None,
            "team_moves": len(moves), "team_move_ids": [m["id"] for m in moves][:5],
        })
    return out
