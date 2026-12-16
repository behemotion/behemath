"""What the beherouter mount relies on, offline: the registry entry, the tool names, health.

The live mount is proved by scripts/beherouter_smoke.sh (needs network); these tests keep the
files it uses honest without it.
"""

import asyncio
import tomllib
from pathlib import Path
from typing import Any

from fastmcp import Client

from behemath.catalogue import OPERATIONS
from behemath.config import Settings
from behemath.mcp_surface import build_server

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = tomllib.loads((ROOT / "contrib" / "beherouter" / "registry.toml").read_text("utf-8"))
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
README = (ROOT / "README.md").read_text("utf-8")


def served() -> list[Any]:
    async def go() -> list[Any]:
        async with Client(build_server(Settings())) as client:
            return list(await client.list_tools())

    return asyncio.run(go())


def test_registry_mounts_the_declared_entry_point() -> None:
    entry = REGISTRY["behemath"]
    assert list(REGISTRY) == ["behemath"]
    assert entry["plugin"] == "mcp-stdio"
    command = entry["config"]["cmd"].split()
    assert command == ["behemath-mcp"]
    assert command[0] in PROJECT["scripts"]
    assert PROJECT["scripts"]["behemath-mcp"] == "behemath.mcp_main:main"


def test_registry_pins_match_the_catalogue() -> None:
    entry = REGISTRY["behemath"]
    pinned = {op.tool for op in OPERATIONS if op.pinned}
    assert set(entry["pinned"]) == pinned
    assert len(entry["pinned"]) == len(pinned)
    assert entry["probe"] == "behemath_health"
    assert entry["probe"] in {op.tool for op in OPERATIONS}


def test_one_tool_per_operation_with_stable_prefixed_names() -> None:
    names = [tool.name for tool in served()]
    assert names == [op.tool for op in OPERATIONS]
    assert len(set(names)) == len(names)
    for op in OPERATIONS:
        assert op.tool == "behemath_" + op.name.replace("-", "_")
    for name in ("calculate", "check", "aggregate", "convert", "health", "solve", "loan_schedule"):
        assert f"behemath_{name}" in names


def test_every_tool_name_is_documented() -> None:
    for op in OPERATIONS:
        assert f"`{op.name}`" in README, f"{op.name} is not in README.md"


def test_health_over_mcp_reports_every_area_passing() -> None:
    async def go() -> Any:
        async with Client(build_server(Settings())) as client:
            return await client.call_tool("behemath_health", {}, raise_on_error=False)

    result = asyncio.run(go())
    assert result.is_error is False
    doc = result.structured_content
    assert doc["ok"] is True and doc["healthy"] is True
    assert {row["area"] for row in doc["selftest"]} == {"A", "B", "C", "D1", "D2", "D3"}
    assert all(row["ok"] for row in doc["selftest"])
    assert {op.area for op in OPERATIONS} - {"H"} == {row["area"] for row in doc["selftest"]}
