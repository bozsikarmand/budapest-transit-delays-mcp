"""Tool-layer tests against the recorded fixtures (no network, no LLM)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from kfg_mcp.server import mcp

pytestmark = pytest.mark.usefixtures("recorded_api")


async def call(name: str, args: dict[str, Any] | None = None) -> Any:
    async with Client(mcp) as client:
        result = await client.call_tool(name, args or {})
    return result.data if result.data is not None else json.loads(result.content[0].text)


async def test_tools_are_registered_read_only() -> None:
    async with Client(mcp) as client:
        tools = await client.list_tools()
    names = {t.name for t in tools}
    assert names == {
        "find_routes",
        "get_network_overview",
        "get_line_report",
        "get_alerts",
        "get_live_vehicles",
        "get_data_quality",
    }
    assert all(t.annotations and t.annotations.readOnlyHint for t in tools)


async def test_find_routes_exact_name_first() -> None:
    rows = await call("find_routes", {"query": "6", "vehicle_type": "tram"})
    assert rows[0]["name"] == "6"
    assert rows[0]["route_id"] == "3060"
    assert rows[0]["type"] == "tram"


async def test_find_routes_by_type_only() -> None:
    rows = await call("find_routes", {"vehicle_type": "metro", "limit": 10})
    assert rows and all(r["type"] == "metro" for r in rows)


async def test_line_report_resolves_name_and_converts_to_minutes() -> None:
    report = await call("get_line_report", {"route": "907A"})
    assert report["route"] == {"route_id": "9071", "name": "907A", "type": "bus"}
    assert report["hourly"], "fixture has hourly rows for 9071"
    h = report["hourly"][0]
    assert {"day_utc", "hour_utc", "hour_budapest", "median_delay_min", "late_count"} <= h.keys()


async def test_line_report_empty_periods_are_explicit() -> None:
    report = await call("get_line_report", {"route": "3060"})
    assert report["route"]["name"] == "6"
    assert isinstance(report["daily"], list)
    assert "note" in report


async def test_unknown_route_is_a_tool_error() -> None:
    with pytest.raises(ToolError, match="No route named"):
        await call("get_line_report", {"route": "nincs-ilyen"})


async def test_network_overview_shape() -> None:
    ov = await call("get_network_overview", {"top": 3})
    assert ov["as_of_utc"]
    assert len(ov["most_delayed"]) <= 3
    assert all("name" in r and "median_delay_min" in r for r in ov["most_delayed"])


async def test_live_vehicles_counts_and_filter() -> None:
    allv = await call("get_live_vehicles", {"limit": 200})
    assert (
        allv["total_vehicles"]
        == sum(r["vehicles"] for r in allv["by_line"])
        + allv["vehicles_on_unlisted_lines"]
        + allv["vehicles_without_line"]
    )
    assert allv["lines_total"] == len(allv["by_line"]) + allv["lines_not_listed"]
    assert all(r["route_id"] for r in allv["by_line"])
    line = allv["by_line"][0]
    one = await call("get_live_vehicles", {"route": line["route_id"]})
    assert one["count"] == line["vehicles"]


async def test_data_quality_shape() -> None:
    dq = await call("get_data_quality")
    assert dq["collector_last_minute_utc"]
    assert dq["uptime_24h"]["minutes"] is not None


async def test_api_failure_becomes_tool_error(recorded_api: Any) -> None:
    recorded_api.routes.clear()
    recorded_api.get(url__regex=r"/api/.*").mock(return_value=httpx.Response(503))
    from kfg_mcp import server

    server.api()._cache.clear()
    with pytest.raises(ToolError, match="unavailable|503"):
        await call("get_alerts")


async def test_alerts_report_total_beyond_limit() -> None:
    res = await call("get_alerts", {"limit": 5})
    assert res["total"] >= len(res["alerts"])
    assert len(res["alerts"]) <= 5
