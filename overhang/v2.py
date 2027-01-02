"""Metodologia v2, Fase 1 (sombra): indicadores calculados e guardados, sem aparecer no site nem mudar o rating.

Dias para absorver = tokens liberados a insiders em 30 dias / volume médio diário em tokens (30 dias).
Emissão líquida   = (tokens liberados em 30 dias, todos os grupos - recompras do último mês em tokens) / circulante.
Limites de alto/médio/baixo ainda não existem: a ideia da Fase 1 é ver a distribuição real antes de fixar.
"""
from __future__ import annotations

from datetime import date

from .http import Http, HttpError
from .models import TokenConfig

INSIDER_WORDS = ("team", "investor", "advisor", "contributor", "creator", "core", "insider", "private", "seed")
COMMUNITY_WORDS = ("community", "ecosystem", "foundation", "airdrop", "public", "liquidity", "reserve", "treasury")


def group(recipients: list[str]) -> str:
    txt = " ".join(recipients).lower()
    ins = any(w in txt for w in INSIDER_WORDS)
    com = any(w in txt for w in COMMUNITY_WORDS)
    return "MIXED" if ins and com else "INSIDERS" if ins else "COMMUNITY" if com else "MIXED"


def volume_30d(http: Http, tok: TokenConfig, cg_key: str = "") -> dict:
    """Volume médio diário em USD nos últimos 30 dias (CoinGecko market_chart, pontos diários completos)."""
    if not tok.coingecko_id:
        return {"avg_usd": None, "days": 0, "note": "sem coingecko_id", "source": "CoinGecko"}
    url = f"https://api.coingecko.com/api/v3/coins/{tok.coingecko_id}/market_chart"
    params = {"vs_currency": "usd", "days": "30", "interval": "daily"}
    if cg_key:
        params["x_cg_demo_api_key"] = cg_key
    try:
        data = http.get(url, params=params, redact=("x_cg_demo_api_key",))
    except HttpError as e:
        return {"avg_usd": None, "days": 0, "note": str(e), "source": "CoinGecko"}
    vols = [float(v) for _, v in (data or {}).get("total_volumes", [])[:-1] if v]  # o último ponto é o dia corrente, parcial
    vols = vols[-30:]
    if not vols:
        return {"avg_usd": None, "days": 0, "note": "sem pontos de volume", "source": "CoinGecko"}
    return {"avg_usd": sum(vols) / len(vols), "days": len(vols), "note": None, "source": "CoinGecko"}


def insider_amount(up: dict) -> dict:
    """Tokens a insiders em 30 dias: estrito (só INSIDERS) e amplo (INSIDERS + MIXED).
    Itens vindos do DefiLlama já são só séries de insiders (ver sources/unlocks.from_defillama)."""
    strict = broad = 0.0
    for it in up.get("items", []):
        if it.get("type") == "defillama":
            strict += it["amount"]; broad += it["amount"]
            continue
        g = group(it.get("recipients") or [])
        if g == "INSIDERS":
            strict += it["amount"]; broad += it["amount"]
        elif g == "MIXED":
            broad += it["amount"]
    return {"strict": strict, "broad": broad}


def buyback_usd_30d(tok: TokenConfig, today: date) -> float | None:
    """Recompra do último mês fechado informado no YAML (USD), como proxy de 30 dias."""
    if not tok.buybacks:
        return None
    months = sorted(tok.buybacks, key=lambda b: b.month)
    cur = f"{today.year:04d}-{today.month:02d}"
    done = [b for b in months if b.month < cur]
    return (done or months)[-1].usd


def compute(tok: TokenConfig, today: date, up: dict, price: float | None, circulating: float | None,
            volume: dict, all_amount_30d: float | None) -> dict:
    ins = insider_amount(up)
    vol_tokens = volume["avg_usd"] / price if volume.get("avg_usd") and price else None
    out: dict = {"symbol": tok.symbol, "as_of": today.isoformat(), "price": price, "circulating": circulating,
                 "volume_avg_usd_30d": volume.get("avg_usd"), "volume_days": volume.get("days", 0),
                 "volume_note": volume.get("note"), "insider_tokens_30d": ins["strict"],
                 "insider_tokens_30d_incl_mixed": ins["broad"], "notes": []}
    if vol_tokens:
        out["days_to_absorb"] = round(ins["strict"] / vol_tokens, 3)
        out["days_to_absorb_incl_mixed"] = round(ins["broad"] / vol_tokens, 3)
    else:
        out["days_to_absorb"] = out["days_to_absorb_incl_mixed"] = None
        out["notes"].append("sem volume ou preço: dias para absorver não medido")
    if volume.get("days", 0) and volume["days"] < 20:
        out["notes"].append(f"volume com só {volume['days']} dias")

    gross = all_amount_30d if all_amount_30d is not None else up.get("amount")
    bb_usd = buyback_usd_30d(tok, today)
    bb_tokens = bb_usd / price if bb_usd and price else 0.0
    if not tok.has_buyback and bb_usd is None:
        bb_tokens = 0.0
    elif tok.has_buyback and bb_usd is None:
        out["notes"].append("tem recompra mas sem valor mensal no YAML: emissão líquida sem descontar recompra")
    out["gross_issuance_tokens_30d"] = gross
    out["gross_basis"] = "all groups" if all_amount_30d is not None else "same items as the unlocks signal"
    out["buyback_tokens_30d"] = bb_tokens or 0.0
    if circulating and gross is not None:
        out["net_issuance_pct"] = round((gross - (bb_tokens or 0.0)) / circulating * 100, 3)
    else:
        out["net_issuance_pct"] = None
        out["notes"].append("sem circulante: emissão líquida não medida")
    return out


def summary(rows: list[dict]) -> list[str]:
    """Linhas curtas para o review.md (só leitura interna)."""
    lines = ["## Metodologia v2 (sombra, não publicado)"]
    for r in sorted(rows, key=lambda r: -(r.get("days_to_absorb") or -1)):
        d = r.get("days_to_absorb")
        n = r.get("net_issuance_pct")
        lines.append(f"- {r['symbol']}: dias para absorver {d if d is not None else 'n/a'}; "
                     f"emissão líquida {str(n) + '%' if n is not None else 'n/a'}"
                     + (f" ({'; '.join(r['notes'])})" if r.get("notes") else ""))
    return lines
