"""E-mail da lista via Resend (envio manual, nunca automático).

Fluxo: `sync` copia os e-mails do KV (chaves email:) para um segmento do Resend; `send --test` manda só para
MAIL_TEST_TO; `send` sem --test cria um broadcast para o segmento inteiro. Quem decide enviar é uma pessoa,
rodando o workflow mail.yml à mão. O descadastro é do próprio Resend ({{{RESEND_UNSUBSCRIBE_URL}}}).
Nenhum e-mail é gravado no repositório: o controle do que já foi sincronizado guarda só hashes.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
from pathlib import Path

from .config import ROOT

API = "https://api.resend.com"
SYNCED = ROOT / "data" / "mail_synced.json"
FROM = os.getenv("MAIL_FROM", "Overhang <cards@mail.overhangrisk.com>")
SITE = "https://overhangrisk.com"
LV = {"HIGH": ("High", "#FF5C7A"), "MEDIUM": ("Medium", "#F5B13D"), "LOW": ("Low", "#2EE6C5"),
      "UNKNOWN": ("Not measured", "#8995AD")}
SNAME = {"loans": "Loans", "treasury": "Team wallets", "unlocks": "Unlocks (30 days)",
         "stable_buyback": "Stablecoin and buybacks"}


def _h(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _hash(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def kv_emails(token: str | None = None) -> list[str]:
    """E-mails cadastrados no site (KV do Cloudflare, chaves email:)."""
    from .contrib import ACCOUNT, NAMESPACE
    import httpx
    token = token or os.getenv("CF_API_TOKEN", "")
    if not token:
        return []
    base = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/storage/kv/namespaces/{NAMESPACE}"
    out, cursor = [], None
    with httpx.Client(timeout=30, headers={"Authorization": f"Bearer {token}"}) as cl:
        while True:
            params = {"prefix": "email:", "limit": 1000}
            if cursor:
                params["cursor"] = cursor
            j = cl.get(f"{base}/keys", params=params).json()
            out += [k["name"].split(":", 1)[1] for k in j.get("result", [])]
            cursor = (j.get("result_info") or {}).get("cursor")
            if not cursor:
                break
    return sorted(set(e.strip().lower() for e in out if "@" in e))


def _client():
    import httpx
    key = os.getenv("RESEND_API_KEY", "")
    if not key:
        raise SystemExit("RESEND_API_KEY não configurada")
    return httpx.Client(timeout=30, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})


def new_emails(emails: list[str], synced: set[str]) -> list[str]:
    return [e for e in emails if _hash(e) not in synced]


def sync() -> str:
    segment = os.getenv("RESEND_SEGMENT_ID", "")
    if not segment:
        raise SystemExit("RESEND_SEGMENT_ID não configurado")
    synced = set(json.loads(SYNCED.read_text())) if SYNCED.exists() else set()
    todo = new_emails(kv_emails(), synced)
    ok = 0
    with _client() as cl:
        for e in todo:
            r = cl.post(f"{API}/contacts", json={"email": e, "segments": [{"id": segment}]})
            if r.status_code < 300 or r.status_code in (409, 422):  # já existe: conta como sincronizado
                synced.add(_hash(e)); ok += 1
    SYNCED.parent.mkdir(parents=True, exist_ok=True)
    SYNCED.write_text(json.dumps(sorted(synced)))
    return f"{ok} de {len(todo)} contatos novos sincronizados ({len(synced)} no total)"


def _shell(title: str, body: str, preheader: str) -> str:
    return f"""<!DOCTYPE html><html><body style="margin:0;background:#060A14;font-family:Inter,Arial,sans-serif;color:#C9D2E2">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:#060A14">{_h(preheader)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#060A14" style="background:#060A14"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#0B1222;border:1px solid #1A2540;border-radius:12px">
<tr><td style="padding:24px 28px 8px;font-size:15px;font-weight:700;color:#E6ECF5">Overhang</td></tr>
<tr><td style="padding:0 28px 8px;font-size:22px;font-weight:800;color:#E6ECF5;line-height:1.25">{_h(title)}</td></tr>
<tr><td style="padding:0 28px 24px;font-size:15px;line-height:1.55;color:#C9D2E2">{body}</td></tr>
<tr><td style="padding:16px 28px 24px;border-top:1px solid #1A2540;font-size:12px;line-height:1.5;color:#8995AD">
Ratings describe issuer risk from public data and reporting. They don't predict price and aren't a recommendation to buy or sell.
The authors may or may not hold the tokens covered.<br><br>
You get this because you signed up at overhangrisk.com. <a href="{{{{{{RESEND_UNSUBSCRIBE_URL}}}}}}" style="color:#8995AD">Unsubscribe</a>.
</td></tr></table></td></tr></table></body></html>"""


def card_email(symbol: str, latest: Path | None = None) -> tuple[str, str]:
    """Assunto e HTML do card de um token, a partir de reports/latest/<SYM>.json."""
    latest = latest or ROOT / "reports" / "latest"
    d = json.loads((latest / f"{symbol.upper()}.json").read_text())
    c = d["card"]
    sym, ov = c["symbol"], c["overall"]
    ovw = "Not enough data" if ov == "UNKNOWN" else ov
    rows = "".join(
        f'<tr><td style="padding:10px 0;border-top:1px solid #1A2540;color:#E6ECF5;font-weight:600;width:42%">{_h(SNAME.get(s["key"], s["name"]))}</td>'
        f'<td style="padding:10px 0;border-top:1px solid #1A2540"><span style="color:{LV[s["level"]][1]};font-weight:700">{LV[s["level"]][0]}</span>'
        f'<br><span style="font-size:13px;color:#8995AD">{_h(s.get("text") or "")}</span></td></tr>' for s in c["signals"])
    body = (f'<p style="margin:4px 0 18px;font-size:17px;font-weight:700;line-height:1.4;color:#E6ECF5">{_h(c["lead"])}</p>'
            f'<p style="margin:0 0 8px;font-size:13px;color:#8995AD">Overall issuer risk</p>'
            f'<p style="margin:0 0 16px;font-size:20px;font-weight:800;color:{LV[ov][1]}">{_h(ovw)}</p>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:14px">{rows}</table>'
            f'<p style="margin:20px 0 0"><a href="{SITE}/{sym.lower()}" style="color:#2EE6C5;font-weight:700">Full page, sources and unlock timeline</a></p>')
    subject = f"{sym}: issuer risk {ovw}"
    return subject, _shell(f"{sym} ({c['name']})", body, c["lead"])


def watch_email(monday: str, out_root: Path | None = None) -> tuple[str, str]:
    """Assunto e HTML do Unlock Watch da semana, a partir de out/<segunda>/unlock_watch_<segunda>.json."""
    out_root = out_root or ROOT / "out"
    d = json.loads((out_root / monday / f"unlock_watch_{monday}.json").read_text())["payload"]
    rows = "".join(
        f'<tr><td style="padding:10px 0;border-top:1px solid #1A2540;color:#E6ECF5;font-weight:600;width:22%">{_h(r[0])}</td>'
        f'<td style="padding:10px 0;border-top:1px solid #1A2540"><b style="color:#E6ECF5">{_h(r[2])}</b> {_h(r[3])}'
        f'<br><span style="font-size:13px;color:#8995AD">{_h(r[4])}, {_h(r[5].title())}</span></td></tr>' for r in d["rows"])
    src = _h(d["src"].replace("<br>", " "))
    body = (f'<p style="margin:4px 0 18px;font-size:17px;font-weight:700;line-height:1.4;color:#E6ECF5">{_h(d["lead"])}</p>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:14px">{rows}</table>'
            f'<p style="margin:16px 0 0;font-size:12px;color:#8995AD">{src}</p>'
            f'<p style="margin:20px 0 0"><a href="{SITE}/unlocks" style="color:#2EE6C5;font-weight:700">Full unlock calendar</a></p>')
    return f"Unlock Watch, {d['wk']}", _shell(f"Unlock Watch, {d['wk']}", body, d["lead"])


def send(subject: str, html_body: str, test: bool) -> str:
    with _client() as cl:
        if test:
            to = os.getenv("MAIL_TEST_TO", "")
            if not to:
                raise SystemExit("MAIL_TEST_TO não configurado")
            r = cl.post(f"{API}/emails", json={"from": FROM, "to": [to], "subject": "[TEST] " + subject,
                                                 "html": html_body.replace("{{{RESEND_UNSUBSCRIBE_URL}}}", SITE)})
        else:
            segment = os.getenv("RESEND_SEGMENT_ID", "")
            if not segment:
                raise SystemExit("RESEND_SEGMENT_ID não configurado")
            r = cl.post(f"{API}/broadcasts", json={"segment_id": segment, "from": FROM, "subject": subject,
                                                     "html": html_body, "name": subject, "send": True})
    if r.status_code >= 300:
        raise SystemExit(f"Resend recusou ({r.status_code}): {r.text[:300]}")
    return f"{'teste enviado' if test else 'broadcast criado e enviado'}: {subject}"
