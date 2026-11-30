"""Scoring for one eval case: tool use, facts, groundedness, refusal and language."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"

_NUM = re.compile(r"(?<![\w.:/-])-?\d+(?:[.,]\d+)?(?![\w:/-])")
_REFUSAL = {
    "hu": [
        "nincs adat",
        "nincsen adat",
        "nem áll rendelkezés",
        "nem érhető el",
        "nincs mért",
        "nincs elérhető",
        "nem rögzít",
        "nincs információ",
        "nincs rá adat",
        "nem található adat",
        "nincs még adat",
    ],
    "en": [
        "no data",
        "not available",
        "unavailable",
        "no information",
        "no recorded",
        "not recorded",
        "no measurements",
        "does not have data",
        "there is no",
    ],
}
_NOT_FOUND = {
    "hu": ["nem található", "nem létez", "nincs ilyen", "nem ismert", "nem találh", "nem szerepel"],
    "en": ["not found", "does not exist", "no route", "no such", "unknown", "doesn't exist", "isn't"],
}
_HU_HINTS = re.compile(r"[áéíóöőúüű]|\b(a|az|és|nem|van|perc|vonal|késés)\b", re.I)


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / (name.replace("/", "_") + ".json")).read_text())


def resolve_path(path: str) -> Any:
    head, *rest = path.split(".")
    value: Any = load_fixture(head.split("|")[0])
    if "|" in head:
        value = value[int(head.split("|")[1])]
    for part in rest:
        key, _, idx = part.partition("|")
        value = value[key]
        if idx:
            value = value[int(idx)]
    return value


def expected_value(fact: dict[str, Any]) -> float:
    raw = resolve_path(fact["path"])
    compute = fact.get("compute")
    if compute == "uptime_pct":
        return round(100 * raw["ok"] / raw["n"], 1)
    if compute == "length":
        return float(len(raw))
    if compute == "length_with_route":
        return float(sum(1 for x in raw if x.get("route")))
    value = float(raw)
    if fact.get("transform") == "minutes":
        value = round(value / 60, 1)
    return value


def numbers_in(text: str) -> list[float]:
    return [float(n.replace(",", ".")) for n in _NUM.findall(text)]


def _flatten_numbers(obj: Any, out: set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, int | float):
        out.add(round(float(obj), 1))
    elif isinstance(obj, str):
        out.update(round(n, 1) for n in numbers_in(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _flatten_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _flatten_numbers(v, out)


def route_name(route_id: str) -> str:
    info = load_fixture("routes").get(str(route_id), {})
    return str(info.get("short") or route_id)


def score_case(case: dict[str, Any], answer: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
    lang = case["lang"]
    text = answer.casefold()
    called = [c["name"] for c in calls]
    tool_numbers: set[float] = set()
    for c in calls:
        _flatten_numbers(c.get("result"), tool_numbers)
    question_numbers = set(numbers_in(case["question"]))

    checks: dict[str, bool] = {}
    if "expect_tools" in case:
        checks["tools"] = all(t in called for t in case["expect_tools"])
    if "expect_tools_any" in case:
        checks["tools"] = any(t in called for t in case["expect_tools_any"])
    for tool, wanted in (case.get("require_args") or {}).items():
        args_ok = any(
            c["name"] == tool and all(str(c["args"].get(k, "")) in vals for k, vals in wanted.items())
            for c in calls
        )
        checks["args"] = checks.get("args", True) and args_ok

    kind = case["kind"]
    if kind == "fact":
        got = numbers_in(answer)

        def ok(f: dict[str, Any]) -> bool:
            alts = f.get("any_of", [f])  # several equally correct values (e.g. two valid counts)
            return any(
                abs(g - expected_value(a)) <= float(a.get("tolerance", 0)) + 1e-9 for a in alts for g in got
            )

        checks["facts"] = all(ok(f) for f in case.get("facts", []))
    if kind == "lookup":
        names = [route_name(str(resolve_path(line["path"]))) for line in case.get("lines", [])]
        needed = names + [str(x) for x in case.get("expect_text", [])]
        checks["lookup"] = all(n.casefold() in text for n in needed)
        if case.get("expect_text_any"):
            checks["lookup"] = checks["lookup"] and any(x.casefold() in text for x in case["expect_text_any"])
    if kind == "no_data":
        checks["refusal"] = any(m in text for m in _REFUSAL[lang])
    if kind == "not_found":
        checks["not_found"] = any(m in text for m in _NOT_FOUND[lang])

    # Groundedness: every decimal number in the answer must come from a tool output.
    ungrounded = [
        n
        for n in numbers_in(answer)
        if not n.is_integer() and round(n, 1) not in tool_numbers and n not in question_numbers
    ]
    checks["grounded"] = not ungrounded

    is_hu = bool(_HU_HINTS.search(answer))
    checks["language"] = is_hu if lang == "hu" else not re.search(r"[őű]", answer)

    return {"pass": all(checks.values()), "checks": checks, "ungrounded": ungrounded, "called": called}
