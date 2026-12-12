"""Record the API responses the tests and the eval run against.

    uv run python scripts/record_fixtures.py

Fetches the network-level endpoints and a fixed set of lines from the live
Budapest Transit Delays API into tests/fixtures/, and writes the recording time to
tests/fixtures/RECORDED_AT. The golden set points into these files, so the
expected values follow the recording automatically. Record in daytime: at
night many lines have no hourly or stop-level data yet.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
BASE = "https://kesesfigyelo.armands.dev/api"
ENDPOINTS = ["status", "overview", "alerts", "map", "routes", "quality"]
# Lines by route id (short names are not unique, e.g. "6" is also a replacement service):
# trams 4, 6, 4-6 (4 and 6 currently run combined) and 2, buses 7 and 105, night bus 907A, metro M2.
LINES = {
    "4": "3040",
    "6": "3060",
    "4-6": "3046",
    "2": "3020",
    "7": "0070",
    "105": "1050",
    "907A": "9071",
    "M2": "5200",
}


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=BASE, timeout=30, headers={"User-Agent": "kesesfigyelo-mcp-fixtures"}) as c:
        for ep in ENDPOINTS:
            r = c.get(f"/{ep}")
            r.raise_for_status()
            (FIXTURES / f"{ep}.json").write_text(json.dumps(r.json(), ensure_ascii=False, indent=1) + "\n")
            print(f"{ep:10} {len(r.content):>9} bytes")
        routes = json.loads((FIXTURES / "routes.json").read_text())
        for short, rid in LINES.items():
            if routes.get(rid, {}).get("short") != short:
                print(f"line {short}: route id {rid} does not match routes.json, skipped", file=sys.stderr)
                continue
            r = c.get(f"/line/{rid}")
            r.raise_for_status()
            d = r.json()
            (FIXTURES / f"line_{rid}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n")
            print(
                f"line {short:5} ({rid}): hours={len(d.get('hours', []))} days={len(d.get('days', []))} "
                f"stops={len(d.get('stops', []))} minutes={len(d.get('minutes', []))}"
            )
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    (FIXTURES / "RECORDED_AT").write_text(f"rögzítve: {stamp}\n")
    print("recorded at", stamp)


if __name__ == "__main__":
    main()
