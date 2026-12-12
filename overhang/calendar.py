"""Calendário público de unlocks (página /unlocks): próximos N dias para os tokens do robô
mais os eventos de tokens/watch_extra.yaml (tokens fora da carteira, com fonte).

Regras (as mesmas do ranking):
- Cronograma manual no YAML tem prioridade; DefiLlama só quando o token não tem cronograma manual.
- Token com no_unlocks_until (ex.: STABLE, WLFI) não usa o DefiLlama.
- defillama_labels no YAML restringe as séries (ex.: ENA só Team).
- Série com liberação quase diária vira uma linha de "vesting linear" (total dos próximos 30 dias);
  série com poucas datas vira eventos com dia marcado."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import yaml

from .config import ROOT, is_todo, load_settings, load_tokens
from .http import Http, HttpError
from .models import TokenConfig
from .sources import market
from .sources.unlocks import DL_URL, INSIDER_CATEGORIES, linear_amount, shift_window

INSIDER_WORDS = ("team", "investor", "advisor", "contributor", "creator", "core", "insider", "private", "seed", "labs")
LINEAR_MIN_DAYS = 12   # mais de 12 dias com liberação na janela = vesting linear


def _group(labels: list[str], insider_labels: set[str] | None = None) -> str:
    ins = com = False
    for l in labels:
        is_ins = (l in insider_labels) if insider_labels is not None else any(w in l.lower() for w in INSIDER_WORDS)
        ins, com = ins or is_ins, com or not is_ins
    return "MIXED" if ins and com else "INSIDERS" if ins else "COMMUNITY"


def _snap_day(d: date, day: int | None, tol: int = 3) -> date:
    """O DefiLlama modela meses como 30,4 dias, então a parcela mensal escorrega um ou dois dias.
    Com o dia oficial (unlock_day no YAML), puxa a data para esse dia se estiver a até `tol` dias."""
    if not day:
        return d
    import calendar as _cal
    cands = []
    for y, m in ((d.year, d.month), (d.year - (d.month == 1), 12 if d.month == 1 else d.month - 1),
                 (d.year + (d.month == 12), 1 if d.month == 12 else d.month + 1)):
        cands.append(date(y, m, min(day, _cal.monthrange(y, m)[1])))
    near = [c for c in cands if abs((c - d).days) <= tol]
    return min(near, key=lambda c: abs((c - d).days)) if near else d


def _defillama_events(http: Http, tok: TokenConfig, today: date, days: int) -> list[dict]:
    import copy
    j = shift_window(copy.deepcopy(http.get(DL_URL.format(slug=tok.defillama_slug), cache=True)), tok.unlock_window)
    cats = j.get("categories") or {}
    insider_labels = {l for c in INSIDER_CATEGORIES for l in cats.get(c, [])}
    wanted = set(tok.defillama_labels) if tok.defillama_labels else None
    t0 = datetime(today.year, today.month, today.day, tzinfo=timezone.utc).timestamp()
    t_end, t30 = t0 + days * 86400, t0 + 30 * 86400
    cliffs: dict[date, dict] = {}
    linear = []
    for ser in (j.get("documentedData") or {}).get("data", []):
        label = ser.get("label")
        if not label or (wanted is not None and label not in wanted):
            continue
        prev, incs = None, []
        for p in ser.get("data") or []:
            u = float(p.get("unlocked") or 0)
            if prev is not None and t0 < p["timestamp"] <= t_end and u > prev + 0.5:
                # amostras diárias à meia-noite UTC: o aumento aconteceu no dia anterior à amostra
                incs.append((datetime.fromtimestamp(p["timestamp"] - 1, timezone.utc).date(), u - prev, p["timestamp"]))
            prev = u
        if not incs:
            continue
        if len(incs) > LINEAR_MIN_DAYS:
            amt30 = sum(a for _, a, ts in incs if ts <= t30)
            if amt30 > 0:
                linear.append({"label": label, "amount": amt30})
            continue
        for d, a, _ in incs:
            d = _snap_day(d, tok.unlock_day)
            ev = cliffs.setdefault(d, {"amount": 0.0, "recipients": []})
            ev["amount"] += a
            if label not in ev["recipients"]:
                ev["recipients"].append(label)
    w = tok.unlock_window
    out = [{"date": d.isoformat(), "kind": "cliff", "amount": ev["amount"], "recipients": ev["recipients"],
            "group": _group(ev["recipients"], insider_labels), "source": "DefiLlama",
            **({"date_note": w.note} if w and d == w.to_date else {})} for d, ev in sorted(cliffs.items())]
    if linear:
        recips = [l["label"] for l in linear]
        out.append({"date": None, "kind": "linear", "amount": sum(l["amount"] for l in linear), "recipients": recips,
                    "group": _group(recips, insider_labels), "source": "DefiLlama"})
    return out


def _manual_events(tok: TokenConfig, today: date, days: int) -> list[dict]:
    end = today + timedelta(days=days)
    out = []
    for ev in tok.unlock_events:
        if today < ev.date <= end:
            out.append({"date": ev.date.isoformat(), "kind": "cliff", "amount": ev.amount, "recipients": ev.recipients,
                        "group": _group(ev.recipients), "source": ev.source.split(" (")[0]})
    for lv in tok.linear_vesting:
        if lv.cadence == "monthly":
            # parcelas mensais com dia marcado dentro da janela
            d = today
            while d < end:
                nxt = min(d + timedelta(days=1), end)
                a = linear_amount(lv.start, lv.end, lv.total, "monthly", d, nxt)
                if a > 0:
                    out.append({"date": nxt.isoformat(), "kind": "cliff", "amount": a, "recipients": lv.recipients,
                                "group": _group(lv.recipients), "source": lv.source.split(" (")[0]})
                d = nxt
        else:
            a = linear_amount(lv.start, lv.end, lv.total, lv.cadence, today, today + timedelta(days=30))
            if a > 0:
                out.append({"date": None, "kind": "linear", "amount": a, "recipients": lv.recipients,
                            "group": _group(lv.recipients), "source": lv.source.split(" (")[0]})
    return out


def build(today: date, http: Http | None = None, days: int = 60, board: dict | None = None) -> dict:
    http = http or Http(cache_ttl=3600, min_interval=0.4)
    settings = load_settings()
    overall = {t["symbol"]: t["overall"] for t in (board or {}).get("tokens", [])}
    events, notes = [], []
    tracked = set()
    for tok in load_tokens():
        tracked.add(tok.symbol)
        has_manual = bool(tok.unlock_events or tok.linear_vesting)
        try:
            if has_manual:
                evs = _manual_events(tok, today, days)
            elif tok.no_unlocks_until:
                evs = []
            elif tok.defillama_slug:
                evs = _defillama_events(http, tok, today, days)
            else:
                evs = []
        except HttpError as e:
            notes.append(f"{tok.symbol}: DefiLlama indisponível ({e})")
            continue
        if not evs:
            continue
        price = market.price(http, tok).value
        circ = market.circulating(http, tok, settings.get("coingecko_key", "")).value
        for ev in evs:
            ev.update({"symbol": tok.symbol, "name": tok.name, "page": f"/{tok.symbol.lower()}",
                       "overall": overall.get(tok.symbol),
                       "usd": ev["amount"] * price if price else None,
                       "pct_circ": ev["amount"] / circ * 100 if circ else None})
            events.append(ev)
    extra_p = ROOT / "tokens" / "watch_extra.yaml"
    if extra_p.exists():
        for ev in (yaml.safe_load(extra_p.read_text()) or {}).get("events", []):
            if ev.get("exclude") or ev["symbol"] in tracked:
                continue
            d = date.fromisoformat(str(ev["date"]))
            if not (today < d <= today + timedelta(days=days)):
                continue
            cg = ev.get("coingecko_id")
            price = market.price_by_id(http, f"coingecko:{cg}").value if not is_todo(cg) else None
            amt = float(ev["amount"])
            recips = ev.get("recipients", [])
            events.append({"date": d.isoformat(), "kind": "cliff", "amount": amt, "recipients": recips,
                           "group": _group(recips), "source": ev["source"], "symbol": ev["symbol"],
                           "name": ev.get("name", ev["symbol"]), "page": None, "overall": None,
                           "usd": amt * price if price else None, "pct_circ": ev.get("pct_circulating")})
    # uma linha de vesting linear por token (somando tranches)
    merged, lin_by = [], {}
    for e in events:
        if e["kind"] != "linear":
            merged.append(e)
            continue
        m = lin_by.get(e["symbol"])
        if m is None:
            lin_by[e["symbol"]] = e
            merged.append(e)
            continue
        m["amount"] += e["amount"]
        m["usd"] = (m["usd"] or 0) + (e["usd"] or 0) if (m["usd"] is not None or e["usd"] is not None) else None
        m["pct_circ"] = (m["pct_circ"] or 0) + (e["pct_circ"] or 0) if (m["pct_circ"] is not None or e["pct_circ"] is not None) else None
        m["recipients"] = list(dict.fromkeys(m["recipients"] + e["recipients"]))
        m["group"] = _group(m["recipients"]) if m["group"] != e["group"] else m["group"]
    events = merged
    events.sort(key=lambda e: (e["date"] is None, e["date"] or "", -(e["usd"] or 0)))
    return {"as_of": today.isoformat(), "days": days, "events": events, "notes": notes}
