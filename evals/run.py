"""Model-agnostic eval runner for kesesfigyelo-mcp.

The MCP tools run in-process against the recorded fixtures (no live API), and
any OpenAI-compatible chat endpoint drives them: Groq's free tier or a local
Ollama. Results are cached per (model, case, fixtures) so free-tier limits are
not spent twice.

    uv run --group eval python evals/run.py --model groq:openai/gpt-oss-120b
    uv run --group eval python evals/run.py --model ollama:qwen3:8b --ids overview-median-hu
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import respx
import yaml
from dotenv import load_dotenv
from fastmcp import Client
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from evals.scoring import FIXTURES, score_case  # noqa: E402
from kfg_mcp import server  # noqa: E402
from kfg_mcp.client import KfgApi  # noqa: E402
from kfg_mcp.config import Settings  # noqa: E402

PROVIDERS = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
}
SYSTEM = (
    "You answer questions about Budapest public transport reliability using the provided tools. "
    "Answer in the language of the question, briefly. Use only numbers returned by the tools; "
    "if the tools return no data for what was asked, say so plainly instead of estimating."
)
CACHE = ROOT / "evals" / ".cache"
RESULTS = ROOT / "evals" / "results"
BASE = "https://kfg.fixtures"
MAX_TURNS = 6
NOT_TOOL_CODE = {"__main__.py", "offline.py"}


def fixtures_hash() -> str:
    """Hash of the fixtures AND the server code, so a tool change invalidates the cache.

    The CLI entry point and the offline transport are not used in-process by the
    runner, so they are left out (changing them does not change tool output).
    """
    h = hashlib.sha256()
    code = [f for f in (ROOT / "src" / "kfg_mcp").glob("*.py") if f.name not in NOT_TOOL_CODE]
    for f in sorted([*FIXTURES.glob("*"), *code]):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


def _fixture_response(request: httpx.Request) -> httpx.Response:
    f = FIXTURES / (request.url.path.removeprefix("/api/").replace("/", "_") + ".json")
    if not f.exists():
        return httpx.Response(404, json={"error": "not found"})
    return httpx.Response(200, json=json.loads(f.read_text()))


async def run_case(llm: OpenAI, model: str, case: dict[str, Any]) -> dict[str, Any]:
    calls: list[dict[str, Any]] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    async with Client(server.mcp) as mcp_client:
        tools = [
            {
                "type": "function",
                "function": {"name": t.name, "description": t.description or "", "parameters": t.inputSchema},
            }
            for t in await mcp_client.list_tools()
        ]
        messages: list[dict[str, Any]] = [
            # an MCP client passes the server's instructions to the model; so does the runner
            {"role": "system", "content": f"{SYSTEM}\n\n{server.mcp.instructions or ''}".strip()},
            {"role": "user", "content": case["question"]},
        ]
        started = time.perf_counter()
        answer = ""
        for _ in range(MAX_TURNS):
            resp = await asyncio.to_thread(
                llm.chat.completions.create, model=model, messages=messages, tools=tools, temperature=0
            )
            if resp.usage:
                usage["prompt_tokens"] += resp.usage.prompt_tokens or 0
                usage["completion_tokens"] += resp.usage.completion_tokens or 0
            msg = resp.choices[0].message
            if not msg.tool_calls:
                answer = msg.content or ""
                break
            messages.append(msg.model_dump(exclude_none=True))
            for tc in msg.tool_calls:
                args = json.loads(tc.function.arguments or "{}")
                try:
                    res = await mcp_client.call_tool(tc.function.name, args)
                    payload = res.structured_content if res.structured_content is not None else res.data
                    content = json.dumps(payload, ensure_ascii=False)
                except Exception as e:  # tool errors are shown to the model, as in a real client
                    payload, content = {"error": str(e)}, json.dumps({"error": str(e)})
                calls.append({"name": tc.function.name, "args": args, "result": payload})
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": content})
        latency = round(time.perf_counter() - started, 2)
    return {"answer": answer, "calls": calls, "usage": usage, "latency_s": latency}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="provider:model, e.g. groq:openai/gpt-oss-120b")
    ap.add_argument("--ids", nargs="*", help="run only these case ids")
    ap.add_argument("--no-cache", action="store_true")
    args = ap.parse_args()

    load_dotenv(Path.home() / ".config" / "kesesfigyelo-mcp" / ".env")
    provider, _, model = args.model.partition(":")
    base_url, key_env = PROVIDERS[provider]
    llm = OpenAI(
        base_url=base_url,
        api_key=os.environ.get(key_env, "") if key_env else "ollama",
        max_retries=8,
        timeout=600,
    )

    cases = yaml.safe_load((ROOT / "evals" / "golden.yaml").read_text())
    if args.ids:
        cases = [c for c in cases if c["id"] in set(args.ids)]
    fx = fixtures_hash()
    CACHE.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)

    rows = []
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        router.get(url__regex=r"/api/.*").mock(side_effect=_fixture_response)
        server.set_api(KfgApi(Settings(api_base=BASE, retries=0)))
        for case in cases:
            key = hashlib.sha256(
                f"{args.model}|{json.dumps(case, sort_keys=True)}|{fx}".encode()
            ).hexdigest()[:16]
            cache_file = CACHE / f"{key}.json"
            if cache_file.exists() and not args.no_cache:
                run = json.loads(cache_file.read_text())
            else:
                try:
                    run = await run_case(llm, model, case)
                except Exception as e:  # e.g. a free-tier request limit: score as failed, do not cache
                    run = {"answer": "", "calls": [], "usage": {}, "latency_s": None, "error": str(e)[:300]}
                else:
                    cache_file.write_text(json.dumps(run, ensure_ascii=False, indent=1))
            score = score_case(case, run["answer"], run["calls"])
            rows.append({"id": case["id"], "kind": case["kind"], "lang": case["lang"], **score, **run})
            mark = "PASS" if score["pass"] else "FAIL"
            err = f"  ERROR {run['error'][:80]}" if run.get("error") else ""
            print(f"{mark} {case['id']:<28} {score['checks']}{err}", flush=True)

    passed = sum(r["pass"] for r in rows)
    errors = sum(1 for r in rows if r.get("error"))
    out = {
        "model": args.model,
        "fixtures": fx,
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "passed": passed,
        "total": len(rows),
        "errors": errors,
        "cases": rows,
    }
    name = f"{datetime.now(UTC):%Y-%m-%d}-{args.model.replace('/', '_').replace(':', '_')}.json"
    (RESULTS / name).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"\n{args.model}: {passed}/{len(rows)} passed, {errors} errors  ->  evals/results/{name}")


if __name__ == "__main__":
    asyncio.run(main())
