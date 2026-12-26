"""Orquestra: coleta -> sinais -> ficha (JSON, PNG, texto do post) -> review.md."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import yaml

from . import alerts as alerts_mod, db, fmt
from .config import ROOT, is_todo, load_settings, load_tokens
from .http import Http, HttpError
from .models import Card, SignalResult, TokenConfig, worst
from .signals import rules
from .sources import market, unlocks as unl
from .sources.evm import CHAIN_IDS, Evm, aave_v3_health_factor
from .sources.solana import Solana

SIGNAL_ORDER = ["loans", "treasury", "unlocks", "stable_buyback"]


def _wallets(tok: TokenConfig):
    return [w for w in tok.team_wallets + tok.treasury_wallets if not is_todo(w.address)]


def collect_and_score(tok: TokenConfig, today: date, http: Http, settings: dict, con) -> tuple[Card, dict]:
    raw: dict = {"symbol": tok.symbol, "as_of": today.isoformat()}
    notes: list[str] = []
    sol = Solana(http, settings["helius_key"])
    evm = Evm(http, settings["etherscan_key"])
    p = settings.get("thresholds", {})

    # preço e circulante
    pr = market.price(http, tok)
    circ = market.circulating(http, tok, settings["coingecko_key"])
    raw["price"], raw["circulating"] = pr.model_dump(mode="json"), circ.model_dump(mode="json")
    if pr.value is None:
        notes.append(f"preço indisponível: {pr.note}")
    if circ.value is None:
        notes.append(f"circulante indisponível: {circ.note}")
    db.save(con, today, tok.symbol, "price", pr.value, pr.source)
    db.save(con, today, tok.symbol, "circulating", circ.value, circ.source)

    # empréstimos com preço de liquidação conhecido: avisa na revisão quando o preço se aproxima
    for e in tok.manual_events:
        if e.kind == "loan_liquidation_risk" and e.liquidation_price and pr.value \
                and today - timedelta(days=30) <= e.date <= today:
            gap = (pr.value / e.liquidation_price - 1) * 100
            raw.setdefault("loan_watch", []).append({"text": e.text, "gap_pct": round(gap, 2), "price": pr.value,
                                                     "liquidation_price": e.liquidation_price, "source": e.source})
            alerta = "ALERTA: " if gap <= 25 else ""
            notes.append(f"{alerta}empréstimo ({e.text[:40]}...): preço {pr.value:.4f} está {gap:.0f}% acima "
                         f"da liquidação em {e.liquidation_price} ({e.source})")
    # carteiras do time / tesouraria
    wallets = _wallets(tok)
    holdings, outflow, wallet_errors = None, None, []
    net_in_30d, flows_complete = 0.0, True  # entradas menos saídas das carteiras nos últimos 30 dias
    if wallets and not is_todo(tok.token_address):
        holdings, outflow = 0.0, 0.0
        exch = {w.address.lower() for w in tok.exchange_addresses if not is_todo(w.address)}
        for w in wallets:
            try:
                if tok.chain == "solana":
                    holdings += sol.balance(w.address, tok.token_address)
                    fl = sol.transfers(w.address, tok.token_address)
                elif tok.chain in CHAIN_IDS:
                    holdings += evm.balance(tok.chain, tok.token_address, w.address, tok.decimals or 18)
                    fl = evm.transfers(tok.chain, tok.token_address, w.address, tok.decimals or 18)
                else:
                    raise HttpError(f"rede {tok.chain} sem coletor de carteiras")
                if fl is None:
                    outflow, flows_complete = None, False
                else:
                    flows_complete = flows_complete and fl["complete"]
                    net_in_30d += sum(t["amount"] for t in fl["items"] if t["dir"] == "in")
                    net_in_30d -= sum(t["amount"] for t in fl["items"] if t["dir"] == "out")
                    if outflow is not None:
                        outflow += sum(t["amount"] for t in fl["items"]
                                       if t["dir"] == "out" and t["to"] and t["to"].lower() in exch)
            except HttpError as e:
                wallet_errors.append(f"carteira {w.label}: {e}")
                flows_complete = False
        if wallet_errors and len(wallet_errors) == len(wallets):
            holdings, outflow = None, None
        if not exch:
            outflow = None
            notes.append("nenhum endereço de corretora cadastrado: depósitos em corretora não são detectados")
    db.save(con, today, tok.symbol, "team_holdings", holdings, "onchain")
    h30 = db.value_on_or_before(con, tok.symbol, "team_holdings", today - timedelta(days=30))
    h30_source = "snapshot"
    if h30 is None and holdings is not None and wallets and flows_complete and not wallet_errors:
        # sem foto de 30 dias atrás: reconstrói pelo histórico de transferências das próprias carteiras
        h30 = max(holdings - net_in_30d, 0.0)
        h30_source = "reconstructed from 30 days of wallet transfers"
    elif h30 is None and holdings is not None and wallets and not flows_complete:
        notes.append("histórico de transferências incompleto: saldo de 30 dias atrás não reconstruído")
    raw["wallets"] = {"holdings_now": holdings, "holdings_30d_ago": h30, "holdings_30d_ago_source": h30_source if h30 is not None else None, "exchange_outflow_30d": outflow,
                      "errors": wallet_errors}

    # empréstimos
    positions, pos_err = [], None
    for lp in tok.lending_positions:
        try:
            r = aave_v3_health_factor(evm, lp.chain, lp.pool_address, lp.borrower)
            positions.append({"label": lp.label, **r})
        except HttpError as e:
            pos_err = str(e)
    raw["lending"] = {"positions": positions, "error": pos_err}

    # stablecoin
    s_price = s_now = s_30 = None
    if tok.stablecoin:
        sc = tok.stablecoin
        info = market.stablecoin(http, sc.symbol, sc.gecko_id)
        s_price, s_now = info["price"], info["supply"]
        if info["error"]:
            notes.append(f"stablecoin: {info['error']}")
        db.save(con, today, tok.symbol, "stable_supply", s_now, "DefiLlama stablecoins")
        s_30 = db.value_on_or_before(con, tok.symbol, "stable_supply", today - timedelta(days=30))
    raw["stablecoin"] = {"price": s_price, "supply_now": s_now, "supply_30d_ago": s_30}

    # unlocks
    up = unl.upcoming(tok, today)
    if not up["configured"] and tok.defillama_slug:
        try:
            up = unl.from_defillama(http, tok.defillama_slug, today, tok.defillama_labels)
            notes.append("unlocks: cronograma do DefiLlama (conferir com os documentos do projeto antes de um card)")
        except HttpError as e:
            notes.append(f"unlocks: DefiLlama indisponível ({e})")
    raw["unlocks"] = up

    # metodologia v2, Fase 1 (sombra): só calcula e guarda; não entra no rating nem no site
    try:
        from . import v2
        vol = v2.volume_30d(http, tok, settings["coingecko_key"])
        raw["v2"] = v2.compute(tok, today, up, pr.value, circ.value, vol, up.get("all_amount"))
        db.save(con, today, tok.symbol, "volume_avg_usd_30d", vol.get("avg_usd"), "CoinGecko")
        db.save(con, today, tok.symbol, "v2_days_to_absorb", raw["v2"].get("days_to_absorb"), "v2 shadow")
        db.save(con, today, tok.symbol, "v2_net_issuance_pct", raw["v2"].get("net_issuance_pct"), "v2 shadow")
    except Exception as e:  # noqa: BLE001
        raw["v2"] = {"symbol": tok.symbol, "error": str(e)}

    sigs = {
        "loans": rules.loans(tok.symbol, tok.manual_events, positions, pos_err, today),
        "treasury": rules.treasury(
            tok.symbol, tok.manual_events, wallets_configured=len(wallets), holdings_now=holdings,
            holdings_30d_ago=h30, exchange_outflow_30d=outflow, circulating=circ.value,
            large_transfer_pct=p.get("large_transfer_pct_of_circulating", 0.5),
            large_holdings_pct=p.get("large_holdings_pct_of_circulating", 10),
            holdings_unlocked=tok.team_holdings_unlocked, today=today, data_errors=wallet_errors),
        "unlocks": rules.unlocks(tok.symbol, up, circ.value, circ.source if circ.value else None, today),
        "stable_buyback": rules.stable_buyback(
            tok.symbol, stable_symbol=tok.stablecoin.symbol if tok.stablecoin else None, stable_price=s_price,
            stable_supply_now=s_now, stable_supply_30d=s_30, manual=tok.manual_events,
            has_buyback=tok.has_buyback, buybacks=[b.model_dump() for b in tok.buybacks], today=today),
    }
    for k, label in (("loans", f"Loans backed by {tok.symbol}"), ("stable_buyback", "Stablecoin and buybacks")):
        if k in tok.unreviewed:
            sigs[k] = SignalResult(key=k, name=label, level="UNKNOWN", headline="n/a",
                                   text="Not reviewed yet.", needs_review=True,
                                   review_notes=[f"{k}: ainda não pesquisado para este token"])
    tr = sigs["treasury"]
    tracked = [w for w in _wallets(tok)]
    tr.sources = list(dict.fromkeys(tr.sources + [w.source_short for w in tracked if w.source_short]))
    if tok.wallet_coverage == "partial" and tr.level != "UNKNOWN":
        n = len(tracked)
        tr.text += f" Coverage is partial: {n} tracked wallet{'s' if n != 1 else ''}."
        notes.append("treasury: cobertura parcial das carteiras do time (dito no card)")
    sb = sigs["stable_buyback"]
    if tok.buyback_note and sb.level != "UNKNOWN" and "stable_buyback" not in tok.unreviewed:
        sb.text = f"{sb.text} {tok.buyback_note}"
    ordered = sorted(sigs.values(), key=lambda s: {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "UNKNOWN": 3}[s.level])
    overall = worst([s.level for s in ordered])
    lead = tok.lead
    if lead:
        notes.append("frase de abertura escrita à mão no YAML: conferir se ainda bate com os números de hoje")
    todo_w = [w.label for w in tok.team_wallets + tok.treasury_wallets if is_todo(w.address)]
    if todo_w or not (tok.team_wallets or tok.treasury_wallets):
        notes.append("carteiras do time sem endereço (TODO): " + (", ".join(todo_w) or "nenhuma cadastrada"))
    if not lead:
        top = ordered[0]
        lead = f"{top.name}: {top.text}"
        notes.append("frase de abertura gerada automaticamente: revisar ou escrever `lead` no YAML")
    for s in ordered:
        notes += s.review_notes
    src_names = _source_names([x for s in ordered for x in s.sources])
    attributions = ["CoinGecko"]
    if _wallets(tok) and not is_todo(tok.token_address):
        attributions.insert(0, "Etherscan" if tok.chain in CHAIN_IDS else "Helius" if tok.chain == "solana" else None)
    attributions = [a for a in attributions if a]
    if not any(n.startswith("DefiLlama") for n in src_names):
        attributions.append("DefiLlama")
    sources_line = "Sources: " + ", ".join(dict.fromkeys(src_names + attributions)) + ".<br>Scale: HIGH, MEDIUM, LOW. Not financial advice."
    card = Card(symbol=tok.symbol, name=tok.name, as_of=today, overall=overall, lead=lead, signals=ordered,
                sources_line=sources_line, needs_review=bool(notes) or any(s.needs_review for s in ordered),
                review_notes=notes)
    return card, raw


def card_payload(card: Card, card_no: str | None) -> dict:
    return {
        "no": card_no or "", "tk": card.symbol, "ov": card.overall,
        "sub": f"{card.name}, public data and reporting as of {fmt.day(card.as_of)}",
        "lead": card.lead,
        "rows": [[s.headline + (" (est.)" if s.estimate else ""), s.name, s.level, s.text] for s in card.signals],
        "src": card.sources_line,
    }


def post_text(card: Card, card_no: str | None) -> str:
    head = f"Issuer Risk Card {card_no}: ${card.symbol}. Overall: {card.overall}." if card_no else \
        f"Issuer Risk Card: ${card.symbol}. Overall: {card.overall}."
    tail = "How we score it: overhangrisk.com/method\n\nNot financial advice."
    body = card.lead
    room = 280 - len(head) - len(tail) - 4
    if len(body) > room:
        body = body[: room - 1].rsplit(" ", 1)[0] + "…"
    return f"{head}\n\n{body}\n\n{tail}"


def run(symbols: list[str] | None, today: date, out_root: Path, render: bool = True, http: Http | None = None,
        alerts_history: Path | None = None) -> Path:
    alerts_history = alerts_history or (ROOT / "data" / "alerts.json")
    settings = load_settings()
    http = http or Http(cache_ttl=3600, min_interval=0.4)
    con = db.connect()
    out = out_root / today.isoformat()
    out.mkdir(parents=True, exist_ok=True)
    review = [f"# Revisão {today.isoformat()}\n"]
    board, new_alerts, v2_rows = [], [], []
    for tok in load_tokens(symbols):
        try:
            card, raw = collect_and_score(tok, today, http, settings, con)
        except Exception as e:  # noqa: BLE001
            review.append(f"## {tok.symbol}\n- ERRO na coleta: {e}\n")
            continue
        payload = card_payload(card, tok.card_no)
        issues = []
        if render:
            issues = __import__("overhang.render", fromlist=["render_card"]).render_card(payload, out / f"{tok.symbol}.png")
        if issues:
            card.needs_review = True
            card.review_notes += issues
        (out / f"{tok.symbol}.json").write_text(json.dumps({"card": card.model_dump(mode="json"), "raw": raw,
                                                           "payload": payload}, indent=2, default=str))
        (out / f"{tok.symbol}_post.txt").write_text(post_text(card, tok.card_no))
        entry = board_entry(tok, card)
        v2r = raw.get("v2") or {}
        if settings.get("v2_public") and "error" not in v2r and v2r:
            entry["v2"] = {k: v2r.get(k) for k in ("days_to_absorb", "net_issuance_pct", "volume_avg_usd_30d",
                                                    "insider_tokens_30d", "gross_basis", "notes")}
        board.append(entry)
        if raw.get("v2"):
            v2_rows.append(raw["v2"])
        new_alerts += alerts_mod.detect(con, tok, card, raw, today)
        review.append(f"## {tok.symbol}: {card.overall}" + (" (revisar)" if card.needs_review else " (ok)"))
        review += [f"- {n}" for n in card.review_notes] + [""]
    (out / "review.md").write_text("\n".join(review))
    order = {"HIGH": 0, "MEDIUM": 1, "UNKNOWN": 2, "LOW": 3}
    board.sort(key=lambda b: (order.get(b["overall"], 9), b["symbol"]))
    board_doc = {"as_of": today.isoformat(), "tokens": board}
    if symbols is None:
        try:
            from .track import build as build_track
            board_doc["track"] = build_track(con, board, today)
        except Exception as e:  # noqa: BLE001
            review.append(f"## Track record\n- ERRO: {e}")
    if symbols is None:
        try:
            from . import contrib
            items = contrib.load()
            board_doc["contributors"] = contrib.leaderboard(items, today)
            review += [""] + contrib.review_lines(contrib.pending(items))
        except Exception as e:  # noqa: BLE001
            review.append(f"## Contribuições\n- ERRO: {e}")
        (out / "review.md").write_text("\n".join(review))
    (out / "board.json").write_text(json.dumps(board_doc, indent=2, default=str))
    if v2_rows:  # Fase 1 da v2: arquivo interno, fora do board (o board vai para o site)
        from . import v2 as v2_mod
        (out / "v2_shadow.json").write_text(json.dumps({"as_of": today.isoformat(), "tokens": v2_rows}, indent=2, default=str))
        review += [""] + v2_mod.summary([r for r in v2_rows if "error" not in r])
        review += [f"- {r['symbol']}: ERRO v2 {r['error']}" for r in v2_rows if "error" in r]
        (out / "review.md").write_text("\n".join(review))
    if symbols is None:
        try:
            from .calendar import build as build_calendar
            cal = build_calendar(today, http, board={"tokens": board})
            (out / "unlocks.json").write_text(json.dumps(cal, indent=2, default=str))
            try:  # recibos: o que estava no calendário e o que aconteceu depois
                from . import receipts, watch
                receipts.record(con, cal["events"])
                names = {b["symbol"]: b.get("name") for b in board}
                board_doc["receipts"] = receipts.build(con, today, watch.merged(alerts_history, limit=1000), names)
                (out / "board.json").write_text(json.dumps(board_doc, indent=2, default=str))
            except Exception as e:  # noqa: BLE001
                review.append(f"## Recibos de unlocks\n- ERRO: {e}")
            if cal["notes"]:
                review.append("## Calendário de unlocks\n" + "\n".join(f"- {n}" for n in cal["notes"]))
        except Exception as e:  # noqa: BLE001
            review.append(f"## Calendário de unlocks\n- ERRO: {e}")
        (out / "review.md").write_text("\n".join(review))
    fresh = alerts_mod.merge_history(new_alerts, alerts_history)
    (out / "alerts_new.json").write_text(json.dumps(fresh, indent=2, ensure_ascii=False))
    if fresh:
        review.append("## Alertas novos\n" + "\n".join(f"- {a['message']}" for a in fresh))
        (out / "review.md").write_text("\n".join(review))
    return out


SIGNAL_ORDER = ["loans", "treasury", "unlocks", "stable_buyback"]


INTERNAL_SOURCES = {"onchain", "onchain balances", "onchain transfers", "public sources", "project docs"}


def _source_names(raw: list[str]) -> list[str]:
    """Nomes curtos e únicos para o rodapé: corta detalhes entre parênteses ou depois de ':' e ' via ',
    tira rótulos internos e duplicatas (sem diferenciar maiúsculas)."""
    import re
    seen, out = set(), []
    for x in raw:
        for part in re.split(r";|, (?=[A-Z])", re.sub(r"\s*\([^)]*\)", "", str(x))):
            n = re.split(r" \(| via |: ", part.strip())[0].strip().strip(".").replace("\u200b", "")
            if n.lower().startswith("defillama"):
                n = "DefiLlama"
            if not n or n.lower() in INTERNAL_SOURCES or n.lower() in seen:
                continue
            seen.add(n.lower())
            out.append(n)
    return sorted(out, key=str.lower)


def board_entry(tok: TokenConfig, card: Card) -> dict:
    """Linha pública do ranking: só notas, números de destaque e fontes. Nada de notas internas de revisão."""
    sig = {s.key: s for s in card.signals}
    return {
        "symbol": tok.symbol, "name": tok.name, "overall": card.overall, "as_of": card.as_of.isoformat(),
        "card_no": tok.card_no, "card_url": tok.card_url,
        "card_published": tok.card_published.isoformat() if tok.card_published else None,
        "lead": tok.lead or None,
        "coverage": "unlocks_only" if {"loans", "stable_buyback"} <= set(tok.unreviewed) and not _wallets(tok) else "full",
        "sources": card.sources_line.split("<br>")[0],
        "signals": [{"key": k, "name": sig[k].name, "level": sig[k].level, "headline": sig[k].headline,
                     "text": sig[k].text} for k in SIGNAL_ORDER if k in sig],
    }


# ---------------------------------------------------------------- Unlock Watch

INSIDER_WORDS = ("team", "investor", "advisor", "contributor", "creator", "core", "insider", "private", "seed")
COMMUNITY_WORDS = ("community", "ecosystem", "foundation", "airdrop", "public", "liquidity", "reserve", "treasury")


def _who(recipients: list[str]) -> str:
    """Até dois destinatários no card; o resto vira "others" para a linha caber."""
    r = [x.lower() for x in recipients]
    if len(r) <= 2:
        return ", ".join(r)
    two = f"{r[0]}, {r[1]}"
    return f"{two} and others" if len(two) <= 24 else f"{r[0]} and others"


def classify(recipients: list[str]) -> str:
    """Mesma regra do calendário do site: cada destinatário é insider (time, investidor, labs...) ou não."""
    if not recipients:
        return "MIXED"
    from .calendar import _group
    return _group(list(recipients))


def unlock_watch(monday: date, out_root: Path, render: bool = True, http: Http | None = None) -> Path:
    """Maiores unlocks da semana entre os tokens monitorados + tokens/watch_extra.yaml (lista semanal manual,
    com fonte, para tokens fora da carteira)."""
    http = http or Http(cache_ttl=3600, min_interval=0.4)
    sunday = monday + timedelta(days=6)
    events = []
    for tok in load_tokens():
        for ev in unl.week_events(tok, monday):
            ev["coin"] = market.llama_coin_id(tok)
            events.append(ev)
    extra_p = ROOT / "tokens" / "watch_extra.yaml"
    if extra_p.exists():
        for ev in (yaml.safe_load(extra_p.read_text()) or {}).get("events", []):
            d = date.fromisoformat(str(ev["date"]))
            if monday <= d <= sunday and not ev.get("exclude"):
                events.append({"date": d, "symbol": ev["symbol"], "amount": float(ev["amount"]),
                               "recipients": ev.get("recipients", []), "source": ev["source"],
                               "coin": f"coingecko:{ev['coingecko_id']}" if not is_todo(ev.get("coingecko_id")) else None,
                               "pct_circ": ev.get("pct_circulating")})
    for ev in events:
        price = market.price_by_id(http, ev["coin"]).value if ev.get("coin") else None
        ev["usd"] = ev["amount"] * price if price else None
    events.sort(key=lambda e: e["usd"] or 0, reverse=True)
    top = events[:4]
    rows = []
    for ev in top:
        d = ev["date"]
        rows.append([fmt.short_day(d) if d else "This week", d.strftime("%a").upper() if d else "MONTHLY", ev["symbol"],
                     f"{fmt.num(ev['amount'])} {ev['symbol']}" + (f", {ev['pct_circ']}% of circulating" if ev.get("pct_circ") else "")
                     + (f", to {_who(ev['recipients'])}" if ev["recipients"] else ""),
                     ("~" + fmt.usd(ev["usd"])) if ev["usd"] else "n/a", classify(ev["recipients"])])
    total = sum(e["usd"] or 0 for e in events)
    insiders = [e["symbol"] for e in top if classify(e["recipients"]) == "INSIDERS"]
    lead = f"About {fmt.usd(total)} in scheduled unlocks this week." + (
        f" Going to insiders: {', '.join(insiders)}." if insiders else "")
    payload = {"wk": f"{fmt.short_day(monday)}–{sunday.day}" if monday.month == sunday.month else f"{fmt.short_day(monday)}–{fmt.short_day(sunday)}",
               "sub": f"Largest scheduled unlocks this week, data as of {fmt.day(date.today())}",
               "lead": lead, "rows": rows,
               "src": "Sources: " + ", ".join(sorted({x.split('(')[0].strip() for e in top for x in e['source'].split(',')} | {"DefiLlama prices"})) + ". ~ = estimate.<br>Scheduled cliffs only. Not financial advice."}
    out = out_root / monday.isoformat()
    out.mkdir(parents=True, exist_ok=True)
    issues = []
    if render and rows:
        from .render import render_watch
        issues = render_watch(payload, out / f"unlock_watch_{monday.isoformat()}.png")
    issues += [f"{e['symbol']}: sem preço (coingecko_id TODO), valor em US$ ficou n/a" for e in top if not e["usd"]]
    (out / f"unlock_watch_{monday.isoformat()}.json").write_text(json.dumps({"payload": payload, "events": events,
                                                                             "issues": issues}, indent=2, default=str))
    return out
