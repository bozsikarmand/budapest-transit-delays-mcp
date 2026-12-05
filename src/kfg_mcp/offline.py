"""Offline mode: answer from recorded API responses instead of the live API.

`/api/line/3060` is served from `<dir>/line_3060.json`, `/api/routes` from
`<dir>/routes.json`, and so on (the layout written by scripts/record_fixtures.py).
Anything that was not recorded returns 404, which the tools report as an error.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from .client import KfgApi
from .config import Settings

# tests/fixtures of a source checkout (uv run / uv run --directory).
DEFAULT_FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
OFFLINE_BASE = "https://kfg.offline"


def fixtures_transport(directory: Path) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.removeprefix("/api/").replace("/", "_") + ".json"
        f = directory / name
        if not f.is_file():
            return httpx.Response(404, json={"error": f"not recorded in offline fixtures: {name}"})
        return httpx.Response(200, json=json.loads(f.read_text(encoding="utf-8")))

    return httpx.MockTransport(handler)


def offline_api(directory: Path | None = None) -> KfgApi:
    """A KfgApi client backed by a fixtures directory instead of the network."""
    directory = (directory or DEFAULT_FIXTURES).expanduser().resolve()
    if not (directory / "routes.json").is_file():
        raise FileNotFoundError(f"no recorded fixtures in {directory} (expected routes.json, ...)")
    return KfgApi(Settings(api_base=OFFLINE_BASE, retries=0), transport=fixtures_transport(directory))


def recorded_at(directory: Path | None = None) -> str | None:
    f = (directory or DEFAULT_FIXTURES) / "RECORDED_AT"
    return f.read_text(encoding="utf-8").strip() if f.is_file() else None
