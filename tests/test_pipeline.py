"""Teste ponta a ponta sem rede: respostas falsas para as APIs."""
import json
from datetime import date

import pytest

from overhang import db
from overhang.http import HttpError
from overhang import pipeline


class FakeHttp:
    def __init__(self):
        self.calls = []

    def request(self, method, url, *, params=None, json_body=None, cache=True, redact=()):
        self.calls.append(url)
        if "coins.llama.fi/prices" in url:
            cid = url.rsplit("/", 1)[1]
            price = {"coingecko:official-trump": 0.79, "coingecko:pump-fun": 0.0029,
                     "coingecko:world-liberty-financial": 0.042, "coingecko:memecore": 0.904,
                     "coingecko:aptos": 0.39}.get(cid, 1.0)
            return {"coins": {cid: {"price": price}}}
        if "api.coingecko.com" in url:
            circ = {"official-trump": 293_868_035, "pump-fun": 354e9, "world-liberty-financial": 31.663e9}
            return [{"circulating_supply": circ.get(params["ids"])}]
        if "stablecoins.llama.fi" in url:
            return {"peggedAssets": [{"symbol": "USD1", "price": 0.999, "circulating": {"peggedUSD": 3.4e9}, "gecko_id": "usd1-wlfi"}]}
        raise HttpError(f"sem resposta falsa para {url}")

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, json_body, **kw):
        return self.request("POST", url, json_body=json_body, **kw)


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(db, "connect", lambda path=tmp_path / "t.db": __import__("sqlite3").connect(path) if False else _con(path))


def _con(path):
    import sqlite3
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS snapshots(day TEXT, symbol TEXT, metric TEXT, value REAL, source TEXT, PRIMARY KEY(day, symbol, metric))")
    return con


def test_end_to_end_cards(tmp_path):
    out = pipeline.run(["TRUMP", "PUMP", "WLFI"], date(2026, 12, 2), tmp_path, render=True, http=FakeHttp(),
                       alerts_history=tmp_path / "alerts.json")
    trump = json.loads((out / "TRUMP.json").read_text())["card"]
    pump = json.loads((out / "PUMP.json").read_text())["card"]
    wlfi = json.loads((out / "WLFI.json").read_text())["card"]
    lv = lambda c: {s["key"]: s["level"] for s in c["signals"]}
    assert trump["overall"] == "HIGH" and lv(trump)["unlocks"] == "HIGH" and lv(trump)["treasury"] == "MEDIUM"
    # sem RPC da Solana no teste, o sinal de carteiras fica UNKNOWN e a nota geral não pode ser afirmada
    assert lv(pump)["unlocks"] == "MEDIUM" and lv(pump)["stable_buyback"] == "MEDIUM"
    assert lv(pump)["treasury"] == "UNKNOWN" and pump["overall"] == "UNKNOWN"
    assert wlfi["overall"] == "HIGH" and lv(wlfi)["loans"] == "HIGH" and lv(wlfi)["unlocks"] == "LOW"
    for s in ("TRUMP", "PUMP", "WLFI"):
        assert (out / f"{s}.png").exists() and (out / f"{s}_post.txt").exists()
    board = json.loads((out / "board.json").read_text())
    syms = [t["symbol"] for t in board["tokens"]]
    assert syms[-1] == "PUMP" and set(syms[:2]) == {"TRUMP", "WLFI"}   # HIGH primeiro, UNKNOWN depois
    wl = next(t for t in board["tokens"] if t["symbol"] == "WLFI")
    assert wl["card_url"] == "/wlfi" and [x["key"] for x in wl["signals"]] == ["loans", "treasury", "unlocks", "stable_buyback"]
    assert "review_notes" not in json.dumps(board)
    for s in ("TRUMP", "PUMP", "WLFI"):
        assert len((out / f"{s}_post.txt").read_text()) <= 280
    assert (out / "review.md").exists()


def test_unlock_watch(tmp_path):
    out = pipeline.unlock_watch(date(2026, 12, 7), tmp_path, render=True, http=FakeHttp())
    data = json.loads((out / "unlock_watch_2026-12-07.json").read_text())
    syms = [r[2] for r in data["payload"]["rows"]]
    assert "PUMP" in syms and "M" in syms
    pump_row = next(r for r in data["payload"]["rows"] if r[2] == "PUMP")
    assert pump_row[5] == "INSIDERS"


def test_alerts_level_change_and_dedupe(tmp_path):
    from overhang import alerts
    from overhang.models import Card, SignalResult, TokenConfig
    con = db.connect()
    tok = TokenConfig(symbol="ABC", name="Abc", chain="solana")
    def card(level, out=None):
        sig = SignalResult(key="unlocks", name="Unlocks and vesting", level=level, headline="6.0%", text="Big unlock.")
        return Card(symbol="ABC", name="Abc", as_of=date(2026, 12, 2), overall=level, lead="x", signals=[sig],
                    sources_line="", needs_review=False)
    raw1 = {"wallets": {"exchange_outflow_30d": 0.0}}
    assert alerts.detect(con, tok, card("MEDIUM"), raw1, date(2026, 12, 1)) == []      # primeira rodada: sem base
    raw2 = {"wallets": {"exchange_outflow_30d": 5_000_000.0},
            "loan_watch": [{"gap_pct": 20.0, "liquidation_price": 0.01, "text": "Loan.", "source": "Src"}]}
    new = alerts.detect(con, tok, card("HIGH"), raw2, date(2026, 12, 2))
    kinds = sorted(a["kind"] for a in new)
    assert kinds == ["exchange_deposit", "loan_near_liquidation", "rating_change", "rating_change"]
    assert any("MEDIUM → HIGH" in a["message"] for a in new)
    hist = tmp_path / "alerts.json"
    assert len(alerts.merge_history(new, hist)) == 4
    assert alerts.merge_history(new, hist) == []                                      # rodar de novo não duplica
    # UNKNOWN não vira alerta
    assert [a for a in alerts.detect(con, tok, card("UNKNOWN"), {}, date(2026, 12, 3)) if a["kind"] == "rating_change"] == []
