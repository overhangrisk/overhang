"""Solana: saldos de carteiras cadastradas e transferências recentes.
Usa o RPC grátis da Helius (chave HELIUS_API_KEY) com fallback para o RPC público."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..http import Http, HttpError

PUBLIC_RPC = "https://api.mainnet-beta.solana.com"


class Solana:
    def __init__(self, http: Http, helius_key: str = ""):
        self.http = http
        self.key = helius_key
        self.rpc = f"https://mainnet.helius-rpc.com/?api-key={helius_key}" if helius_key else PUBLIC_RPC

    def _rpc(self, method: str, params: list):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        urls = [self.rpc] + ([PUBLIC_RPC] if self.rpc != PUBLIC_RPC else [])
        last = None
        for u in urls:
            try:
                data = self._post(u, body)
                if "error" in data:
                    raise HttpError(str(data["error"]))
                return data["result"]
            except HttpError as e:
                last = e
        raise HttpError(f"Solana RPC {method} falhou: {last}")

    def _post(self, url: str, body: dict):
        return self.http.request("POST", url, json_body=body, cache=False)

    def token_supply(self, mint: str) -> float | None:
        r = self._rpc("getTokenSupply", [mint])
        return r["value"].get("uiAmount")

    def balance(self, owner: str, mint: str) -> float:
        r = self._rpc("getTokenAccountsByOwner", [owner, {"mint": mint}, {"encoding": "jsonParsed"}])
        total = 0.0
        for acc in r.get("value", []):
            info = acc["account"]["data"]["parsed"]["info"]
            total += float(info["tokenAmount"].get("uiAmount") or 0)
        return total

    def transfers(self, owner: str, mint: str, days: int = 30, max_pages: int = 10) -> dict | None:
        """Todas as transferências do token entrando e saindo de `owner` nos últimos `days` dias.
        complete=False quando o limite de páginas acabou antes de cobrir a janela inteira.
        Precisa da API enriquecida da Helius (plano grátis inclui). Sem chave, devolve None."""
        if not self.key:
            return None
        url = f"https://api.helius.xyz/v0/addresses/{owner}/transactions"
        since = datetime.now(timezone.utc) - timedelta(days=days)
        items, before = [], None
        for _ in range(max_pages):
            params = {"api-key": self.key, "limit": 100}
            if before:
                params["before"] = before
            txs = self.http.get(url, params=params, cache=False, redact=("api-key",))
            if not txs:
                return {"items": items, "complete": True}
            for tx in txs:
                ts = datetime.fromtimestamp(tx.get("timestamp", 0), timezone.utc)
                if ts < since:
                    return {"items": items, "complete": True}
                for t in tx.get("tokenTransfers", []):
                    if t.get("mint") != mint:
                        continue
                    amt = float(t.get("tokenAmount") or 0)
                    if t.get("fromUserAccount") == owner:
                        items.append({"dir": "out", "to": t.get("toUserAccount"), "amount": amt,
                                      "time": ts.isoformat(), "signature": tx.get("signature")})
                    elif t.get("toUserAccount") == owner:
                        items.append({"dir": "in", "from": t.get("fromUserAccount"), "amount": amt,
                                      "time": ts.isoformat(), "signature": tx.get("signature")})
            if len(txs) < 100:
                return {"items": items, "complete": True}
            before = txs[-1].get("signature")
        return {"items": items, "complete": False}

    def outgoing_transfers(self, owner: str, mint: str, days: int = 30) -> list[dict] | None:
        r = self.transfers(owner, mint, days)
        return None if r is None else [t for t in r["items"] if t["dir"] == "out"]
