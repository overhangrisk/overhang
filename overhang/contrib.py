"""Programa de pontos de pesquisa.

- Envios chegam pelo formulário overhangrisk.com/contribute e ficam no KV do Cloudflare (chaves sub:<id>).
- O robô lista os envios pendentes no review.md (sem e-mail) para revisão humana.
- Aprovações e recusas ficam em data/contributions.yaml (editado à mão, com fonte); daí sai o ranking público,
  publicado dentro do board.json (chave "contributors").
Pontos não têm valor monetário e não há promessa de conversão em token."""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import yaml

from .config import ROOT

ACCOUNT = "1bac2cb30ba83871656070c30696d336"
NAMESPACE = "84b1fc6a19354419892884f037b0aba7"
POINTS = {"team_wallet": 50, "loan": 50, "exchange_deposit": 30, "unlock_schedule": 30, "card_error": 20, "other": 10}
KIND_NAMES = {"team_wallet": "Team or treasury wallet", "loan": "Token-backed loan", "exchange_deposit": "Exchange deposit address",
              "unlock_schedule": "Unlock schedule", "card_error": "Error in a card or the board", "other": "Other"}
FILE = ROOT / "data" / "contributions.yaml"


def load(path: Path = FILE) -> list[dict]:
    if not path.exists():
        return []
    return (yaml.safe_load(path.read_text()) or {}).get("contributions", []) or []


def leaderboard(items: list[dict], today: date) -> dict:
    ok = [c for c in items if c.get("status", "approved") == "approved"]
    by: dict[str, dict] = {}
    for c in ok:
        h = c.get("handle") or "anonymous"
        e = by.setdefault(h, {"handle": h, "points": 0, "accepted": 0})
        e["points"] += int(c.get("points", POINTS.get(c.get("kind", "other"), 10)))
        e["accepted"] += 1
    leaders = sorted(by.values(), key=lambda e: (-e["points"], e["handle"].lower()))
    recent = sorted(ok, key=lambda c: str(c.get("date", "")), reverse=True)[:20]
    return {"as_of": today.isoformat(), "points": POINTS, "kinds": KIND_NAMES, "leaders": leaders,
            "recent": [{"date": str(c.get("date", "")), "token": c.get("token", ""), "kind": c.get("kind", "other"),
                        "handle": c.get("handle") or "anonymous", "note": c.get("note", "")} for c in recent]}


def pending(items: list[dict], token: str | None = None) -> list[dict]:
    """Envios no KV ainda não decididos no YAML. Sem token do Cloudflare, devolve lista vazia."""
    token = token or os.getenv("CF_API_TOKEN", "")
    if not token:
        return []
    import httpx
    base = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/storage/kv/namespaces/{NAMESPACE}"
    h = {"Authorization": f"Bearer {token}"}
    done = {str(c.get("id")) for c in items}
    out = []
    with httpx.Client(timeout=30, headers=h) as cl:
        keys = cl.get(f"{base}/keys", params={"prefix": "sub:", "limit": 1000}).json().get("result", [])
        for k in keys:
            sid = k["name"].split(":", 1)[1]
            if sid in done:
                continue
            try:
                v = json.loads(cl.get(f"{base}/values/{k['name']}").text)
            except Exception:  # noqa: BLE001
                continue
            v.pop("email", None)  # e-mail fica só no KV
            v["id"] = sid
            out.append(v)
    return sorted(out, key=lambda v: v.get("ts", ""))


def review_lines(subs: list[dict]) -> list[str]:
    if not subs:
        return []
    lines = [f"## Contribuições pendentes ({len(subs)})",
             "Aprovar ou recusar em data/contributions.yaml (id, status, pontos, nota)."]
    for s in subs:
        det = str(s.get("details", "")).replace("\n", " ")[:300]
        lines.append(f"- `{s['id']}` {s.get('ts', '')[:10]} · {s.get('token', '')} · {s.get('kind', '')} · "
                     f"{s.get('handle') or 'sem @'} · fonte: {s.get('source', '')}"
                     + (f" · fonte 2: {s['source2']}" if s.get("source2") else "")
                     + (f" · conflito declarado: {s['conflict']}" if s.get("conflict") else "") + f" · {det}")
    return lines
