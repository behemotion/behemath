"""Numbers outside double range over MCP (final review I3): every numeric field says to send
such numbers as strings, and a string gives the same document on both surfaces."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

from behemath.catalogue import OPERATION, OPERATIONS
from behemath.cli import app
from behemath.config import Settings
from behemath.mcp_surface import build_server

README = (Path(__file__).resolve().parent.parent / "README.md").read_text("utf-8")
TINY = "0." + "0" * 399 + "1"  # 1e-400, written in the grammar
HUGE = "1" + "0" * 400  # 1e400
LONG = "0.1000000000000000055511151231257827"


def listed() -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        async with Client(build_server(Settings())) as client:
            return {t.name: t.input_schema for t in await client.list_tools()}

    return asyncio.run(go())


def _numeric_nodes(node: Any, path: str = "") -> list[tuple[str, dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any]]] = []
    if isinstance(node, dict):
        members = node.get("anyOf", [node])
        if any(isinstance(m, dict) and m.get("type") == "number" for m in members):
            found.append((path, node))
        for key, value in node.items():
            found += _numeric_nodes(value, f"{path}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found += _numeric_nodes(value, f"{path}/{index}")
    return found


def test_every_numeric_field_says_to_send_large_numbers_as_strings() -> None:
    schemas = listed()
    seen = 0
    for op in OPERATIONS:
        for path, node in _numeric_nodes(schemas[op.tool]):
            seen += 1
            assert "as a string" in node.get("description", ""), (op.name, path)
    assert seen > 40
    assert "send large or very small numbers as strings" in README


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("format", {"value": TINY}),
        ("format", {"value": HUGE}),
        ("round", {"value": LONG, "places": 30}),
        ("percent-of", {"part": TINY, "whole": "1"}),
        ("npv", {"rate": "10", "cashflows": [HUGE, TINY]}),
    ],
)
def test_a_string_number_gives_the_same_document_on_both_surfaces(
    name: str,
    args: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.delenv("BEHEMATH_LOCALE", raising=False)
    path = tmp_path / "args.json"
    path.write_text(json.dumps(args))
    app.main([name, "--input", str(path), "--json"])
    cli = json.loads(capsys.readouterr().out)

    async def go() -> Any:
        async with Client(build_server(Settings())) as client:
            result = await client.call_tool(OPERATION[name].tool, args, raise_on_error=False)
            return result.structured_content

    mcp = asyncio.run(go())
    assert cli == mcp and cli["ok"] is True
    if name == "format" and args["value"] == TINY:
        assert cli["value"] == TINY and cli["exact"] is True
