"""The MCP surface (spec 8.3): a FastMCP stdio server with one tool per catalogue entry.

A call runs ``execute``; a success and an ``ok: false`` document are both data. A schema
problem is a tool error carrying the envelope the CLI prints. Every call writes one JSON line
to stderr (time, tool, duration_ms, ok, code) and never an argument value.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import threading
import time
from collections.abc import Collection, Sequence
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import partial
from typing import Any

import anyio
from beheaxi import AxiError, UsageError
from fastmcp import FastMCP
from fastmcp.server.middleware import CallNext, MiddlewareContext
from fastmcp.server.middleware import Middleware as McpMiddleware
from fastmcp.tools.base import Tool, ToolResult
from mcp_types import CallToolRequestParams, TextContent, ToolAnnotations
from pydantic import PrivateAttr

from behemath import __version__
from behemath.catalogue import OPERATIONS, Operation
from behemath.config import ConfigError, Settings, load_settings
from behemath.operations.common import Runner
from behemath.run import SchemaError, execute
from behemath.supervisor import Supervisor

INSTRUCTIONS = (
    "behemath computes. Pass numbers, expressions and rows as arguments and copy the returned "
    "`value` or `formatted` into your answer; never compute it yourself. `steps: true` returns "
    "how the answer was reached. A result with `exact: false` is rounded."
)

# The code of the call being served, set by the tool, read by the request log.
_CODE: ContextVar[list[str | None] | None] = ContextVar("behemath_call_code", default=None)


def _note(code: str | None) -> None:
    holder = _CODE.get()
    if holder is not None:
        holder[0] = code


NUMBER_NOTE = (
    "A JSON number is read as a double here: send a number beyond double range, or with more "
    'than 15 significant digits, as a string (`"0.1000000000000000055511151231257827"`).'
)


def with_number_notes(schema: Any) -> Any:
    """A copy of an input schema where every field that takes a JSON number says to send large,
    tiny or long numbers as a string (the MCP SDK has already made a double of a number)."""
    if isinstance(schema, list):
        return [with_number_notes(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out = {key: with_number_notes(value) for key, value in schema.items()}
    members = schema.get("anyOf", [schema])
    if any(isinstance(m, dict) and m.get("type") == "number" for m in members):
        text = out.get("description", "")
        out["description"] = f"{text.rstrip('.')}. {NUMBER_NOTE}" if text else NUMBER_NOTE
    return out


def _error(error: AxiError) -> ToolResult:
    """A tool error carrying the envelope the CLI prints on stderr."""
    text = json.dumps(error.envelope(), ensure_ascii=False)
    return ToolResult(content=[TextContent(type="text", text=text)], is_error=True)


class OperationTool(Tool):
    """One catalogue entry served as an MCP tool."""

    _op: Operation = PrivateAttr()
    _settings: Settings = PrivateAttr()
    _runner: Runner | None = PrivateAttr(default=None)

    @classmethod
    def of(cls, op: Operation, settings: Settings, runner: Runner | None = None) -> OperationTool:
        tool = cls(
            name=op.tool,
            title=f"behemath {op.name}",
            description=op.summary,
            parameters=with_number_notes(op.input_model.model_json_schema(by_alias=True)),
            output_schema=op.output_model.model_json_schema(by_alias=True, mode="serialization"),
            annotations=ToolAnnotations(
                read_only_hint=True,
                destructive_hint=False,
                idempotent_hint=True,
                open_world_hint=False,
            ),
            meta={"behemath": {"pinned": op.pinned, "area": op.area}},
        )
        tool._op, tool._settings, tool._runner = op, settings, runner
        return tool

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        try:
            doc, _ = await anyio.to_thread.run_sync(
                execute, self._op.name, arguments, self._settings, self._runner
            )
        except SchemaError as exc:
            _note("usage")
            return _error(UsageError("invalid arguments", detail=exc.detail))
        except Exception as exc:  # never a traceback to the client
            _note("internal")
            return _error(AxiError("Internal error", detail=type(exc).__name__))
        _note(None if doc.get("ok") else str(doc.get("error", {}).get("code", "internal")))
        text = json.dumps(doc, ensure_ascii=False)
        return ToolResult(content=[TextContent(type="text", text=text)], structured_content=doc)


class RequestLog(McpMiddleware):
    """One JSON line on stderr per ``tools/call``: no argument value, ever."""

    def __init__(self, served: Collection[str]) -> None:
        self.served = frozenset(served)

    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        name = context.message.name
        holder: list[str | None] = [
            "internal" if name in self.served else "usage"
        ]  # until a tool answers
        token = _CODE.set(holder)
        wall, started = datetime.now(UTC), time.monotonic()
        try:
            return await call_next(context)
        finally:
            _CODE.reset(token)
            record = {
                "time": wall.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                "tool": name if name in self.served else None,
                "duration_ms": round((time.monotonic() - started) * 1000),
                "ok": holder[0] is None,
                "code": holder[0],
            }
            # a closed stderr loses the line, never the call
            with contextlib.suppress(OSError, ValueError):
                print(json.dumps(record), file=sys.stderr, flush=True)


def build_server(settings: Settings, runner: Runner | None = None) -> FastMCP:
    server = FastMCP("behemath", instructions=INSTRUCTIONS, version=__version__)
    for op in OPERATIONS:
        server.add_tool(OperationTool.of(op, settings, runner))
    server.add_middleware(RequestLog({op.tool for op in OPERATIONS}))
    return server


def _warm(supervisor: Supervisor) -> None:
    # a failed start is reported by the first call that needs the worker
    with contextlib.suppress(Exception):
        supervisor.start()


def main(argv: Sequence[str] | None = None) -> None:
    """``behemath-mcp``: the MCP server over stdio."""
    parser = argparse.ArgumentParser(
        prog="behemath-mcp", description="Serve behemath's operations as MCP tools over stdio."
    )
    parser.add_argument("--version", action="version", version=f"behemath {__version__}")
    parser.parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        error = UsageError("invalid configuration", detail=str(exc))
        print(json.dumps(error.envelope(), ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2) from None
    with Supervisor(settings.limits, workers=settings.workers) as supervisor:
        # warm one worker while the client connects; the others start when first needed
        threading.Thread(target=_warm, args=(supervisor,), daemon=True).start()
        server = build_server(settings, supervisor)
        anyio.run(partial(server.run_stdio_async, show_banner=False))
