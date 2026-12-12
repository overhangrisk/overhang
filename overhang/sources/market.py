"""Preço (DefiLlama coins, grátis e sem chave) e oferta circulante (CoinGecko Demo, grátis com atribuição)."""
from __future__ import annotations

from ..http import Http, HttpError
from ..models import Datum, TokenConfig

LLAMA_PREFIX = {"solana": "solana", "ethereum": "ethereum", "base": "base", "bsc": "bsc",
                "arbitrum": "arbitrum", "sui": "sui", "aptos": "aptos"}


def llama_coin_id(tok: TokenConfig) -> str | None:
    if tok.coingecko_id:
        return f"coingecko:{tok.coingecko_id}"
    if tok.token_address and tok.chain in LLAMA_PREFIX:
        return f"{LLAMA_PREFIX[tok.chain]}:{tok.token_address}"
    return None


def price(http: Http, tok: TokenConfig) -> Datum:
    cid = llama_coin_id(tok)
    if not cid:
        return Datum(value=None, source="DefiLlama", note="sem coingecko_id nem endereço")
    url = f"https://coins.llama.fi/prices/current/{cid}"
    try:
        data = http.get(url, cache=True)
        p = data.get("coins", {}).get(cid, {}).get("price")
        return Datum(value=p, source="DefiLlama", source_url=url, note=None if p else "preço ausente")
    except HttpError as e:
        return Datum(value=None, source="DefiLlama", source_url=url, note=str(e))


def price_by_id(http: Http, coin_id: str) -> Datum:
    url = f"https://coins.llama.fi/prices/current/{coin_id}"
    try:
        data = http.get(url, cache=True)
        p = data.get("coins", {}).get(coin_id, {}).get("price")
        return Datum(value=p, source="DefiLlama", source_url=url)
    except HttpError as e:
        return Datum(value=None, source="DefiLlama", source_url=url, note=str(e))


def circulating(http: Http, tok: TokenConfig, cg_key: str = "") -> Datum:
    if tok.circulating_override and tok.circulating_override.value:
        return tok.circulating_override
    if not tok.coingecko_id:
        return Datum(value=None, source="CoinGecko", note="sem coingecko_id")
    url = "https://api.coingecko.com/api/v3/coins/markets"
    params = {"vs_currency": "usd", "ids": tok.coingecko_id}
    if cg_key:
        params["x_cg_demo_api_key"] = cg_key
    try:
        data = http.get(url, params=params, redact=("x_cg_demo_api_key",))
        if data and isinstance(data, list):
            v = data[0].get("circulating_supply")
            return Datum(value=v, source="CoinGecko", source_url=f"https://www.coingecko.com/en/coins/{tok.coingecko_id}")
        return Datum(value=None, source="CoinGecko", note="resposta vazia")
    except HttpError as e:
        return Datum(value=None, source="CoinGecko", note=str(e))


def stablecoin(http: Http, symbol: str, gecko_id: str | None = None) -> dict:
    """Preço e oferta total (todas as redes) pela API aberta de stablecoins do DefiLlama."""
    url = "https://stablecoins.llama.fi/stablecoins?includePrices=true"
    try:
        data = http.get(url, cache=True)
    except HttpError as e:
        return {"price": None, "supply": None, "error": str(e), "source_url": url}
    assets = data.get("peggedAssets", [])
    if gecko_id:
        assets = [sc for sc in assets if sc.get("gecko_id") == gecko_id] or assets
    for sc in assets:
        if sc.get("symbol", "").upper() == symbol.upper():
            return {"price": sc.get("price"), "supply": (sc.get("circulating") or {}).get("peggedUSD"),
                    "error": None, "source_url": f"https://defillama.com/stablecoin/{sc.get('gecko_id') or sc.get('id')}"}
    return {"price": None, "supply": None, "error": f"{symbol} não encontrada", "source_url": url}
