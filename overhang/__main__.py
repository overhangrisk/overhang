"""CLI: python -m overhang run | unlock-watch"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

from .config import ROOT


def _telegram(alerts: list[dict]) -> str:
    import os
    from .http import Http
    tok, chat = os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CHAT_ID", "")
    if not alerts:
        return "sem alertas novos"
    if not (tok and chat):
        return f"{len(alerts)} alertas novos; Telegram não configurado"
    http = Http(cache_ttl=0, min_interval=1.0)
    sent = 0
    for al in alerts:
        text = al["message"] + "\n\nAll alerts: overhangrisk.com/alerts · Not financial advice."
        try:
            http.request("POST", f"https://api.telegram.org/bot{tok}/sendMessage",
                         json_body={"chat_id": chat, "text": text, "disable_web_page_preview": True}, cache=False)
            sent += 1
        except Exception:  # noqa: BLE001  (não imprimir a URL: ela contém o token)
            pass
    return f"{sent} de {len(alerts)} alertas enviados ao Telegram"


def main() -> None:
    ap = argparse.ArgumentParser(prog="overhang")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="coleta, calcula os sinais e gera as fichas")
    r.add_argument("--tokens", default="all", help="all ou lista: TRUMP,PUMP")
    r.add_argument("--date", default=None, help="YYYY-MM-DD (padrão: hoje UTC)")
    r.add_argument("--no-render", action="store_true")
    w = sub.add_parser("unlock-watch", help="gera o Unlock Watch da semana")
    w.add_argument("--week", default=None, help="segunda-feira YYYY-MM-DD (padrão: próxima segunda)")
    w.add_argument("--no-render", action="store_true")
    n = sub.add_parser("notify", help="envia os alertas novos do dia ao Telegram (se configurado)")
    n.add_argument("--date", default=None)
    v = sub.add_parser("watch", help="vigia de hora em hora: carteiras do time e empréstimos")
    v.add_argument("--tokens", default="all")
    g = sub.add_parser("alerts-merged", help="junta alertas da rodada diária e do vigia (para o site)")
    g.add_argument("--out", default="out/alerts_merged.json")
    m = sub.add_parser("mail", help="lista de e-mail (Resend): sync, preview ou send; envio só manual")
    m.add_argument("action", choices=["sync", "preview", "send"])
    m.add_argument("--kind", choices=["card", "watch"], default="card")
    m.add_argument("--symbol", default=None, help="token do card, ex.: WET")
    m.add_argument("--week", default=None, help="segunda-feira do Unlock Watch, YYYY-MM-DD")
    m.add_argument("--test", action="store_true", help="manda só para MAIL_TEST_TO")
    a = ap.parse_args()

    out_root = ROOT / "out"
    if a.cmd == "run":
        from .pipeline import run
        syms = None if a.tokens == "all" else [s.strip() for s in a.tokens.split(",")]
        d = date.fromisoformat(a.date) if a.date else date.today()
        out = run(syms, d, out_root, render=not a.no_render)
        print(f"ok: {out}")
        print((out / "review.md").read_text())
    elif a.cmd == "mail":
        from . import mail
        if a.action == "sync":
            print(mail.sync())
            return
        if a.kind == "card":
            if not a.symbol:
                raise SystemExit("--symbol é obrigatório para o card")
            subject, body = mail.card_email(a.symbol)
        else:
            if not a.week:
                raise SystemExit("--week é obrigatório para o Unlock Watch")
            subject, body = mail.watch_email(a.week)
        if a.action == "preview":
            f = out_root / "mail_preview.html"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body)
            print(f"{subject}\nprévia em {f}")
            return
        if not a.test:
            print(mail.sync())
        print(mail.send(subject, body, a.test))
    elif a.cmd == "notify":
        import json
        d = a.date or date.today().isoformat()
        f = out_root / d / "alerts_new.json"
        print(_telegram(json.loads(f.read_text()) if f.exists() else []))
    elif a.cmd == "watch":
        from . import watch
        syms = None if a.tokens == "all" else [s.strip() for s in a.tokens.split(",")]
        fresh = watch.run(syms)
        print(f"{len(fresh)} alertas novos do vigia")
        for al in fresh:
            print(" ", al["message"])
        print(_telegram(fresh))
    elif a.cmd == "alerts-merged":
        import json
        from . import watch
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(watch.merged(), indent=2, ensure_ascii=False))
        print(f"alertas juntos em {a.out}")
    else:
        from .pipeline import unlock_watch
        if a.week:
            monday = date.fromisoformat(a.week)
        else:
            t = date.today()
            monday = t + timedelta(days=(7 - t.weekday()) % 7)
        out = unlock_watch(monday, out_root, render=not a.no_render)
        print(f"ok: {out}")


if __name__ == "__main__":
    main()
