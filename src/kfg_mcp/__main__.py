"""Entry point: `kesesfigyelo-mcp` (stdio) or `kesesfigyelo-mcp --http [--port 8000]`.

Add `--offline` (or set `KFG_FIXTURES=/path/to/fixtures`) to serve the recorded
API responses instead of the live API.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import server
from .server import mcp


def main() -> None:
    parser = argparse.ArgumentParser(prog="kesesfigyelo-mcp")
    parser.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="serve recorded fixtures (KFG_FIXTURES, default tests/fixtures) instead of the live API",
    )
    args = parser.parse_args()

    fixtures_env = os.environ.get("KFG_FIXTURES")
    if args.offline or fixtures_env:
        from .offline import DEFAULT_FIXTURES, offline_api, recorded_at

        directory = Path(fixtures_env) if fixtures_env else DEFAULT_FIXTURES
        try:
            server.set_api(offline_api(directory))
        except FileNotFoundError as e:
            parser.error(str(e))
        # stderr only: stdout is the MCP stdio channel.
        when = recorded_at(directory) or "unknown date"
        print(f"kesesfigyelo-mcp: offline mode, fixtures from {directory} ({when})", file=sys.stderr)

    if args.http:
        mcp.run(transport="http", host=args.host, port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
