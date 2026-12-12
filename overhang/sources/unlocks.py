"""Calendário de unlocks a partir do YAML do token (eventos e vesting linear com fonte).

Por que não uma API? As APIs de unlock com licença comercial são pagas. O calendário de cada token
é público (docs do projeto, contrato de vesting, DefiLlama/Tokenomist na web) e muda pouco:
cadastrar uma vez no YAML, com fonte, e revisar quando o projeto mudar o cronograma."""
from __future__ import annotations

from datetime import date, timedelta

from ..models import TokenConfig


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def linear_amount(start: date, end: date, total: float, cadence: str, frm: date, to: date) -> float:
    """Quantidade liberada no intervalo (frm, to]."""
    if to <= start or frm >= end:
        return 0.0
    if cadence == "daily":
        days_total = (end - start).days
        a = max(frm, start)
        b = min(to, end)
        return total * max((b - a).days, 0) / days_total
    # monthly: uma parcela no mesmo dia de cada mês a partir de start (exclusive) até end (inclusive)
    n_total = _months_between(start, end)
    per = total / n_total if n_total else 0
    amt = 0.0
    for k in range(1, n_total + 1):
        y = start.year + (start.month - 1 + k) // 12
        m = (start.month - 1 + k) % 12 + 1
        d = min(start.day, 28)
        dt = date(y, m, d)
        if frm < dt <= to:
            amt += per
    return amt


def upcoming(tok: TokenConfig, today: date, days: int = 30) -> dict:
    """Total a liberar nos próximos `days` dias, com detalhes e fontes."""
    end = today + timedelta(days=days)
    items, sources, recurring = [], set(), False
    for ev in tok.unlock_events:
        if today < ev.date <= end:
            items.append({"date": ev.date.isoformat(), "amount": ev.amount, "recipients": ev.recipients, "type": "cliff"})
            sources.add(ev.source)
    for lv in tok.linear_vesting:
        amt = linear_amount(lv.start, lv.end, lv.total, lv.cadence, today, end)
        if amt > 0:
            items.append({"date": f"{today.isoformat()}..{end.isoformat()}", "amount": amt,
                          "recipients": lv.recipients, "type": f"linear-{lv.cadence}"})
            sources.add(lv.source)
        if lv.end > today:
            recurring = True
    last_end = max([lv.end for lv in tok.linear_vesting] + [e.date for e in tok.unlock_events], default=None)
    within_12m = any(today < e.date <= today + timedelta(days=365) for e in tok.unlock_events) or any(
        lv.end > today and lv.start < today + timedelta(days=365) for lv in tok.linear_vesting)
    if tok.no_unlocks_until and tok.no_unlocks_source:
        sources.add(tok.no_unlocks_source)
        if tok.no_unlocks_until > today + timedelta(days=365) and not items:
            within_12m = False
    return {"amount": sum(i["amount"] for i in items), "items": items, "sources": sorted(sources),
            "recurring": recurring, "schedule_end": last_end.isoformat() if last_end else None,
            "any_in_12m": within_12m,
            "configured": bool(tok.unlock_events or tok.linear_vesting or (tok.no_unlocks_until and tok.no_unlocks_source))}


def week_events(tok: TokenConfig, monday: date) -> list[dict]:
    """Cliffs (e parcelas mensais) de um token numa semana seg-dom, para o Unlock Watch."""
    sunday = monday + timedelta(days=6)
    out = []
    for ev in tok.unlock_events:
        if monday <= ev.date <= sunday:
            out.append({"date": ev.date, "symbol": tok.symbol, "amount": ev.amount,
                        "recipients": ev.recipients, "source": ev.source})
    for lv in tok.linear_vesting:
        if lv.cadence == "monthly":
            amt = linear_amount(lv.start, lv.end, lv.total, "monthly", monday - timedelta(days=1), sunday)
            if amt > 0:
                out.append({"date": None, "symbol": tok.symbol, "amount": amt,
                            "recipients": lv.recipients, "source": lv.source})
    return out


DL_URL = "https://defillama-datasets.llama.fi/emissions/{slug}"
INSIDER_CATEGORIES = ("insiders", "privateSale")


def shift_window(j: dict, window) -> dict:
    """Empurra para o fim da janela (window.to_date) os aumentos do DefiLlama que caem dentro dela.
    As amostras são diárias à meia-noite UTC; a do dia seguinte ao fim da janela passa a carregar o aumento."""
    if not window:
        return j
    from datetime import datetime, timezone
    f_ts = datetime(window.from_date.year, window.from_date.month, window.from_date.day, tzinfo=timezone.utc).timestamp()
    e = window.to_date + timedelta(days=1)
    e_ts = datetime(e.year, e.month, e.day, tzinfo=timezone.utc).timestamp()
    for ser in (j.get("documentedData") or {}).get("data", []):
        pts = ser.get("data") or []
        base, held = None, None
        for pnt in pts:
            if pnt["timestamp"] <= f_ts:
                base = float(pnt.get("unlocked") or 0)
            elif pnt["timestamp"] < e_ts and base is not None:
                held = float(pnt.get("unlocked") or 0)
                pnt["unlocked"] = base
        # garante uma amostra no dia seguinte ao fim da janela carregando o valor original
        if held is not None and not any(p["timestamp"] == e_ts for p in pts):
            pts.append({"timestamp": e_ts, "unlocked": held})
            pts.sort(key=lambda p: p["timestamp"])
    return j


def from_defillama(http, slug: str, today: date, labels: list[str] | None = None, days: int = 30, window=None) -> dict:
    """Unlocks para time e investidores a partir do cronograma público do DefiLlama (série acumulada diária).
    Conta só as séries de insiders (categorias insiders e privateSale), ou as `labels` indicadas no YAML."""
    from datetime import datetime, timezone
    import copy
    if window is None:  # janela de data não confirmada, se o YAML do token tiver
        from ..config import load_tokens
        window = next((t.unlock_window for t in load_tokens() if t.defillama_slug == slug), None)
    j = shift_window(copy.deepcopy(http.get(DL_URL.format(slug=slug))), window)
    cats = j.get("categories") or {}
    wanted = set(labels) if labels else {l for c in INSIDER_CATEGORIES for l in cats.get(c, [])}
    t0 = datetime(today.year, today.month, today.day, tzinfo=timezone.utc).timestamp()
    t30, t365 = t0 + days * 86400, t0 + 365 * 86400

    def at(series, t):
        v = 0.0
        for pnt in series:
            if pnt["timestamp"] <= t:
                v = float(pnt.get("unlocked") or 0)
            else:
                break
        return v

    items, months, last_inc, all_a = [], set(), None, 0.0
    for ser in (j.get("documentedData") or {}).get("data", []):
        _p = ser.get("data") or []
        all_a += max(at(_p, t30) - at(_p, t0), 0.0)  # todos os grupos, para a emissão líquida (v2, sombra)
        if ser.get("label") not in wanted:
            continue
        pts = ser.get("data") or []
        a = at(pts, t30) - at(pts, t0)
        if a > 0.5:
            items.append({"date": f"{today.isoformat()}..{(today + timedelta(days=days)).isoformat()}",
                          "amount": a, "recipients": [ser["label"]], "type": "defillama"})
        prev = at(pts, t0)
        for pnt in pts:
            if t0 < pnt["timestamp"] <= t365:
                u = float(pnt.get("unlocked") or 0)
                if u > prev + 0.5:
                    d = datetime.fromtimestamp(pnt["timestamp"], timezone.utc).date()
                    months.add((d.year, d.month))
                    last_inc = max(last_inc, d) if last_inc else d
                prev = u
    return {"amount": sum(i["amount"] for i in items), "items": items,
            "sources": [f"DefiLlama unlocks ({slug})"], "recurring": len(months) >= 3,
            "schedule_end": last_inc.isoformat() if last_inc else None, "any_in_12m": bool(months),
            "configured": True, "gecko_id": j.get("gecko_id"), "all_amount": all_a}
