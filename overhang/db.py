"""Histórico diário em SQLite, para calcular variações de 30 dias sem API paga."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

from .config import ROOT

DB_PATH = ROOT / "data" / "overhang.db"


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute(
        """CREATE TABLE IF NOT EXISTS snapshots(
            day TEXT, symbol TEXT, metric TEXT, value REAL, source TEXT,
            PRIMARY KEY(day, symbol, metric))"""
    )
    return con


def save(con: sqlite3.Connection, day: date, symbol: str, metric: str, value: float | None, source: str) -> None:
    if value is None:
        return
    con.execute("INSERT OR REPLACE INTO snapshots VALUES(?,?,?,?,?)", (day.isoformat(), symbol, metric, value, source))
    con.commit()


def value_on_or_before(con: sqlite3.Connection, symbol: str, metric: str, day: date, max_gap_days: int = 3):
    """Valor mais recente até `day`, aceitando no máximo `max_gap_days` de distância."""
    row = con.execute(
        "SELECT day, value FROM snapshots WHERE symbol=? AND metric=? AND day<=? ORDER BY day DESC LIMIT 1",
        (symbol, metric, day.isoformat()),
    ).fetchone()
    if not row:
        return None
    d = date.fromisoformat(row[0])
    if (day - d) > timedelta(days=max_gap_days):
        return None
    return row[1]


def series(con: sqlite3.Connection, symbol: str, metric: str, since: date) -> list[tuple[date, float]]:
    rows = con.execute(
        "SELECT day, value FROM snapshots WHERE symbol=? AND metric=? AND day>=? ORDER BY day",
        (symbol, metric, since.isoformat()),
    ).fetchall()
    return [(date.fromisoformat(d), v) for d, v in rows]
