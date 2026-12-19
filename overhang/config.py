"""Carrega config.yaml e tokens/*.yaml."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

from .models import TokenConfig

ROOT = Path(__file__).resolve().parent.parent


def load_settings() -> dict:
    with open(ROOT / "config.yaml") as f:
        cfg = yaml.safe_load(f) or {}
    cfg["helius_key"] = os.getenv("HELIUS_API_KEY", "")
    cfg["etherscan_key"] = os.getenv("ETHERSCAN_API_KEY", "")
    cfg["coingecko_key"] = os.getenv("COINGECKO_DEMO_KEY", "")
    return cfg


def load_tokens(symbols: list[str] | None = None) -> list[TokenConfig]:
    out = []
    for p in sorted((ROOT / "tokens").glob("*.yaml")):
        if p.name == "watch_extra.yaml":
            continue
        with open(p) as f:
            data = yaml.safe_load(f)
        for k in ("token_address", "coingecko_id", "chain"):
            if is_todo(data.get(k)) and k != "chain":
                data[k] = None
        tok = TokenConfig(**data)
        if symbols and tok.symbol.upper() not in {s.upper() for s in symbols}:
            continue
        if not symbols and not is_configured(tok):
            continue  # esqueleto: só entra na rotina quando tiver dados mínimos
        out.append(tok)
    return out


def is_todo(v: str | None) -> bool:
    return v is None or str(v).strip().upper().startswith("TODO") or str(v).strip() == ""


def is_configured(tok: TokenConfig) -> bool:
    """Token entra na rotina diária só com preço resolvível e pelo menos uma fonte de sinal cadastrada."""
    has_price = bool(tok.coingecko_id or tok.token_address)
    has_signal = bool(tok.unlock_events or tok.linear_vesting or tok.no_unlocks_until or tok.manual_events
                      or tok.defillama_slug
                      or any(not is_todo(w.address) for w in tok.team_wallets + tok.treasury_wallets))
    return has_price and has_signal
