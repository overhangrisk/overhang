"""Alertas do mesmo dia: o que mudou desde a rodada anterior.

Três gatilhos, todos com dado já coletado pelo robô:
1. um sinal (ou a nota geral) mudou de nível;
2. as carteiras do time mandaram mais token para endereços de corretora cadastrados;
3. um empréstimo vigiado ficou a menos de 25% do preço de liquidação.
Mudanças de/para UNKNOWN não geram alerta (falta de dado não é notícia).
O histórico fica em data/alerts.json; cada alerta tem um id, então rodar duas vezes no mesmo dia não duplica."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from . import db, fmt
from .models import LEVEL_ORDER

NAMES = {v: k for k, v in LEVEL_ORDER.items()}
LOAN_ALERT_GAP = 25.0
KEEP = 200


def _level_alerts(con, sym, key, name, level, today, headline, text):
    cur = LEVEL_ORDER[level]
    prev = db.value_on_or_before(con, sym, f"level_{key}", today - timedelta(days=1))
    db.save(con, today, sym, f"level_{key}", cur, "robot")
    if prev is None or prev < 0 or cur < 0 or int(prev) == cur:
        return []
    frm, to = NAMES[int(prev)], level
    word = "up" if cur > prev else "down"
    msg = f"{sym} · {name}: {frm} → {to}."
    if headline and headline not in ("n/a",):
        msg += f" {headline}."
    if text:
        msg += f" {text}"
    return [{"id": f"{today}:{sym}:level:{key}:{to}", "date": today.isoformat(), "symbol": sym, "kind": "rating_change",
             "signal": name, "from": frm, "to": to, "direction": word, "message": msg}]


def detect(con, tok, card, raw: dict, today: date) -> list[dict]:
    sym, out = tok.symbol, []
    out += _level_alerts(con, sym, "overall", "Overall rating", card.overall, today, "", "")
    for s in card.signals:
        out += _level_alerts(con, sym, s.key, s.name, s.level, today, s.headline, s.text)

    w = raw.get("wallets") or {}
    outflow = w.get("exchange_outflow_30d")
    if outflow is not None:
        prev = db.value_on_or_before(con, sym, "exchange_outflow_30d", today - timedelta(days=1))
        db.save(con, today, sym, "exchange_outflow_30d", outflow, "onchain")
        if prev is not None and outflow > prev * 1.001 + 1:
            amt = outflow - prev
            out.append({"id": f"{today}:{sym}:exchange:{round(amt)}", "date": today.isoformat(), "symbol": sym,
                        "kind": "exchange_deposit", "amount_tokens": amt,
                        "message": f"{sym} · Tracked team wallets sent {fmt.num(amt)} {sym} to known exchange "
                                   f"addresses since the last check. Onchain data; a deposit is not a confirmed sale."})

    for lw in raw.get("loan_watch", []):
        gap = lw.get("gap_pct")
        if gap is None:
            continue
        prev = db.value_on_or_before(con, sym, "loan_gap_pct", today - timedelta(days=1))
        db.save(con, today, sym, "loan_gap_pct", gap, lw.get("source", ""))
        if gap <= LOAN_ALERT_GAP and (prev is None or prev > LOAN_ALERT_GAP):
            out.append({"id": f"{today}:{sym}:loan_gap", "date": today.isoformat(), "symbol": sym, "kind": "loan_near_liquidation",
                        "message": f"{sym} · Price is {gap:.0f}% above the reported liquidation level "
                                   f"(~${lw['liquidation_price']}) of a {sym}-backed loan. {lw['text']} "
                                   f"Source: {lw.get('source', '')}."})
    return out


def merge_history(new: list[dict], path: Path) -> list[dict]:
    """Junta os alertas novos ao histórico e devolve só os que ainda não existiam."""
    hist = []
    if path.exists():
        try:
            hist = json.loads(path.read_text())
        except json.JSONDecodeError:
            hist = []
    seen = {a["id"] for a in hist}
    fresh = [a for a in new if a["id"] not in seen]
    if fresh:
        hist = sorted(fresh + hist, key=lambda a: a["date"], reverse=True)[:KEEP]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(hist, indent=2, ensure_ascii=False))
    elif not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[]")
    return fresh
