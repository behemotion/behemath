"""Spec 12: the CLI with --json and the MCP tool return the same document for the same
arguments, for every operation."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

from behemath.catalogue import OPERATIONS, Operation
from behemath.cli import app
from behemath.config import Settings
from behemath.mcp_surface import build_server

FAILING = {
    "calculate": {"expression": "1 / 0"},
    "percent-of": {"part": 1, "whole": 0},
    "verify": {"expression": "1 / 0", "claimed": "1"},
    "check": {"text": "1" * 200_001},
    "anomalies": {
        "rows": [{"v": 5}, {"v": 5}, {"v": 5}, {"v": 9}],
        "metric_field": "v",
        "method": "mad",
    },
    "correlate": {"rows": [{"a": 1, "b": 2}, {"a": 2, "b": 2}], "field_a": "a", "field_b": "b"},
    "aggregate": {"rows": [], "agg_fields": {"sales": "sum"}},
    "diff": {
        "rows_a": [{"k": "x", "v": 1}, {"k": "x", "v": 2}],
        "rows_b": [{"k": "x", "v": 1}],
        "key_field": "k",
        "value_fields": ["v"],
    },
}

WRONG = {
    "check": {"text": "430 thousand (620 × 24 × 30)", "corrections": True},
    "verify": {"expression": "620 × 24 × 30", "claimed": "430 thousand"},
}


def via_cli(
    op: Operation, arguments: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> dict[str, Any]:
    path = tmp_path / "args.json"
    path.write_text(json.dumps(arguments))
    app.main([op.name, "--input", str(path), "--json"])
    return json.loads(capsys.readouterr().out)  # type: ignore[no-any-return]


def via_mcp(op: Operation, arguments: dict[str, Any]) -> dict[str, Any]:
    async def go() -> Any:
        async with Client(build_server(Settings())) as client:
            return (
                await client.call_tool(op.tool, arguments, raise_on_error=False)
            ).structured_content

    return asyncio.run(go())  # type: ignore[no-any-return]


@pytest.fixture(autouse=True)
def no_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.delenv("BEHEMATH_LOCALE", raising=False)


@pytest.mark.parametrize("op", OPERATIONS, ids=lambda op: op.name)
@pytest.mark.parametrize(
    "extra",
    [{}, {"steps": True, "locale": "ru"}, {"numbers": "json", "places": 2}],
    ids=["plain", "steps-ru", "json-2"],
)
def test_same_document_on_both_surfaces(
    op: Operation, extra: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = {**op.example, **extra}
    assert via_cli(op, arguments, tmp_path, capsys) == via_mcp(op, arguments)


@pytest.mark.parametrize("name", sorted(FAILING))
def test_same_failure_on_both_surfaces(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    op = next(o for o in OPERATIONS if o.name == name)
    cli = via_cli(op, FAILING[name], tmp_path, capsys)
    assert cli == via_mcp(op, FAILING[name]) and cli["ok"] is False


@pytest.mark.parametrize("name", sorted(WRONG))
def test_same_wrong_result_on_both_surfaces(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    op = next(o for o in OPERATIONS if o.name == name)
    cli = via_cli(op, WRONG[name], tmp_path, capsys)
    assert cli == via_mcp(op, WRONG[name]) and cli["ok"] is True


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        (
            "future-value",
            {
                "present": -1000,
                "rate": 5,
                "periods": 10,
                "payment": -100,
                "convention": "cashflow",
                "payment_at": "begin",
                "steps": True,
            },
        ),
        (
            "present-value",
            {
                "future": 2000,
                "rate": 5,
                "periods": 10,
                "payment": -100,
                "convention": "cashflow",
                "payment_at": "begin",
            },
        ),
    ],
)
def test_fv_pv_new_arguments_on_both_surfaces(
    name: str, arguments: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    op = next(o for o in OPERATIONS if o.name == name)
    cli = via_cli(op, arguments, tmp_path, capsys)
    assert cli == via_mcp(op, arguments)
    assert cli["ok"] is (arguments.get("convention") != "bogus")


def test_calculate_define_on_both_surfaces(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    op = next(o for o in OPERATIONS if o.name == "calculate")
    arguments = {
        "define": {
            "margin": "revenue - cost",
            "margin_pct": "margin / revenue * 100",
            "tax": "margin * 20%",
        },
        "vars": {"revenue": 1250.5, "cost": 830},
        "steps": True,
    }
    cli = via_cli(op, arguments, tmp_path, capsys)
    assert cli == via_mcp(op, arguments)
    assert cli["ok"] is True and list(cli["values"]) == ["margin", "margin_pct", "tax"]


@pytest.mark.parametrize(
    ("arguments", "ok"),
    [
        ({"expression": "sin(30°) + 5!"}, True),
        ({"expression": "1e3"}, True),
        ({"expression": "log(8; 2)", "steps": True}, True),
        ({"expression": "(-1)!"}, False),
    ],
    ids=["trig-factorial", "e-notation", "log-steps", "factorial-of-negative"],
)
def test_w1_grammar_on_both_surfaces(
    arguments: dict[str, Any], ok: bool, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    op = next(o for o in OPERATIONS if o.name == "calculate")
    cli = via_cli(op, arguments, tmp_path, capsys)
    assert cli == via_mcp(op, arguments)
    assert cli["ok"] is ok
