"""kesesfigyelo-mcp specifics for mcp-grounded-evals: offline data source, computes, route names.

The generic parts (running the model, scoring, caching, reports) live in mcp-grounded-evals; this
module only knows about this server.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from kfg_mcp import server
from kfg_mcp.offline import offline_api


@contextmanager
def setup() -> Iterator[None]:
    """The tools answer from the recorded fixtures (tests/fixtures) instead of the live API."""
    server.set_api(offline_api())
    yield


COMPUTES = {
    # vehicles of one route in the map fixture
    "count_route": lambda raw, fact: float(sum(1 for x in raw if x.get("route") == fact["route"])),
    # alerts that mention one route
    "count_alerts_route": lambda raw, fact: float(
        sum(1 for x in raw if fact["route"] in (x.get("routes") or []))
    ),
    "uptime_pct": lambda raw, fact: round(100 * raw["ok"] / raw["n"], 1),
    "length_with_route": lambda raw, fact: float(sum(1 for x in raw if x.get("route"))),
}


def display_name(value: str, reference: Any) -> str:
    """A route id is written as its short name (3060 -> 4-6)."""
    info = reference.load("routes").get(str(value), {})
    return str(info.get("short") or value)


# Arguments used to fetch the evidence for each tool when validating the golden set.
_DEFAULT_ARGS = {
    "get_network_overview": {},
    "get_data_quality": {},
    "get_alerts": {"limit": 100},
    "get_live_vehicles": {"limit": 300},
}


def evidence_args(case: dict[str, Any], tool: str) -> dict[str, Any]:
    args: dict[str, Any] = dict(_DEFAULT_ARGS.get(tool, {}))
    if tool in ("get_line_report", "get_live_vehicles", "get_alerts"):
        alts = [a for f in case.get("facts", []) for a in f.get("any_of", [f])]
        route = (case.get("require_args", {}).get(tool, {}).get("route") or [None])[-1]
        route = route or next((a.get("route") for a in alts if a.get("route")), None)
        if route is None and tool == "get_line_report" and alts:
            route = alts[0]["path"].split(".")[0].removeprefix("line_").split("|")[0]
        if route:
            args["route"] = route
    return args
