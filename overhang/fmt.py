"""Formatação de números para a arte (inglês)."""
from __future__ import annotations

from datetime import date


def num(v: float | None, digits: int = 3) -> str:
    if v is None:
        return "n/a"
    a = abs(v)
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            s = f"{v / div:.{digits}g}"
            return f"{s}{suf}"
    return f"{v:.{digits}g}"


def usd(v: float | None, digits: int = 3) -> str:
    if v is None:
        return "n/a"
    return "$" + num(v, digits)


def pct(v: float | None) -> str:
    if v is None:
        return "n/a"
    return f"{v:.1f}%" if abs(v) < 100 else f"{v:.0f}%"


def day(d: date) -> str:
    return d.strftime("%b ") + str(d.day) + d.strftime(", %Y")


def short_day(d: date) -> str:
    return d.strftime("%b ") + str(d.day)
