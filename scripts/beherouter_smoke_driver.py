"""Runs inside the smoke script's beherouter venv (not the project environment).

Calls behemath over HTTP through a gateway that the smoke script started with `beherouter serve`
on a loopback port: lists the tools, then `calculate` (also with `define`), `solve` and a failing
`1 / 0`. Arguments: the registry file (for the pinned names) and the gateway's port. Exit 0 on
success, 1 on a failed assertion.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tomllib
from typing import Any

from fastmcp import Client

META = {"search_tools", "describe_tool", "run_tool", "context_cost"}


def check(condition: object, message: str) -> None:
    if not condition:
        print(f"smoke: FAIL: {message}", file=sys.stderr)
        raise SystemExit(1)


def doc(result: Any) -> dict[str, Any]:
    check(not result.is_error, f"tool error: {result.content}")
    body = result.structured_content
    check(isinstance(body, dict) and "result" in body, f"no result envelope: {body}")
    return body["result"]


async def main(registry: str, port: str) -> None:
    with open(registry, "rb") as handle:
        pinned = set(tomllib.load(handle)["behemath"]["pinned"])
    url = f"http://127.0.0.1:{port}/behemath/mcp"
    async with Client(url, auth=os.environ["BEHEROUTER_GATEWAY_TOKEN"], timeout=90) as client:
        names = {tool.name for tool in await client.list_tools()}
        check(pinned <= names, f"pinned tools missing through the gateway: {pinned - names}")
        check(names >= META, f"gateway meta tools missing: {META - names}")
        print(f"smoke: gateway lists {sorted(names & pinned)} and the meta tools")

        got = doc(await client.call_tool("behemath_calculate", {"expression": "620 × 24 × 30"}))
        check(got["ok"] is True and got["value"] == "446400", f"calculate: {got}")
        check(got["exact"] is True, f"calculate is not exact: {got}")
        print("smoke: calculate 620 x 24 x 30 -> 446400 (exact) through the gateway")

        got = doc(
            await client.call_tool(
                "run_tool",
                {"name": "behemath_solve", "args": {"equations": "x^2 - 5x + 6 = 0"}},
            )
        )
        roots = sorted(row["x"]["value"] for row in got.get("solutions") or [])
        check(got["ok"] is True and roots == ["2", "3"], f"solve: {got}")
        print("smoke: solve x^2 - 5x + 6 = 0 -> 2, 3 through the gateway (run_tool)")

        got = doc(
            await client.call_tool(
                "behemath_calculate", {"expression": "1 / 0"}, raise_on_error=False
            )
        )
        check(
            got["ok"] is False and got["error"]["code"] == "math_error",
            f"1 / 0 is not an ok:false math_error document: {got}",
        )
        print("smoke: 1 / 0 -> ok:false, math_error, as data through the gateway")

        got = doc(
            await client.call_tool(
                "behemath_calculate",
                {
                    "define": {"margin": "revenue - cost", "tax": "margin * 20%"},
                    "vars": {"revenue": "1250.5", "cost": "830"},
                },
            )
        )
        values = got.get("values") or {}
        check(
            got["ok"] is True and values.get("tax", {}).get("value") == "84.1",
            f"calculate with define: {got}",
        )
        print("smoke: define margin, tax -> 420.5, 84.1 through the gateway")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
