"""Redes EVM via Etherscan API V2 (plano grátis: 3 chamadas/s, 100 mil/dia, atribuição obrigatória)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..http import Http, HttpError

BASE = "https://api.etherscan.io/v2/api"
CHAIN_IDS = {"ethereum": 1, "base": 8453, "bsc": 56, "arbitrum": 42161, "optimism": 10, "polygon": 137}
# RPC público para redes que o plano grátis do Etherscan não cobre (só saldo atual; sem histórico de transferências)
PUBLIC_RPC = {"bsc": "https://bsc-rpc.publicnode.com", "base": "https://base-rpc.publicnode.com",
              "optimism": "https://optimism-rpc.publicnode.com"}
FREE_PLAN_BLOCKED = "not supported for this chain"


class Evm:
    def __init__(self, http: Http, key: str = ""):
        self.http = http
        self.key = key

    def _call(self, chain: str, params: dict, cache: bool = False):
        if not self.key:
            raise HttpError("ETHERSCAN_API_KEY ausente")
        p = {"chainid": CHAIN_IDS[chain], **params, "apikey": self.key}
        data = self.http.get(BASE, params=p, cache=cache, redact=("apikey",))
        if params.get("module") == "proxy":
            if "error" in data:
                raise HttpError(str(data["error"]))
            return data.get("result")
        if str(data.get("status")) != "1" and data.get("message") != "No transactions found":
            raise HttpError(f"Etherscan: {data.get('message')} {data.get('result')}")
        return data.get("result")

    def token_supply(self, chain: str, contract: str, decimals: int) -> float:
        r = self._call(chain, {"module": "stats", "action": "tokensupply", "contractaddress": contract})
        return int(r) / 10 ** decimals

    def _rpc_balance(self, chain: str, contract: str, owner: str, decimals: int) -> float:
        data = "0x70a08231" + owner.lower().replace("0x", "").rjust(64, "0")
        r = self.http.post(PUBLIC_RPC[chain], {"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                                               "params": [{"to": contract, "data": data}, "latest"]})
        if "error" in r:
            raise HttpError(f"RPC {chain}: {r['error']}")
        return int(r["result"], 16) / 10 ** decimals

    def balance(self, chain: str, contract: str, owner: str, decimals: int) -> float:
        try:
            r = self._call(chain, {"module": "account", "action": "tokenbalance", "contractaddress": contract,
                                   "address": owner, "tag": "latest"})
        except HttpError as e:
            if FREE_PLAN_BLOCKED in str(e) and chain in PUBLIC_RPC:
                return self._rpc_balance(chain, contract, owner, decimals)
            raise
        return int(r) / 10 ** decimals

    def transfers(self, chain: str, contract: str, owner: str, decimals: int, days: int = 30,
                  max_pages: int = 5) -> dict | None:
        """Transferências do token entrando e saindo de `owner` nos últimos `days` dias (Etherscan tokentx).
        complete=False quando o limite de páginas acabou antes de cobrir a janela inteira."""
        if chain in PUBLIC_RPC:
            try:
                self._call(chain, {"module": "account", "action": "tokentx", "contractaddress": contract,
                                   "address": owner, "page": 1, "offset": 1, "sort": "desc"})
            except HttpError as e:
                if FREE_PLAN_BLOCKED in str(e):
                    return None  # sem histórico: a comparação de 30 dias sai das fotos diárias de saldo
                raise
        since = datetime.now(timezone.utc) - timedelta(days=days)
        items, size = [], 200
        for page in range(1, max_pages + 1):
            r = self._call(chain, {"module": "account", "action": "tokentx", "contractaddress": contract,
                                   "address": owner, "page": page, "offset": size, "sort": "desc"}) or []
            if isinstance(r, str):
                r = []
            for t in r:
                ts = datetime.fromtimestamp(int(t["timeStamp"]), timezone.utc)
                if ts < since:
                    return {"items": items, "complete": True}
                amt = int(t["value"]) / 10 ** decimals
                if t["from"].lower() == owner.lower():
                    items.append({"dir": "out", "to": t["to"], "amount": amt, "time": ts.isoformat(), "hash": t["hash"]})
                elif t["to"].lower() == owner.lower():
                    items.append({"dir": "in", "from": t["from"], "amount": amt, "time": ts.isoformat(), "hash": t["hash"]})
            if len(r) < size:
                return {"items": items, "complete": True}
        return {"items": items, "complete": False}

    def outgoing_transfers(self, chain: str, contract: str, owner: str, decimals: int, days: int = 30) -> list[dict]:
        fl = self.transfers(chain, contract, owner, decimals, days)
        return [t for t in fl["items"] if t["dir"] == "out"] if fl else []

    def eth_call(self, chain: str, to: str, data: str) -> str:
        return self._call(chain, {"module": "proxy", "action": "eth_call", "to": to, "data": data, "tag": "latest"})


def aave_v3_health_factor(evm: Evm, chain: str, pool: str, borrower: str) -> dict:
    """Pool.getUserAccountData(address) -> (collateral, debt, availableBorrows, liqThreshold, ltv, healthFactor)."""
    data = "0xbf92857c" + borrower.lower().replace("0x", "").rjust(64, "0")
    raw = evm.eth_call(chain, pool, data)
    words = [int(raw[2 + i * 64: 2 + (i + 1) * 64], 16) for i in range(6)]
    debt_base = words[1] / 1e8  # Aave v3 usa base em USD com 8 casas
    hf = words[5] / 1e18
    return {"collateral_usd": words[0] / 1e8, "debt_usd": debt_base, "health_factor": hf}
