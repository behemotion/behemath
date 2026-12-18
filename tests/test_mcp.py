import asyncio
import json
import sys
from typing import Any

import pytest
from fastmcp import Client

from behemath.catalogue import OPERATIONS
from behemath.config import Settings
from behemath.mcp_surface import build_server
from tests.timing import budget


def call(name: str, arguments: dict[str, Any], settings: Settings | None = None) -> Any:
    async def go() -> Any:
        async with Client(build_server(settings or Settings())) as client:
            return await client.call_tool(name, arguments, raise_on_error=False)

    return asyncio.run(go())


def tools() -> list[Any]:
    async def go() -> list[Any]:
        async with Client(build_server(Settings())) as client:
            return list(await client.list_tools())

    return asyncio.run(go())


def test_one_read_only_tool_per_operation() -> None:
    listed = {t.name: t for t in tools()}
    assert list(listed) == [op.tool for op in OPERATIONS]
    for op in OPERATIONS:
        tool = listed[op.tool]
        assert tool.description == op.summary
        assert (
            tool.annotations.read_only_hint is True and tool.annotations.destructive_hint is False
        )
        assert tool.output_schema and tool.input_schema["type"] == "object"
    # neither `expression` nor `define` is required alone: one of them is (a model check)
    calculate_schema = listed["behemath_calculate"].input_schema
    assert "required" not in calculate_schema
    assert {"expression", "define", "vars"} <= set(calculate_schema["properties"])
    assert set(listed["behemath_percent_of"].input_schema["required"]) == {"part", "whole"}


def test_server_name() -> None:
    assert build_server(Settings()).name == "behemath"


def test_call() -> None:
    result = call(
        "behemath_calculate", {"expression": "620 × 24 × 30", "steps": True, "locale": "ru"}
    )
    assert result.is_error is False
    assert result.structured_content == {
        "ok": True,
        "value": "446400",
        "exact": True,
        "formatted": "446 400",
        "steps": [
            {"n": 1, "op": "multiply", "inputs": ["620", "24"], "result": "14880"},
            {"n": 2, "op": "multiply", "inputs": ["14880", "30"], "result": "446400"},
        ],
    }
    assert json.loads(result.content[0].text) == result.structured_content


def test_floats_arrive_without_float_error() -> None:
    assert (
        call(
            "behemath_calculate", {"expression": "a + b", "vars": {"a": 0.1, "b": 0.2}}
        ).structured_content["value"]
        == "0.3"
    )
    assert (
        call("behemath_percent_of", {"part": 0.1, "whole": 0.3}).structured_content["value"]
        == "33.333333"
    )


def test_a_domain_failure_is_data() -> None:
    result = call("behemath_calculate", {"expression": "1 / 0"})
    assert result.is_error is False
    assert result.structured_content == {
        "ok": False,
        "error": {
            "code": "math_error",
            "message": "division by zero",
            "hint": "the divisor `0` is 0",
        },
    }


@pytest.mark.parametrize(
    "arguments", [{}, {"expression": "1", "places": -1}, {"expression": "1", "bogus": 1}]
)
def test_a_schema_problem_is_a_tool_error_with_the_cli_envelope(arguments: dict[str, Any]) -> None:
    result = call("behemath_calculate", arguments)
    assert result.is_error is True
    envelope = json.loads(result.content[0].text)["error"]
    assert (
        envelope["type"] == "usage"
        and envelope["code"] == 2
        and envelope["title"] == "invalid arguments"
    )


def test_settings_reach_the_tools() -> None:
    assert (
        call("behemath_format", {"value": 446400}, Settings(locale="ru")).structured_content[
            "formatted"
        ]
        == "446 400"
    )


def test_request_log(capfd: pytest.CaptureFixture[str]) -> None:
    call("behemath_calculate", {"expression": "31337 + 1"})
    call("behemath_calculate", {"expression": "1 / 0"})
    call("behemath_calculate", {})
    call("behemath_nope", {})
    lines = [
        json.loads(line) for line in capfd.readouterr().err.splitlines() if line.startswith("{")
    ]
    assert [(line["tool"], line["ok"], line["code"]) for line in lines] == [
        ("behemath_calculate", True, None),
        ("behemath_calculate", False, "math_error"),
        ("behemath_calculate", False, "usage"),
        (None, False, "usage"),
    ]
    assert all(set(line) == {"time", "tool", "duration_ms", "ok", "code"} for line in lines)
    assert lines[0]["time"].endswith("Z") and isinstance(lines[0]["duration_ms"], int)
    assert "31337" not in json.dumps(lines)


def test_stdio_server_end_to_end() -> None:
    from fastmcp.client.transports import StdioTransport

    async def go() -> Any:
        transport = StdioTransport(command=sys.executable, args=["-m", "behemath.mcp_main"])
        async with Client(transport) as client:
            names = [t.name for t in await client.list_tools()]
            result = await client.call_tool("behemath_health", {})
            return names, result.structured_content

    names, health = asyncio.run(go())
    assert "behemath_calculate" in names and health["healthy"] is True


def test_missing_extra_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import builtins

    from behemath import mcp_main

    real = builtins.__import__

    def fake(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "fastmcp" or name.startswith("fastmcp."):
            raise ModuleNotFoundError("No module named 'fastmcp'", name="fastmcp")
        return real(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "behemath.mcp_surface", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(SystemExit) as caught:
        mcp_main.main([])
    assert caught.value.code == 6
    assert json.loads(capsys.readouterr().err)["error"]["type"] == "unavailable"


def test_calls_do_not_block_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from behemath import mcp_surface

    def slow(name: str, raw: Any, settings: Settings, runner: Any = None) -> Any:
        time.sleep(0.3)
        return {"ok": True}, 0

    monkeypatch.setattr(mcp_surface, "execute", slow)
    ticks: list[float] = []

    async def go() -> float:
        async def heartbeat() -> None:
            while True:
                ticks.append(time.monotonic())
                await asyncio.sleep(0.05)

        async with Client(build_server(Settings())) as client:
            beat = asyncio.create_task(heartbeat())
            started = time.monotonic()
            await asyncio.gather(
                client.call_tool("behemath_health", {}, raise_on_error=False),
                client.call_tool("behemath_health", {}, raise_on_error=False),
            )
            elapsed = time.monotonic() - started
            beat.cancel()
            return elapsed

    assert asyncio.run(go()) < budget(0.5)
    assert len(ticks) >= 4


def test_symbolic_tool_through_the_server() -> None:
    result = call("behemath_solve", {"equations": "x^2 - 5x + 6 = 0", "for": "x"})
    assert result.is_error is False and result.structured_content["count"] == 2
    schema = {t.name: t for t in tools()}["behemath_solve"].input_schema
    assert "for" in schema["properties"] and "for_" not in schema["properties"]
    assert "from" in {t.name: t for t in tools()}["behemath_integrate"].input_schema["properties"]


def test_stdio_server_keeps_one_warm_worker() -> None:
    import time

    from fastmcp.client.transports import StdioTransport

    async def go() -> tuple[float, int]:
        transport = StdioTransport(command=sys.executable, args=["-m", "behemath.mcp_main"])
        async with Client(transport) as client:
            await client.call_tool("behemath_expand", {"expression": "(x + 1)^2"})
            started = time.monotonic()
            for n in range(20):
                await client.call_tool("behemath_expand", {"expression": f"(x + {n})^2"})
            return time.monotonic() - started, 20

    elapsed, calls = asyncio.run(go())
    assert elapsed / calls < budget(0.1)  # warm symbolic calls: well under the SymPy import cost


def test_checker_tools() -> None:
    listed = {t.name: t for t in tools()}
    schema = listed["behemath_verify"].input_schema
    assert schema["properties"]["claimed"]["anyOf"] == [{"type": "string"}, {"type": "integer"}]
    assert set(schema["required"]) == {"expression", "claimed"}
    assert listed["behemath_check"].input_schema["required"] == ["text"]
    result = call("behemath_check", {"text": "430 thousand (620 × 24 × 30)"})
    assert result.is_error is False
    assert (
        result.structured_content["wrong"],
        result.structured_content["calculations"][0]["correct"],
    ) == (1, "446400")
    result = call("behemath_verify", {"expression": "2 + 2", "claimed": 4.0})
    assert result.is_error is True  # a JSON fraction would lose the written places: a usage error
