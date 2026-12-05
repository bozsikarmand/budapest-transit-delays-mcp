"""Offline mode (--offline / KFG_FIXTURES): tools answer from recorded fixtures."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from kfg_mcp import server
from kfg_mcp.offline import DEFAULT_FIXTURES, offline_api
from kfg_mcp.server import mcp


@pytest.fixture
async def offline() -> AsyncIterator[None]:
    client = offline_api()
    server.set_api(client)
    yield
    await client.aclose()


def test_default_fixtures_are_the_recorded_test_fixtures() -> None:
    assert Path(__file__).parent / "fixtures" == DEFAULT_FIXTURES


def test_missing_fixtures_directory_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        offline_api(tmp_path)


@pytest.mark.usefixtures("offline")
async def test_tools_answer_from_fixtures() -> None:
    async with Client(mcp) as client:
        overview = await client.call_tool("get_network_overview", {"top": 3})
        routes = await client.call_tool("find_routes", {"query": "6", "vehicle_type": "tram"})
    assert overview.data is not None or overview.content
    assert routes.content


@pytest.mark.usefixtures("offline")
async def test_unrecorded_line_is_a_tool_error() -> None:
    async with Client(mcp) as client:
        with pytest.raises(ToolError):
            await client.call_tool("get_line_report", {"route": "9999"})
