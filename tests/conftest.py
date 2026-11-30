"""Serve the recorded API responses in tests/fixtures/ instead of the live API."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import respx

from kfg_mcp import server
from kfg_mcp.client import KfgApi
from kfg_mcp.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://kfg.test"


def _fixture_response(request: httpx.Request) -> httpx.Response:
    path = request.url.path.removeprefix("/api/")
    f = FIXTURES / (path.replace("/", "_") + ".json")
    if not f.exists():
        return httpx.Response(404, json={"error": "not found"})
    return httpx.Response(200, json=json.loads(f.read_text()))


@pytest.fixture
async def recorded_api() -> AsyncIterator[respx.MockRouter]:
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        router.get(url__regex=r"/api/.*").mock(side_effect=_fixture_response)
        client = KfgApi(Settings(api_base=BASE, retries=0))
        server.set_api(client)
        yield router
        await client.aclose()
