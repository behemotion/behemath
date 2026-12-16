import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import Limits
from behemath.supervisor import Supervisor
from tests.timing import budget


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def sup():  # type: ignore[no-untyped-def]
    with Supervisor(Limits()) as supervisor:
        yield supervisor


def test_call(sup: Supervisor) -> None:
    out = sup.call("expand", {"expression": "(x + 1)^2"}, "en", False)
    assert out == {
        "result": {"expression": "x^2 + 2*x + 1", "latex": "x^{2} + 2 x + 1"},
        "steps": [],
    }
    assert sup.pid is not None and alive(sup.pid)


def test_the_worker_is_reused(sup: Supervisor) -> None:
    sup.call("simplify", {"expression": "x + x"}, "en", False)
    first = sup.pid
    started = time.monotonic()
    for _ in range(20):
        sup.call("simplify", {"expression": "x + x"}, "en", False)
    assert sup.pid == first
    assert time.monotonic() - started < budget(2.0)  # warm calls do not pay the SymPy import


def test_domain_errors_cross_the_pipe(sup: Supervisor) -> None:
    with pytest.raises(InvalidInput, match="unknown function") as caught:
        sup.call("simplify", {"expression": "foo(x)"}, "en", False)
    assert caught.value.hint
    with pytest.raises(MathError):
        sup.call("simplify", {"expression": "1 / 0"}, "en", False)
    assert (
        sup.call("simplify", {"expression": "x + x"}, "en", False)["result"]["expression"] == "2*x"
    )


def test_time_limit_kills_and_the_next_call_works() -> None:
    with Supervisor(Limits(time_limit_s=0.3)) as sup:
        sup.start()
        doomed = sup.pid
        assert doomed is not None
        started = time.monotonic()
        with pytest.raises(LimitExceeded, match="did not finish in time") as caught:
            sup.call(
                "expand",
                {"expression": "(a + b + c + d + 1)^60*(a + b + c + d + 2)^60 - 1"},
                "en",
                False,
            )
        assert time.monotonic() - started < budget(3.0)
        assert "0.3" in (caught.value.hint or "")
        assert not alive(doomed)
        assert (
            sup.call("simplify", {"expression": "x + x"}, "en", False)["result"]["expression"]
            == "2*x"
        )
        assert sup.pid != doomed


def test_a_killed_worker_is_reported_and_replaced(sup: Supervisor) -> None:
    sup.start()
    victim = sup.pid
    assert victim is not None

    def kill_soon() -> None:
        time.sleep(0.3)
        os.kill(victim, signal.SIGKILL)

    threading.Thread(target=kill_soon).start()
    with pytest.raises(LimitExceeded, match="worker process stopped"):
        sup.call(
            "expand",
            {"expression": "(a + b + c + d + 1)^60*(a + b + c + d + 2)^60 - 1"},
            "en",
            False,
        )
    assert (
        sup.call("simplify", {"expression": "x + x"}, "en", False)["result"]["expression"] == "2*x"
    )


def test_close_leaves_no_process() -> None:
    sup = Supervisor(Limits())
    sup.start()
    pid = sup.pid
    assert pid is not None
    sup.close()
    sup.close()
    assert not alive(pid) and sup.pid is None


def test_calls_from_two_threads_do_not_interleave(sup: Supervisor) -> None:
    results: dict[int, str] = {}

    def work(n: int) -> None:
        for _ in range(10):
            results[n] = sup.call("expand", {"expression": f"(x + {n})^2"}, "en", False)["result"][
                "expression"
            ]
            assert results[n] == f"x^2 + {2 * n}*x + {n * n}"

    threads = [threading.Thread(target=work, args=(n,)) for n in (1, 2, 3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == {1: "x^2 + 2*x + 1", 2: "x^2 + 4*x + 4", 3: "x^2 + 6*x + 9"}


def test_the_worker_exits_when_its_parent_goes_away() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-m", "behemath.worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    assert proc.stdout is not None and proc.stdin is not None
    assert b'"ready": true' in proc.stdout.readline()
    proc.stdin.close()
    assert proc.wait(timeout=budget(5)) == 0


def test_stray_output_does_not_corrupt_the_protocol() -> None:
    code = (
        "import sys, runpy\n"
        "import builtins\n"
        "sys.argv = ['behemath.worker']\n"
        "runpy.run_module('behemath.worker', run_name='__main__')\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None and proc.stdin is not None
    assert '"ready": true' in proc.stdout.readline()
    proc.stdin.write(
        '{"id": 1, "op": "simplify", "args": {"expression": "x + x"}, "locale": "en", "steps": false, "limits": {}}\n'
    )
    proc.stdin.flush()
    reply = proc.stdout.readline()
    proc.stdin.close()
    proc.wait(timeout=budget(5))
    assert reply.startswith('{"id": 1, "ok": true')


def test_worker_reports_an_unknown_op_as_internal(sup: Supervisor) -> None:
    with pytest.raises(RuntimeError):
        sup.call("nope", {}, "en", False)
    assert (
        sup.call("simplify", {"expression": "x + x"}, "en", False)["result"]["expression"] == "2*x"
    )


FAKE_HEAD = (
    "import sys, json\n"
    "sys.stdout.write(json.dumps({'ready': True}) + '\\n'); sys.stdout.flush()\n"
    "req = json.loads(sys.stdin.readline())\n"
)


def fake_worker(tmp_path: Path, reply: str) -> str:
    script = tmp_path / "fake.py"
    body = FAKE_HEAD + f"sys.stdout.write({reply!r}.replace('ID', str(req['id'])) + '\\n')\n"
    body += "sys.stdout.flush()\nsys.stdin.read()\n"
    script.write_text(f"#!{sys.executable}\n{body}")
    script.chmod(0o755)
    return str(script)


@pytest.mark.parametrize(
    "reply",
    [
        '{"id": ID, "ok": false, "error": "boom"}',
        '{"id": ID, "ok": false, "error": {"code": 3, "message": "m"}}',
        '{"id": ID, "ok": "yes", "result": {}}',
        '{"id": ID, "ok": true}',
        '{"id": ID, "ok": false}',
    ],
)
def test_a_malformed_reply_is_an_internal_error(tmp_path: Path, reply: str) -> None:
    with Supervisor(Limits(), python=fake_worker(tmp_path, reply)) as sup:
        sup.start()
        pid = sup.pid
        assert pid is not None
        with pytest.raises(RuntimeError, match="malformed worker reply"):
            sup.call("simplify", {}, "en", False)
        assert not alive(pid)


def test_a_python_that_cannot_start_is_a_runtime_error(tmp_path: Path) -> None:
    with (
        Supervisor(Limits(), python=str(tmp_path / "missing")) as sup,
        pytest.raises(RuntimeError, match="did not start"),
    ):
        sup.start()


@pytest.mark.parametrize("bad", [0.0, -1.0])
def test_a_non_positive_time_limit_is_refused(bad: float) -> None:
    with pytest.raises(ValueError, match="time_limit_s"):
        Supervisor(Limits(time_limit_s=bad))


def test_a_stopped_worker_cannot_block_a_large_request() -> None:
    with Supervisor(Limits(time_limit_s=1.0)) as sup:
        sup.start()
        victim = sup.pid
        assert victim is not None
        os.kill(victim, signal.SIGSTOP)
        try:
            started = time.monotonic()
            with pytest.raises(LimitExceeded, match="did not finish in time"):
                sup.call("simplify", {"expression": "x" * 300_000}, "en", False)
            assert time.monotonic() - started < budget(2.0)
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(victim, signal.SIGKILL)
        assert not alive(victim)
        assert (
            sup.call("simplify", {"expression": "x + x"}, "en", False)["result"]["expression"]
            == "2*x"
        )


def test_memory_limit_stops_the_worker_and_the_next_call_works() -> None:
    with Supervisor(Limits(worker_memory_mb=250, time_limit_s=20.0)) as sup:
        sup.start()
        doomed = sup.pid
        assert doomed is not None
        started = time.monotonic()
        with pytest.raises(LimitExceeded) as caught:
            sup.call(
                "expand",
                {"expression": "(a + b + c + d + 1)^60*(a + b + c + d + 2)^60 - 1"},
                "en",
                False,
            )
        assert time.monotonic() - started < budget(15.0)
        assert "memory" in (caught.value.hint or "") or "memory" in caught.value.message
        assert not alive(doomed)
        assert (
            sup.call("simplify", {"expression": "x + x"}, "en", False)["result"]["expression"]
            == "2*x"
        )


def test_the_worker_dies_with_its_parent_even_mid_call(tmp_path: Path) -> None:
    script = tmp_path / "parent.py"
    script.write_text(
        "import sys, threading, time\n"
        "from behemath.kernel.limits import Limits\n"
        "from behemath.supervisor import Supervisor\n"
        "s = Supervisor(Limits(time_limit_s=60.0))\n"
        "s.start()\n"
        "print(s.pid, flush=True)\n"
        "threading.Thread(target=lambda: s.call('expand', {'expression': '(a+b+c+d+1)^60*(a+b+c+d+2)^60 - 1'}, 'en', False)).start()\n"
        "time.sleep(60)\n"
    )
    parent = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True)
    try:
        assert parent.stdout is not None
        child = int(parent.stdout.readline())
        time.sleep(0.5)
        parent.kill()
        parent.wait()
        deadline = time.monotonic() + budget(3.0)
        while alive(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not alive(child)
    finally:
        parent.kill()
        with contextlib.suppress(ProcessLookupError):
            os.kill(child, signal.SIGKILL)


def test_stderr_tail_is_kept_for_diagnostics(tmp_path: Path) -> None:
    script = tmp_path / "noisy.py"
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys, json\n"
        "sys.stderr.write('x' * 5000 + 'THE-END')\nsys.stderr.flush()\n"
        "sys.stdout.write(json.dumps({'ready': True}) + '\\n'); sys.stdout.flush()\n"
        "sys.stdin.read()\n"
    )
    script.chmod(0o755)
    with Supervisor(Limits(), python=str(script)) as sup:
        sup.start()
        tail = sup.last_stderr
        assert tail.endswith("THE-END") and len(tail) <= 2000
