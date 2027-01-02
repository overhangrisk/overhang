"""Vigia de hora em hora: só o que muda rápido e é barato de checar.

1. Saídas das carteiras do time/tesouraria nas últimas horas:
   - para endereço de corretora cadastrado no YAML  -> exchange_deposit
   - para qualquer outro endereço, se for grande (>= LARGE_MOVE_PCT do circulante) -> team_move
2. Empréstimos com preço de liquidação conhecido: alerta quando o preço cruza 25%, 10% ou 0% acima da liquidação.
3. Pools de vesting cadastrados (vesting_pools, só Solana): alerta quando o saldo cai, ou seja, uma parcela saiu do lock.

Não substitui a rodada diária (notas, unlocks, card). Grava em data/alerts_live.json, um arquivo só dele, para não
brigar com o commit da rodada diária; o site recebe a junção dos dois (merged()).
Cada alerta tem id derivado da transação, então rodar de novo não duplica."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import fmt
from .config import ROOT, is_todo
from .http import HttpError

LIVE = ROOT / "data" / "alerts_live.json"
STATE = ROOT / "data" / "watch_state.json"
DAILY = ROOT / "data" / "alerts.json"
LOOKBACK_HOURS = 6          # janela sobreposta: uma rodada perdida não perde transferência
LARGE_MOVE_PCT = 0.1        # % do circulante para avisar de saída a endereço desconhecido
LOAN_LEVELS = (25.0, 10.0, 0.0)
POOL_DROP_PCT = 0.5        # queda mínima (% do saldo anterior do pool) para avisar de liberação
KEEP = 300


def _short(addr: str) -> str:
    return f"{addr[:4]}…{addr[-4:]}" if addr and len(addr) > 10 else (addr or "?")


def _tx_id(t: dict) -> str:
    return t.get("signature") or t.get("hash") or f"{t.get('time')}:{t.get('amount')}"


def classify_transfers(sym: str, items: list[dict], exch: dict[str, str], circulating: float | None,
                       wallet_label: str, now: datetime, hours: int = LOOKBACK_HOURS) -> list[dict]:
    """Transforma saídas recentes de uma carteira em alertas. exch: endereço em minúsculas -> nome da corretora."""
    since = now - timedelta(hours=hours)
    out = []
    for t in items:
        if t.get("dir") != "out" or not t.get("amount"):
            continue
        ts = datetime.fromisoformat(t["time"])
        if ts < since:
            continue
        to = (t.get("to") or "")
        amt = float(t["amount"])
        day = ts.date().isoformat()
        pct = (amt / circulating * 100) if circulating else None
        pct_txt = f" ({pct:.2f}% of circulating)" if pct is not None else ""
        if to.lower() in exch:
            out.append({"id": f"live:{sym}:dep:{_tx_id(t)}", "date": day, "time": t["time"], "symbol": sym,
                        "kind": "exchange_deposit", "amount_tokens": amt, "tx": _tx_id(t),
                        "message": f"{sym} · {wallet_label} sent {fmt.num(amt)} {sym}{pct_txt} to {exch[to.lower()]}. "
                                   f"Onchain data; a deposit is not a confirmed sale."})
        elif pct is not None and pct >= LARGE_MOVE_PCT:
            out.append({"id": f"live:{sym}:move:{_tx_id(t)}", "date": day, "time": t["time"], "symbol": sym,
                        "kind": "team_move", "amount_tokens": amt, "tx": _tx_id(t),
                        "message": f"{sym} · {wallet_label} moved {fmt.num(amt)} {sym}{pct_txt} to {_short(to)}, "
                                   f"an address we don't track. Could be custody, a market maker or an exchange."})
    return out


def loan_alerts(sym: str, price: float, liq: float, text: str, source: str, prev_gap: float | None,
                now: datetime) -> tuple[list[dict], float]:
    """Alerta quando o preço cruza para baixo um dos níveis de LOAN_LEVELS (distância até a liquidação)."""
    gap = (price / liq - 1) * 100
    out = []
    for lvl in LOAN_LEVELS:
        if gap <= lvl and (prev_gap is None or prev_gap > lvl):
            day = now.date().isoformat()
            where = "at or below" if lvl == 0 else f"within {lvl:.0f}% of"
            out.append({"id": f"live:{sym}:loan:{day}:{lvl:.0f}", "date": day, "time": now.isoformat(timespec="minutes"),
                        "symbol": sym, "kind": "loan_near_liquidation",
                        "message": f"{sym} · Price ${price:.4g} is {where} the reported liquidation level (~${liq:.4g}) "
                                   f"of a {sym}-backed loan. {text} Source: {source}."})
            break  # um alerta por cruzamento: o nível mais grave atingido
    return out, round(gap, 2)


def pool_alert(sym: str, label: str, address: str, prev: float | None, bal: float, circulating: float | None,
               now: datetime) -> list[dict]:
    """Alerta quando o saldo de um pool de vesting cai pelo menos POOL_DROP_PCT desde a última checagem."""
    if prev is None or prev <= 0 or bal >= prev * (1 - POOL_DROP_PCT / 100):
        return []
    out_amt = prev - bal
    pct = (out_amt / circulating * 100) if circulating else None
    pct_txt = f" ({pct:.1f}% of circulating)" if pct is not None else ""
    day = now.date().isoformat()
    return [{"id": f"live:{sym}:pool:{address[:8]}:{day}:{int(bal)}", "date": day,
             "time": now.isoformat(timespec="minutes"), "symbol": sym, "kind": "vesting_release",
             "amount_tokens": out_amt,
             "message": f"{sym} · {label} released {fmt.num(out_amt)} {sym}{pct_txt}; {fmt.num(bal)} {sym} still locked. "
                        f"Onchain data from the vesting pool; released tokens are not a confirmed sale."}]


def _load(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_live(new: list[dict], path: Path = LIVE) -> list[dict]:
    hist = _load(path, [])
    seen = {a["id"] for a in hist}
    fresh = [a for a in new if a["id"] not in seen]
    if fresh or not path.exists():
        hist = sorted(fresh + hist, key=lambda a: (a["date"], a.get("time", "")), reverse=True)[:KEEP]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(hist, indent=2, ensure_ascii=False))
    return fresh


def merged(daily: Path = DAILY, live: Path = LIVE, limit: int = 200) -> list[dict]:
    """Alertas da rodada diária + do vigia, sem repetir o depósito em corretora que os dois veem."""
    d, lv = _load(daily, []), _load(live, [])
    live_dep = {(a["symbol"], a["date"]) for a in lv if a["kind"] == "exchange_deposit"}
    live_loan = {(a["symbol"], a["date"]) for a in lv if a["kind"] == "loan_near_liquidation"}
    keep = [a for a in d if not (a["kind"] == "exchange_deposit" and (a["symbol"], a["date"]) in live_dep)
            and not (a["kind"] == "loan_near_liquidation" and (a["symbol"], a["date"]) in live_loan)]
    allx = sorted(keep + lv, key=lambda a: (a["date"], a.get("time", "")), reverse=True)
    return allx[:limit]


def run(symbols: list[str] | None = None, now: datetime | None = None, http=None) -> list[dict]:
    from .config import load_settings, load_tokens
    from .http import Http
    from .sources import market
    from .sources.evm import CHAIN_IDS, Evm
    from .sources.solana import Solana

    now = now or datetime.now(timezone.utc)
    settings = load_settings()
    http = http or Http(cache_ttl=0, min_interval=0.3)
    sol, evm = Solana(http, settings["helius_key"]), Evm(http, settings["etherscan_key"])
    state = _load(STATE, {})
    new: list[dict] = []
    for tok in load_tokens(symbols):
        pools = [w for w in tok.vesting_pools if not is_todo(w.address)]
        if pools and tok.chain == "solana" and not is_todo(tok.token_address):
            circ_p = latest_circulating(tok.symbol)
            for pl in pools:
                try:
                    bal = sol.balance(pl.address, tok.token_address)
                except HttpError:
                    continue
                k = f"{tok.symbol}:pool:{pl.address}"
                new += pool_alert(tok.symbol, pl.label, pl.address, state.get(k), bal, circ_p, now)
                state[k] = bal
        wallets = [w for w in tok.team_wallets + tok.treasury_wallets if not is_todo(w.address)]
        loans = [e for e in tok.manual_events if e.kind == "loan_liquidation_risk" and e.liquidation_price]
        if not wallets and not loans:
            continue
        price = None
        if loans:
            try:
                price = market.price(http, tok).value
            except HttpError:
                price = None
            for e in loans:
                if price is None:
                    continue
                k = f"{tok.symbol}:loan:{e.liquidation_price}"
                al, gap = loan_alerts(tok.symbol, price, e.liquidation_price, e.text, e.source, state.get(k), now)
                state[k] = gap
                new += al
        if not wallets or is_todo(tok.token_address):
            continue
        circ = latest_circulating(tok.symbol)
        exch = {w.address.lower(): (w.label or "a known exchange address") for w in tok.exchange_addresses
                if not is_todo(w.address)}
        for w in wallets:
            try:
                if tok.chain == "solana":
                    fl = sol.transfers(w.address, tok.token_address, days=1, max_pages=2)
                elif tok.chain in CHAIN_IDS:
                    fl = evm.transfers(tok.chain, tok.token_address, w.address, tok.decimals or 18, days=1, max_pages=1)
                else:
                    continue
            except HttpError:
                continue
            if not fl:
                continue
            label = f"Team wallet {w.label}" if w.label else "A tracked team wallet"
            new += classify_transfers(tok.symbol, fl["items"], exch, circ, label, now)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True))
    return save_live(new)


def latest_circulating(sym: str, latest: Path | None = None) -> float | None:
    """Circulante da última rodada diária (reports/latest/<SYM>.json), para não buscar de hora em hora."""
    d = _load((latest or ROOT / "reports" / "latest") / f"{sym}.json", {})
    return ((d.get("raw") or {}).get("circulating") or {}).get("value")
