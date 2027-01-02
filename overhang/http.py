"""Cliente HTTP com retry, backoff e cache em disco (para respeitar limites das camadas grátis)."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import httpx

from .config import ROOT

CACHE_DIR = ROOT / "data" / "http_cache"


class HttpError(Exception):
    pass


class Http:
    def __init__(self, cache_ttl: int = 3600, min_interval: float = 0.0, offline_fixtures: Path | None = None):
        self.cache_ttl = cache_ttl
        self.min_interval = min_interval
        self._last = 0.0
        self.fixtures = offline_fixtures
        self.client = httpx.Client(timeout=30, headers={"User-Agent": "overhang-pipeline/0.1"})
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _key(self, method: str, url: str, payload: Any) -> str:
        raw = json.dumps([method, url, payload], sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    def request(self, method: str, url: str, *, params: dict | None = None, json_body: Any = None,
                cache: bool = True, redact: tuple[str, ...] = ()) -> Any:
        # chave de cache sem segredos
        safe_params = {k: ("***" if k in redact else v) for k, v in (params or {}).items()}
        key = self._key(method, url, [safe_params, json_body])
        if self.fixtures is not None:
            fp = self.fixtures / f"{key}.json"
            if not fp.exists():
                raise HttpError(f"fixture ausente para {method} {url} {safe_params} {json_body} -> {fp.name}")
            return json.loads(fp.read_text())
        cp = CACHE_DIR / f"{key}.json"
        if cache and cp.exists() and time.time() - cp.stat().st_mtime < self.cache_ttl:
            return json.loads(cp.read_text())
        last_err = None
        for attempt in range(4):
            wait = self.min_interval - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                self._last = time.time()
                r = self.client.request(method, url, params=params, json=json_body)
                if r.status_code == 429 or r.status_code >= 500:
                    raise HttpError(f"HTTP {r.status_code}")
                r.raise_for_status()
                data = r.json()
                if cache:
                    cp.write_text(json.dumps(data))
                return data
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(2 ** attempt)
        raise HttpError(f"{method} {url} falhou: {last_err}")

    def get(self, url: str, **kw) -> Any:
        return self.request("GET", url, **kw)

    def post(self, url: str, json_body: Any, **kw) -> Any:
        return self.request("POST", url, json_body=json_body, **kw)
