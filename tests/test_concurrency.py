"""The time limit covers waiting (final review C3): against the real stdio server, overlapping
symbolic calls each answer within the limit plus a margin, `health` never queues, and nothing
is left running afterwards."""

import asyncio
import os
import subprocess
import sys
import time
import uuid
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from tests.timing import budget

LIMIT_S = 2.0
MARGIN_S = 1.5
HARD = {"equations": "x^500 + x^7 - 3 = 0"}


def _processes() -> list[tuple[int, int, str]]:
    out = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,command="],
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    ).stdout
    rows = []
    for line in out.splitlines():
        pid, ppid, command = line.strip().split(None, 2)
        rows.append((int(pid), int(ppid), command))
    return rows


def _children_of_marked_server(mark: str) -> tuple[int | None, set[int]]:
    rows = _processes()
    server = next((pid for pid, _, cmd in rows if mark in cmd and "ps -axo" not in cmd), None)
    workers = {pid for pid, ppid, cmd in rows if ppid == server and "behemath.worker" in cmd}
    return server, workers


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_overlapping_calls_keep_the_time_limit() -> None:
    mark = f"behemath-test-{uuid.uuid4().hex}"
    code = "import sys; sys.argv = ['behemath-mcp']; from behemath.mcp_main import main; main()"
    env = {**os.environ, "BEHEMATH_TIME_LIMIT_S": str(LIMIT_S), "BEHEMATH_WORKERS": "2"}
    env.pop("BEHEMATH_CONFIG", None)
    transport = StdioTransport(command=sys.executable, args=["-c", code, mark], env=env)
    seen_workers: set[int] = set()

    async def timed(client: Client, tool: str, args: dict[str, Any], delay: float = 0.0) -> Any:
        await asyncio.sleep(delay)
        started = time.monotonic()
        result = await client.call_tool(tool, args, raise_on_error=False)
        return time.monotonic() - started, result.structured_content

    async def go() -> tuple[list[Any], Any, Any, Any]:
        async with Client(transport) as client:
            await client.call_tool("behemath_solve", {"equations": "x = 1"})  # warm
            calls = [timed(client, "behemath_solve", HARD) for _ in range(5)]
            calls.append(timed(client, "behemath_solve", {"equations": "2x = 4"}))
            calls.append(timed(client, "behemath_health", {}, delay=0.4))
            gathered = asyncio.gather(*calls)
            await asyncio.sleep(0.8)
            seen_workers.update(_children_of_marked_server(mark)[1])
            results = await gathered
            after = await timed(client, "behemath_solve", {"equations": "x^2 = 9"})
            return results[:6], results[6], after, None

    solves, health, after, _ = asyncio.run(go())
    for elapsed, doc in solves:
        assert elapsed <= LIMIT_S + budget(MARGIN_S), (elapsed, doc)
    for _, doc in solves[:5]:
        assert doc["ok"] is False and doc["error"]["code"] in ("limit_exceeded", "busy")
        assert (doc["error"]["code"] == "busy") == ("busy" in doc["error"]["message"])
    trivial = solves[5][1]
    assert trivial["ok"] is True or (
        trivial["error"]["code"] == "busy" and "busy" in trivial["error"]["message"]
    )
    if trivial["ok"]:
        assert trivial["solutions"][0]["x"]["expression"] == "2"
    busy = [doc for _, doc in solves if not doc["ok"] and "busy" in doc["error"]["message"]]
    assert busy and all("retry" in doc["error"]["hint"] for doc in busy)
    health_elapsed, health_doc = health
    assert health_elapsed < budget(1.0), health_elapsed
    assert health_doc["ok"] is True and health_doc["workers"]["count"] == 2
    assert health_doc["workers"]["busy"] >= 1
    elapsed, doc = after
    assert doc["ok"] is True and doc["count"] == 2
    assert len(seen_workers) == 2
    deadline = time.monotonic() + budget(3.0)
    while any(_alive(pid) for pid in seen_workers) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not any(_alive(pid) for pid in seen_workers)
    assert _children_of_marked_server(mark) == (None, set())


def test_a_call_that_waits_out_its_time_is_refused_as_busy_unsent() -> None:
    import threading

    import pytest

    from behemath.kernel.errors import Busy, LimitExceeded
    from behemath.kernel.limits import Limits
    from behemath.run import error_document, exit_code_of
    from behemath.supervisor import Supervisor

    with Supervisor(Limits(time_limit_s=1.5), workers=1) as sup:
        sup.start()

        def run_hard() -> None:
            with pytest.raises(LimitExceeded):
                sup.call("solve", {"equations": [HARD["equations"]]}, "en", False)

        hard = threading.Thread(target=run_hard)
        hard.start()
        time.sleep(0.2)
        assert sup.status().busy == 1
        sent_before = sup._next_id
        started = time.monotonic()
        with pytest.raises(Busy, match="busy") as caught:
            sup.call("simplify", {"expression": "x + x"}, "en", False, deadline=started + 0.3)
        assert time.monotonic() - started < 0.3 + budget(0.3)
        assert "retry" in (caught.value.hint or "")
        assert not isinstance(caught.value, LimitExceeded)  # retry, do not simplify
        doc = error_document(caught.value)
        assert doc["error"]["code"] == "busy" and exit_code_of(doc) == 14
        assert sup._next_id == sent_before  # never sent
        hard.join()
        assert sup.status().restarts == 0 and sup.status().busy == 0
        sup.call("simplify", {"expression": "x + x"}, "en", False)
        assert sup.status().restarts == 1  # the timed-out worker was replaced


def test_workers_setting(tmp_path: Any) -> None:
    import pytest

    from behemath.config import ConfigError, load_settings

    none = tmp_path / "none.toml"
    assert load_settings({}, none).workers == 2
    assert load_settings({"BEHEMATH_WORKERS": "4"}, none).workers == 4
    for bad in ("0", "9", "two", "1.5"):
        with pytest.raises(ConfigError, match="workers"):
            load_settings({"BEHEMATH_WORKERS": bad}, none)
    config = tmp_path / "c.toml"
    config.write_text("workers = 3\n")
    assert load_settings({}, config).workers == 3
    config.write_text("workers = 12\n")
    with pytest.raises(ConfigError, match="workers"):
        load_settings({}, config)
