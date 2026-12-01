"""Check the golden set against the recorded fixtures.

    uv run --group eval python evals/validate_golden.py

Every expected value must resolve, and for fact cases the expected number must
appear in the output of the tool the case expects (otherwise no model could
answer correctly). Run it after re-recording the fixtures.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from evals.run import BASE, _fixture_response  # noqa: E402
from evals.scoring import _flatten_numbers, expected_value, resolve_path, route_name  # noqa: E402

# Arguments used to fetch the evidence for each tool (a sensible call for the question).
EVIDENCE_ARGS = {
    "get_network_overview": {},
    "get_data_quality": {},
    "get_alerts": {"limit": 100},
    "get_live_vehicles": {"limit": 300},
}


async def tool_numbers(client: Any, tool: str, args: dict[str, Any]) -> set[float]:
    res = await client.call_tool(tool, args)
    payload = res.structured_content if res.structured_content is not None else res.data
    out: set[float] = set()
    _flatten_numbers(payload, out)
    return out


async def main() -> None:
    import respx
    from fastmcp import Client

    from kfg_mcp import server
    from kfg_mcp.client import KfgApi
    from kfg_mcp.config import Settings

    cases = yaml.safe_load((ROOT / "evals" / "golden.yaml").read_text())
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate case ids"
    bad = 0
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        router.get(url__regex=r"/api/.*").mock(side_effect=_fixture_response)
        server.set_api(KfgApi(Settings(api_base=BASE, retries=0)))
        async with Client(server.mcp) as client:
            for c in cases:
                shown: list[str] = []
                try:
                    if c["kind"] == "fact":
                        for f in c.get("facts", []):
                            alts = f.get("any_of", [f])
                            vals = [expected_value(a) for a in alts]
                            shown.append("/".join(f"{v:g}" for v in vals))
                            tools = c.get("expect_tools") or c.get("expect_tools_any") or []
                            found = False
                            for t in tools:
                                args = dict(EVIDENCE_ARGS.get(t, {}))
                                if t in ("get_line_report", "get_live_vehicles", "get_alerts"):
                                    route = (c.get("require_args", {}).get(t, {}).get("route") or [None])[-1]
                                    route = route or next(
                                        (a.get("route") for a in alts if a.get("route")), None
                                    )
                                    if route is None and t == "get_line_report":
                                        route = (
                                            alts[0]["path"].split(".")[0].removeprefix("line_").split("|")[0]
                                        )
                                    if route:
                                        args["route"] = route
                                nums = await tool_numbers(client, t, args)
                                if any(round(v, 1) in nums for v in vals):
                                    found = True
                            if not found:
                                raise AssertionError(f"expected {vals} not in tool output of {tools}")
                    elif c["kind"] == "lookup":
                        shown += [route_name(str(resolve_path(x["path"]))) for x in c.get("lines", [])]
                        shown += [str(resolve_path(p)) for p in c.get("text_paths", [])]
                        shown += [str(x) for x in c.get("expect_text", []) + c.get("expect_text_any", [])]
                    print(f"OK   {c['id']:<40} {', '.join(shown)}")
                except Exception as e:  # noqa: BLE001
                    bad += 1
                    print(f"FAIL {c['id']:<40} {e}")
    print(f"\n{len(cases)} cases, {bad} failing")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    asyncio.run(main())
