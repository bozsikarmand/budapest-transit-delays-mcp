**English** · [Magyar](README.hu.md)

# Budapest Transit Delays MCP server

[![CI](https://github.com/bozsikarmand/budapest-transit-delays-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/bozsikarmand/budapest-transit-delays-mcp/actions/workflows/ci.yml)

A read-only [Model Context Protocol](https://modelcontextprotocol.io) server that lets an AI assistant answer questions about Budapest public transport reliability, plus an evaluation harness that measures how well different models use it.

The data comes from **Budapest Transit Delays**, a monitor I built that collects BKK GTFS-Realtime feeds every minute and aggregates delays per line, hour and day. Live site: [kesesfigyelo.armands.dev](https://kesesfigyelo.armands.dev); source: [budapest-transit-delays-v3](https://github.com/bozsikarmand/budapest-transit-delays-v3). The server reads only the public JSON API, so it needs no database access and no secrets.

**Status:** active, version 0.1.0, started in November 2026.

```mermaid
flowchart LR
    BKK[BKK GTFS-Realtime] -->|every minute| W[Budapest Transit Delays v3<br/>Cloudflare Workers + D1]
    W -->|public JSON API| M[kesesfigyelo-mcp<br/>FastMCP, Python]
    M -->|stdio or HTTP| C[MCP client<br/>Claude Code, Claude Desktop, …]
    M -->|in-process, recorded fixtures| E[mcp-grounded-evals<br/>Groq, Ollama]
```

## Quick start for reviewers

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Nothing here needs an account or a key.

```bash
git clone https://github.com/bozsikarmand/budapest-transit-delays-mcp.git && cd budapest-transit-delays-mcp
uv sync
uv run pytest                              # 15 tests against recorded fixtures, no network
uv run kesesfigyelo-mcp --offline          # MCP server on stdio, answering from tests/fixtures
uv run kesesfigyelo-mcp                    # MCP server on stdio, live API (kesesfigyelo.armands.dev)
```

To call a tool without an MCP client, use the FastMCP client in-process:

```bash
uv run python -c "
import asyncio
from fastmcp import Client
from kfg_mcp import server
from kfg_mcp.offline import offline_api
server.set_api(offline_api())
async def main():
    async with Client(server.mcp) as c:
        print((await c.call_tool('get_network_overview', {'top': 3})).content[0].text)
asyncio.run(main())"
```

Or browse the tools interactively with the MCP Inspector (needs Node.js):
`npx @modelcontextprotocol/inspector uv run kesesfigyelo-mcp --offline`.

## Tools

| Tool | What it answers |
|---|---|
| `find_routes` | Which line is “6”, “907A” or “M2”? Search by name and vehicle type. |
| `get_network_overview` | Network median delay, most delayed lines right now, hourly trend. |
| `get_line_report` | Daily and hourly delays of one line, the stops where delays accumulate, today’s per-minute medians. |
| `get_alerts` | Service alerts recorded today, optionally for one line. |
| `get_live_vehicles` | Vehicles reporting a position, per line or for one line. |
| `get_data_quality` | Collector uptime, feed fetch results, schedule-resolution rate, upstream health. |

All tools are marked `readOnlyHint`. Conventions in every result: delays in minutes (negative means early), `late` means at least 5 minutes late, times in UTC and Europe/Budapest. When a period has no data, the result says so explicitly, so the model has no reason to guess. The server also passes these rules to the client as MCP instructions.

## Layout

```
src/kfg_mcp/
  __main__.py   entry point: stdio, --http, --offline
  server.py     FastMCP server, the six tools and the server instructions
  client.py     HTTP client for the Budapest Transit Delays API, in-memory TTL cache, retries
  offline.py    serves recorded fixtures instead of the live API
  config.py     settings from environment variables
tests/          pytest tests and recorded API responses (tests/fixtures/)
evals/          golden set, suite and plugin for mcp-grounded-evals, results
scripts/        record_fixtures.py: records new fixtures from the live API
```

## Running it

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run kesesfigyelo-mcp            # stdio
uv run kesesfigyelo-mcp --http     # streamable HTTP on 127.0.0.1:8000 (--host, --port to change)
```

**Claude Code / Claude Desktop** (`.mcp.json` or the Desktop config):

```json
{
  "mcpServers": {
    "kesesfigyelo": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/budapest-transit-delays-mcp", "kesesfigyelo-mcp"]
    }
  }
}
```

### Offline mode

`--offline` (or `KFG_FIXTURES=/path/to/fixtures`) serves the API responses recorded in
`tests/fixtures/` (see `tests/fixtures/RECORDED_AT`) instead of calling the live site, so the
server also works in Claude Desktop when kesesfigyelo.armands.dev is unreachable. The data is
a snapshot: “today” and “right now” mean the recording time, and only the recorded lines
(`line_*.json`) have line reports; other lines return an error.

```json
{
  "mcpServers": {
    "kesesfigyelo-offline": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/budapest-transit-delays-mcp", "kesesfigyelo-mcp", "--offline"]
    }
  }
}
```

New fixtures can be recorded from the live API with `uv run python scripts/record_fixtures.py`.

### Configuration

All settings are optional, because the API is public:

| Variable | Purpose |
|---|---|
| `KFG_API_BASE` | Base URL of the Budapest Transit Delays API (default: the live site) |
| `KFG_HTTP_TIMEOUT` | HTTP timeout in seconds |
| `KFG_HTTP_RETRIES` | Retries on transient errors |
| `KFG_FIXTURES` | Fixture directory; switches on offline mode |
| `GROQ_API_KEY` | Only for the evaluation runner with Groq models |

Responses are cached in memory (30 s to 1 h depending on the endpoint) to keep load on the API low.

## Evaluation

`evals/` measures whether a model, given these tools, picks the right tool, passes the right arguments, reports the right numbers and admits when data is missing.

- **Golden set** (`evals/golden.yaml`): 46 questions in Hungarian and English. Expected values are not hard-coded; each one points into the recorded API responses in `tests/fixtures/`, so re-recording the fixtures keeps the expectations correct.
- **Checks per case**: tool choice, arguments, facts within tolerance, *groundedness* (every decimal number in the answer must appear in a tool output), refusal for no-data questions, “not found” for unknown lines, answer language.
- **Runner and scoring**: [mcp-grounded-evals](https://github.com/bozsikarmand/mcp-grounded-evals), a separate package that grew out of this project's eval code. `evals/suite.yaml` describes the setup; `evals/plugin.py` holds what is specific to this server (the offline data source, four computed values, route short names). Any OpenAI-compatible endpoint drives the tools in-process against the fixtures. Free options only: Groq’s free tier and a local Ollama. Runs are cached per model, case, fixtures and server code (`--no-cache` turns this off, `--ids` runs selected cases).

```bash
uv sync --group eval
uv run --group eval mcp-evals validate evals/suite.yaml
uv run --group eval mcp-evals run evals/suite.yaml --model groq:openai/gpt-oss-120b
uv run --group eval mcp-evals run evals/suite.yaml --model ollama:qwen3:8b
uv run --group eval mcp-evals report evals/results/2026-12-01-*.json
```

Groq needs `GROQ_API_KEY` (free key at console.groq.com). The runner takes it from the environment
(`GROQ_API_KEY=... uv run --group eval mcp-evals run ...`) or from
`~/.config/kesesfigyelo-mcp/.env` (format: `.env.example`); an exported variable wins. Keys never
go into the repository. Ollama needs no key, only a local `ollama serve` with the model pulled.

### Results (fixtures recorded 2026-12-01, 46 cases)

Second run, after the tool descriptions were made to list their returned fields and the runner began passing the server’s MCP instructions to the model (as an MCP client does). The first run of the same day is in brackets.

| Model | Passed | Median time per question | Notes |
|---|---|---|---|
| `openai/gpt-oss-120b` (Groq) | 42/46 (41) | 14 s | For three non-existent lines it says “no data” instead of “no such line”; looped on line search for the combined 4-6 tram once. |
| `qwen3:8b` (Ollama, local CPU) | 41/46 (38) | 137 s | Once still answered without calling a tool; one wrong count; confused the 2 tram with metro M2 once; once answered an English question in Hungarian. Runs offline at no cost. |
| `qwen/qwen3.8-27b` (Groq) | – (44/46) | 22 s | The second run hit the free tier’s daily token limit and was not finished; the committed result file is the first run. |

The golden set covers network overview, single lines (daily, hourly and stop level), live vehicles, alerts, data quality, ambiguous and unknown lines, and no-data questions, in both languages.

What the runs showed about the server itself:

- The line report originally returned 24 hourly rows with five stops each (about 19 KB), which exceeded the Groq free tier’s 8,000 tokens per minute in a single request. The default is now 6 hours and three stops per hour (about 5 KB); `hours` and `days` can still be raised.
- In the first run some failures came from the setup rather than the models: the runner did not pass the server’s MCP instructions (which define `late` as at least 5 minutes late), and the tool descriptions did not list the returned fields, so models could not see that daily rows contain the 90th percentile and the observation count. Fixing both raised the two completed models by one and three cases.

Full transcripts: `evals/results/`. The results were produced with this project's own runner, before it moved to mcp-grounded-evals. `mcp-evals rescore` reproduces every stored verdict, and the cache fingerprint is unchanged.

## Development

```bash
uv run pytest            # tool tests against recorded fixtures, no network
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

CI (GitHub Actions, `.github/workflows/ci.yml`) runs lint, format check, strict type checks and tests on every push to `main` and on pull requests. LLM calls never run in CI.

## Limitations

- The answers can only be as good as the Budapest Transit Delays data. If the collector has gaps, the answers have them too; `get_data_quality` reports the current state.
- Stop-level delays are only reliable from 2026-11-30 onwards: an earlier aggregation bug in Budapest Transit Delays v3 stored list positions instead of stop identifiers.

## Licence and author

MIT licence, see [LICENSE](LICENSE). Built by Armand Viktor Bozsik with AI assistance (Claude Code); I designed the tools and the evaluation method and reviewed every change.
