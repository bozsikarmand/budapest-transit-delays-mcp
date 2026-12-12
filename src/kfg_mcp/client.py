"""Small async client for the public, read-only Budapest Transit Delays v3 JSON API.

Responses are cached in memory with a short TTL per endpoint, so a chatty
LLM session does not hammer the API (the upstream data changes at most once
a minute anyway).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from .config import Settings

# TTL per endpoint prefix, in seconds (mirrors the Worker's own cache).
_TTL: dict[str, float] = {
    "routes": 3600,
    "map": 30,
    "line/": 300,
    "alerts": 120,
}
_DEFAULT_TTL = 60.0


class KfgApiError(RuntimeError):
    """The API could not be reached or returned an error."""


class KfgApi:
    def __init__(self, settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings or Settings.from_env()
        self._client = httpx.AsyncClient(
            base_url=self.settings.api_base,
            timeout=self.settings.timeout_s,
            headers={"User-Agent": self.settings.user_agent, "Accept": "application/json"},
            transport=transport,
        )
        self._cache: dict[str, tuple[float, Any]] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def _ttl(path: str) -> float:
        for prefix, ttl in _TTL.items():
            if path.startswith(prefix):
                return ttl
        return _DEFAULT_TTL

    async def get(self, path: str) -> Any:
        """GET /api/{path} with TTL cache and retries on transient errors."""
        now = time.monotonic()
        hit = self._cache.get(path)
        if hit and hit[0] > now:
            return hit[1]
        async with self._lock:
            last_error: Exception | None = None
            for attempt in range(self.settings.retries + 1):
                try:
                    r = await self._client.get(f"/api/{path}")
                except httpx.TransportError as e:
                    last_error = e
                else:
                    if r.status_code == 200:
                        data = r.json()
                        self._cache[path] = (time.monotonic() + self._ttl(path), data)
                        return data
                    if r.status_code < 500:
                        raise KfgApiError(f"API returned {r.status_code} for /api/{path}")
                    last_error = KfgApiError(f"API returned {r.status_code} for /api/{path}")
                if attempt < self.settings.retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
            raise KfgApiError(f"Budapest Transit Delays API unavailable: {last_error}")

    async def aclose(self) -> None:
        await self._client.aclose()
