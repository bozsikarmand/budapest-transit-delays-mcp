"""Budapest Transit Delays MCP server: read-only tools over the public v3 JSON API.

Units and conventions used in every tool result:
- delays are in minutes (rounded to 0.1); negative values mean "early";
- "late" counts observations that were at least 5 minutes late;
- times carry both UTC and Europe/Budapest representations where relevant.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from .client import KfgApi, KfgApiError

BUDAPEST = ZoneInfo("Europe/Budapest")

VehicleType = Literal["tram", "metro", "rail", "bus", "ferry", "trolleybus", "suburban_rail"]
_GTFS_TYPE: dict[int, VehicleType] = {
    0: "tram",
    1: "metro",
    2: "rail",
    3: "bus",
    4: "ferry",
    11: "trolleybus",
    109: "suburban_rail",
}

READ_ONLY = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=True)

mcp: FastMCP = FastMCP(
    "kesesfigyelo",
    instructions=(
        "Read-only access to Budapest Transit Delays, a Budapest public transport reliability "
        "monitor (BKK GTFS-Realtime, collected every minute). Use find_routes to turn a line name "
        "such as '6' or '907A' into a route; then get_line_report for its delays. Delays are in "
        "minutes; 'late' means at least 5 minutes late. Never invent numbers: if a tool returns no "
        "data for a period, say so."
    ),
)

_api: KfgApi | None = None


def api() -> KfgApi:
    global _api
    if _api is None:
        _api = KfgApi()
    return _api


def set_api(client: KfgApi) -> None:
    """Inject a client (used by tests and the eval runner)."""
    global _api
    _api = client


async def _get(path: str) -> Any:
    try:
        return await api().get(path)
    except KfgApiError as e:
        raise ToolError(str(e)) from e


def _min(seconds: float | int | None) -> float | None:
    return None if seconds is None else round(seconds / 60, 1)


def _type_name(gtfs_type: int) -> str:
    return _GTFS_TYPE.get(gtfs_type, "other")


async def _routes() -> dict[str, dict[str, Any]]:
    data = await _get("routes")
    routes = data.get("routes", data) if isinstance(data, dict) else {}
    return routes if isinstance(routes, dict) else {}


def _route_view(route_id: str, info: dict[str, Any] | None) -> dict[str, Any]:
    if not info:
        return {"route_id": route_id, "name": None, "type": None}
    return {
        "route_id": route_id,
        "name": info.get("short") or None,
        "type": _type_name(int(info.get("type", -1))),
    }


async def _resolve(route: str, vehicle_type: VehicleType | None) -> tuple[str, dict[str, Any]]:
    routes = await _routes()
    q = route.strip()
    if q in routes:
        return q, routes[q]
    matches = [
        (rid, info)
        for rid, info in routes.items()
        if str(info.get("short", "")).casefold() == q.casefold()
        and (vehicle_type is None or _type_name(int(info.get("type", -1))) == vehicle_type)
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ToolError(f"No route named '{route}'. Use find_routes to search.")
    options = ", ".join(f"{rid} ({_type_name(int(i.get('type', -1)))})" for rid, i in matches)
    raise ToolError(f"'{route}' is ambiguous: {options}. Pass vehicle_type or a route_id.")


def _stats(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "observations": row.get("n"),
        "avg_delay_min": _min(row.get("avg")),
        "median_delay_min": _min(row.get("med")),
        "p90_delay_min": _min(row.get("p90")),
        "max_delay_min": _min(row.get("max")),
        "late_count": row.get("late"),
        "vehicles": row.get("veh"),
    }


@mcp.tool(annotations=READ_ONLY)
async def find_routes(
    query: str | None = None, vehicle_type: VehicleType | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    """Search lines by name (e.g. '6', '907A', 'M2') and/or vehicle type.

    Exact name matches come first, then prefix matches. Returns route_id, name and type.
    """
    routes = await _routes()
    q = (query or "").strip().casefold()
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for rid, info in routes.items():
        if vehicle_type and _type_name(int(info.get("type", -1))) != vehicle_type:
            continue
        name = str(info.get("short", "")).casefold()
        if not q:
            rank = 2
        elif name == q or rid.casefold() == q:
            rank = 0
        elif name.startswith(q):
            rank = 1
        else:
            continue
        scored.append((rank, name, {"route_id": rid, **_route_view(rid, info)}))
    scored.sort(key=lambda t: (t[0], len(t[1]), t[1]))
    return [s[2] for s in scored[: max(1, min(limit, 100))]]


@mcp.tool(annotations=READ_ONLY)
async def get_network_overview(top: int = 10) -> dict[str, Any]:
    """Current network snapshot: median delay, how many lines/vehicles are observed,
    the most delayed lines in the latest minute, and the hourly network trend.

    `lines_late` is the number of lines whose median is at least 5 minutes late.
    `hourly_trend_utc` rows have `median_delay_min`, `late_count` and `observations`.

    Every summary row (line, day or hour) has: `observations` (delay readings), `avg_delay_min`,
    `median_delay_min`, `p90_delay_min` (90th percentile), `max_delay_min`, `late_count`
    (readings at least 5 minutes late) and `vehicles`.
    """
    data = await _get("overview")
    routes = await _routes()
    k = data.get("kpis", {})

    def line(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        rid = str(row.get("route"))
        return {**_route_view(rid, routes.get(rid)), **_stats(row)}

    return {
        "as_of_utc": data.get("perc"),
        "collector_uptime_pct": data.get("uptime"),
        "network_median_delay_min": _min(k.get("halozati_med")),
        "lines_observed": k.get("jaratok_szama"),
        "lines_late": k.get("kesesben"),
        "vehicles_on_lines": k.get("jarmuvek"),
        "active_alerts": k.get("riasztasok"),
        "most_delayed": [line(r) for r in (data.get("top_kesettek") or [])[: max(1, min(top, 15))]],
        "least_delayed": line(k.get("legjobb")),
        "hourly_trend_utc": [
            {
                "hour_utc": t.get("ora"),
                "median_delay_min": _min(t.get("med")),
                "late_count": t.get("late"),
                "observations": t.get("n"),
            }
            for t in data.get("trend") or []
        ],
    }


@mcp.tool(annotations=READ_ONLY)
async def get_line_report(
    route: str, vehicle_type: VehicleType | None = None, days: int = 7, hours: int = 6
) -> dict[str, Any]:
    """Delay report for one line: daily summaries, recent hourly summaries with the stops
    where delays accumulated most, and today's per-minute medians.

    `route` may be a line name ('6', '907A') or a route_id ('3060'). `days` (max 30) and
    `hours` (max 72) set how many daily and hourly rows are returned, newest first; each
    hourly row lists its top 3 delay stops.

    `daily` rows are per UTC day (`day_utc`, newest first); `hourly` rows have `hour_utc` and
    `hour_budapest`; `top_delay_stops` give `stop_name`, `avg_delay_min` and `observations`.

    Every summary row (line, day or hour) has: `observations` (delay readings), `avg_delay_min`,
    `median_delay_min`, `p90_delay_min` (90th percentile), `max_delay_min`, `late_count`
    (readings at least 5 minutes late) and `vehicles`.
    """
    rid, info = await _resolve(route, vehicle_type)
    data = await _get(f"line/{rid}")
    stop_names: dict[str, Any] = {}
    if any(h.get("stops") for h in data.get("hours") or []):
        stop_names = (await _get("map")).get("stops") or {}

    def hour_row(h: dict[str, Any]) -> dict[str, Any]:
        utc = datetime.fromisoformat(f"{h['day']}T{int(h['hour']):02d}:00:00+00:00")
        stops = [
            {
                "stop_id": str(s.get("stop")),
                "stop_name": (stop_names.get(str(s.get("stop"))) or {}).get("name"),
                "avg_delay_min": _min((s.get("sum") or 0) / s["n"]) if s.get("n") else None,
                "observations": s.get("n"),
            }
            for s in (h.get("stops") or [])[:3]
        ]
        return {
            "day_utc": h["day"],
            "hour_utc": int(h["hour"]),
            "hour_budapest": utc.astimezone(BUDAPEST).strftime("%Y-%m-%d %H:00"),
            **_stats(h),
            "top_delay_stops": stops,
        }

    minutes = data.get("minutes") or []
    with_data = [m for m in minutes if m.get("med") is not None]
    return {
        "route": _route_view(rid, info),
        "daily": [
            {"day_utc": d["day"], **_stats(d)} for d in (data.get("days") or [])[: max(1, min(days, 30))]
        ],
        "hourly": [hour_row(h) for h in (data.get("hours") or [])[: max(1, min(hours, 72))]],
        "today_minutes": {
            "minutes_reported": len(minutes),
            "minutes_with_data": len(with_data),
            "latest": (
                {"time_utc": with_data[-1]["t"], "median_delay_min": _min(with_data[-1]["med"])}
                if with_data
                else None
            ),
        },
        "note": "Empty daily/hourly lists mean no data was collected or aggregated for that period.",
    }


@mcp.tool(annotations=READ_ONLY)
async def get_alerts(route: str | None = None, limit: int = 20) -> dict[str, Any]:
    """Service alerts recorded today (newest first), optionally filtered by line name or route_id.

    `total` is the number of matching alerts today; `alerts` lists at most `limit` of them."""
    alerts = await _get("alerts")
    wanted: set[str] | None = None
    if route:
        rid, _ = await _resolve(route, None)
        wanted = {rid}
    out = []
    for a in alerts or []:
        rs = [str(r) for r in a.get("routes") or []]
        if wanted and not wanted.intersection(rs):
            continue
        out.append({"seen_at_utc": a.get("seen_at"), "routes": rs, "header": a.get("header")})
    return {"total": len(out), "alerts": out[: max(1, min(limit, 100))]}


@mcp.tool(annotations=READ_ONLY)
async def get_live_vehicles(route: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Vehicles currently reporting a position. Without `route`: counts per line.
    With `route`: the positions of that line's vehicles."""
    data = await _get("map")
    vehicles = data.get("vehicles") or []
    if route:
        rid, info = await _resolve(route, None)
        mine = [v for v in vehicles if str(v.get("route")) == rid]
        return {
            "as_of_utc": data.get("perc"),
            "route": _route_view(rid, info),
            "count": len(mine),
            "vehicles": [
                {"vehicle_id": v.get("vid"), "lat": v.get("lat"), "lon": v.get("lon")}
                for v in mine[: max(1, min(limit, 200))]
            ],
        }
    routes = await _routes()
    counts: dict[str, int] = {}
    unassigned = 0
    for v in vehicles:
        rid = str(v.get("route") or "")
        if not rid:
            unassigned += 1  # position without a trip (e.g. returning to depot)
            continue
        counts[rid] = counts.get(rid, 0) + 1
    top = sorted(counts.items(), key=lambda kv: -kv[1])[: max(1, min(limit, 200))]
    listed = sum(n for _, n in top)
    return {
        "as_of_utc": data.get("perc"),
        "total_vehicles": len(vehicles),
        "vehicles_without_line": unassigned,
        "lines_total": len(counts),
        # by_line is cut at `limit`; these counts keep the totals explainable
        "lines_not_listed": len(counts) - len(top),
        "vehicles_on_unlisted_lines": len(vehicles) - unassigned - listed,
        "by_line": [{**_route_view(rid, routes.get(rid)), "vehicles": n} for rid, n in top],
    }


@mcp.tool(annotations=READ_ONLY)
async def get_data_quality() -> dict[str, Any]:
    """How trustworthy the data is right now: collector uptime over 24 hours, feed fetch
    results, schedule-resolution rate and upstream API health probes."""
    q = await _get("quality")
    status = await _get("status")
    up = q.get("uzemido_24h") or {}
    return {
        "collector_last_minute_utc": status.get("minute"),
        "uptime_24h": {
            "minutes": up.get("n"),
            "ok": up.get("ok"),
            "pct": round(100 * up["ok"] / up["n"], 1) if up.get("n") else None,
        },
        "fetch_results_24h": {r.get("result"): r.get("n") for r in q.get("fetch_24h") or []},
        "schedule_resolution": [
            {"hour": r.get("ora"), "resolved_pct": r.get("arany"), "observations": r.get("total")}
            for r in q.get("feloldas") or []
        ],
        "upstream_probes": [
            {
                "service": p.get("service"),
                "ok": bool(p.get("ok")),
                "latency_ms": p.get("latency_ms"),
                "at_utc": p.get("created_at"),
            }
            for p in (q.get("probe") or [])[:8]
        ],
        "now_utc": datetime.now(UTC).strftime("%Y-%m-%d %H:%M"),
    }
