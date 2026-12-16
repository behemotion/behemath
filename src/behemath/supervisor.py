"""Starts the symbolic worker, enforces the call deadline, kills and restarts it (spec 9, 10)."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import select
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from types import TracebackType
from typing import IO, Any

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import MAX_WORKERS, Limits

_START_TIMEOUT_S = 60.0
_CLOSE_WAIT_S = 2.0
_STDERR_TAIL = 2000
_MALFORMED = "internal error: malformed worker reply"
_INTERNAL = "internal error in the symbolic worker"
# A call that waited for a worker is sent only with this much of its time left (at most
# _MIN_SEND_S seconds, a quarter of the time limit for short limits); else it is refused as busy.
_MIN_SEND_S = 1.0
_MIN_SEND_SHARE = 0.25
_ERRORS: dict[str, type[InvalidInput] | type[MathError] | type[LimitExceeded]] = {
    "invalid_input": InvalidInput,
    "math_error": MathError,
    "limit_exceeded": LimitExceeded,
}


class _Gone(Exception):
    """The worker closed its output before a full reply."""


class _Late(Exception):
    """The deadline passed."""


def _well_formed(reply: dict[str, Any]) -> bool:
    ok = reply.get("ok")
    if not isinstance(ok, bool):
        return False
    if ok:
        return "result" in reply
    error = reply.get("error")
    return (
        isinstance(error, dict)
        and isinstance(error.get("code"), str)
        and isinstance(error.get("message"), str)
    )


class _Worker:
    """One worker process. Used by one caller at a time: the pool hands it out."""

    def __init__(self, limits: Limits, python: str) -> None:
        self._limits = limits
        self._python = python
        self._stderr: IO[bytes] | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._buffer = b""
        self.busy = False

    @property
    def pid(self) -> int | None:
        proc = self._proc
        return proc.pid if proc is not None and proc.poll() is None else None

    @property
    def last_stderr(self) -> str:
        stream = self._stderr
        if stream is None:
            return ""
        try:
            size = os.fstat(stream.fileno()).st_size
            data = os.pread(stream.fileno(), _STDERR_TAIL, max(0, size - _STDERR_TAIL))
        except OSError:
            return ""
        return data.decode("utf-8", errors="replace")

    def ensure(self) -> subprocess.Popen[bytes]:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            return proc
        self._reap()
        self._buffer = b""
        self._close_stderr()
        self._stderr = tempfile.TemporaryFile()  # noqa: SIM115 - closed with the worker
        try:
            proc = subprocess.Popen(
                [
                    self._python,
                    "-m",
                    "behemath.worker",
                    "--memory-mb",
                    str(self._limits.worker_memory_mb),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr,
            )
        except (OSError, ValueError):
            raise RuntimeError("the worker process did not start") from None
        self._proc = proc
        try:
            line = self._read_line(proc, time.monotonic() + _START_TIMEOUT_S)
            if json.loads(line).get("ready") is not True:
                raise ValueError
        except (_Gone, _Late, ValueError, AttributeError):
            self.kill()
            raise RuntimeError("the worker process did not start") from None
        return proc

    def _read_line(self, proc: subprocess.Popen[bytes], deadline: float) -> bytes:
        assert proc.stdout is not None
        fd = proc.stdout.fileno()
        while b"\n" not in self._buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _Late
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise _Late
            chunk = os.read(fd, 65536)
            if not chunk:
                raise _Gone
            self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line

    def _write(self, proc: subprocess.Popen[bytes], data: bytes, deadline: float) -> None:
        assert proc.stdin is not None
        fd = proc.stdin.fileno()
        os.set_blocking(fd, False)
        view = memoryview(data)
        while view:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _Late
            _, writable, _ = select.select([], [fd], [], remaining)
            if not writable:
                raise _Late
            try:
                written = os.write(fd, view[:65536])
            except BlockingIOError:
                continue
            except BrokenPipeError:
                raise _Gone from None
            view = view[written:]

    def _close_stderr(self) -> None:
        stream, self._stderr = self._stderr, None
        if stream is not None:
            with contextlib.suppress(OSError):
                stream.close()

    def kill(self) -> None:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()
        self._reap()

    def signal_stop(self) -> None:
        """Kill the process without touching its pipes: a caller may be reading them."""
        proc = self._proc
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.kill()

    def _reap(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        for stream in (proc.stdin, proc.stdout):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()
        proc.wait()

    def exchange(self, request: dict[str, Any], deadline: float) -> dict[str, Any]:
        """Send one request and wait for its reply until `deadline` (the worker must be up)."""
        proc = self._proc
        assert proc is not None
        self._write(proc, json.dumps(request).encode("utf-8") + b"\n", deadline)
        while True:
            line = self._read_line(proc, deadline)
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if isinstance(reply, dict) and reply.get("id") == request["id"]:
                return reply

    def close(self) -> None:
        proc = self._proc
        if proc is None:
            self._close_stderr()
            return
        if proc.stdin is not None:
            with contextlib.suppress(OSError):
                proc.stdin.close()
        try:
            proc.wait(timeout=_CLOSE_WAIT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
        self._reap()
        self._close_stderr()


@dataclasses.dataclass(frozen=True)
class PoolStatus:
    """The pool as the supervisor knows it, without asking any worker."""

    count: int
    alive: int
    busy: int
    restarts: int


class Supervisor:
    """A small pool of symbolic workers (`workers`, started lazily). A call takes any free
    worker; its deadline counts from `deadline` (when the call arrived), so time spent waiting
    for a worker counts against the time limit. A call whose time runs out while it waits is
    refused as busy without having been sent."""

    def __init__(self, limits: Limits, *, python: str = sys.executable, workers: int = 1) -> None:
        if not limits.time_limit_s > 0:
            raise ValueError(f"time_limit_s must be positive, got {limits.time_limit_s!r}")
        if not 1 <= workers <= MAX_WORKERS:
            raise ValueError(f"workers must be 1 to {MAX_WORKERS}, got {workers!r}")
        self._limits = limits
        self._slots = [_Worker(limits, python) for _ in range(workers)]
        self._free = threading.Condition()
        self._closed = False
        self._next_id = 0
        self._restarts = 0
        self._started: set[int] = set()

    @property
    def pid(self) -> int | None:
        """The first worker's process id, while it runs."""
        return self._slots[0].pid

    @property
    def pids(self) -> list[int]:
        return [pid for pid in (slot.pid for slot in self._slots) if pid is not None]

    @property
    def last_stderr(self) -> str:
        """The last 2000 bytes the first worker wrote to stderr, for diagnostics only."""
        return self._slots[0].last_stderr

    def status(self) -> PoolStatus:
        with self._free:
            busy = sum(slot.busy for slot in self._slots)
            alive = sum(slot.pid is not None for slot in self._slots)
            return PoolStatus(len(self._slots), alive, busy, self._restarts)

    def __enter__(self) -> Supervisor:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def start(self) -> None:
        """Start one worker now (the others start when a call first needs them)."""
        slot = self._acquire(None)
        try:
            self._ensure(slot)
        finally:
            self._release(slot)

    def _ensure(self, slot: _Worker) -> None:
        index = self._slots.index(slot)
        if slot.pid is None:
            if index in self._started:
                with self._free:
                    self._restarts += 1
            self._started.add(index)
        slot.ensure()

    def _acquire(self, deadline: float | None) -> _Worker:
        """A free worker, preferring a running one; waits until `deadline` at most. A call that
        had to wait is sent only while a useful share of its time is left (the send floor);
        otherwise it is refused as busy, never sent to time out."""
        floor = min(_MIN_SEND_S, _MIN_SEND_SHARE * self._limits.time_limit_s)
        waited = False
        with self._free:
            while True:
                if self._closed:
                    raise RuntimeError("the supervisor is closed")
                remaining = None if deadline is None else deadline - time.monotonic()
                late = remaining is not None and remaining <= floor
                free = [slot for slot in self._slots if not slot.busy]
                if free and not (waited and late):
                    slot = next((s for s in free if s.pid is not None), free[0])
                    slot.busy = True
                    return slot
                if late:
                    if free:
                        self._free.notify()  # the freed worker goes to another caller
                    raise LimitExceeded(
                        "the symbolic worker is busy",
                        hint=(
                            f"all {len(self._slots)} workers were running other calculations "
                            f"for the whole time limit ({self._limits.time_limit_s:g} s); "
                            "retry in a moment, or raise BEHEMATH_WORKERS"
                        ),
                    )
                waited = True
                self._free.wait(None if remaining is None else remaining - floor)

    def _release(self, slot: _Worker) -> None:
        with self._free:
            closed = self._closed
            if not closed:
                slot.busy = False
                self._free.notify()
        if closed:  # closed while this call ran: its worker goes too
            slot.kill()
            slot.close()

    def call(
        self,
        op: str,
        args: Mapping[str, Any],
        locale: str,
        steps: bool,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        """Run one operation. `deadline` (monotonic) is when the call must be answered; by
        default the time limit from now."""
        if deadline is None:
            deadline = time.monotonic() + self._limits.time_limit_s
        slot = self._acquire(deadline)
        try:
            reply = self._call_on(slot, op, args, locale, steps, deadline)
        finally:
            self._release(slot)
        if reply["ok"]:
            steps_out = reply.get("steps", [])
            return {
                "result": reply["result"],
                "steps": steps_out if isinstance(steps_out, list) else [],
            }
        error = reply["error"]
        cls = _ERRORS.get(error["code"])
        if cls is None:
            raise RuntimeError(_INTERNAL)
        hint = error.get("hint")
        raise cls(error["message"], hint=hint if isinstance(hint, str) else None)

    def _call_on(
        self,
        slot: _Worker,
        op: str,
        args: Mapping[str, Any],
        locale: str,
        steps: bool,
        deadline: float,
    ) -> dict[str, Any]:
        cold = slot.pid is None
        began = time.monotonic()
        self._ensure(slot)
        if cold:  # starting a worker is the pool's overhead, not the calculation's time
            deadline += time.monotonic() - began
        with self._free:
            self._next_id += 1
            request_id = self._next_id
        request = {
            "id": request_id,
            "op": op,
            "args": dict(args),
            "locale": locale,
            "steps": steps,
            "limits": dataclasses.asdict(self._limits),
        }
        try:
            reply = slot.exchange(request, deadline)
        except _Late:
            slot.kill()
            raise LimitExceeded(
                "the calculation did not finish in time",
                hint=(
                    f"the limit is {self._limits.time_limit_s:g} s; "
                    "simplify the input or raise BEHEMATH_TIME_LIMIT_S"
                ),
            ) from None
        except (_Gone, OSError):
            slot.kill()
            raise LimitExceeded(
                "the worker process stopped",
                hint=(
                    "it may have hit the time limit "
                    f"({self._limits.time_limit_s:g} s) or the memory limit "
                    f"({self._limits.worker_memory_mb} MB)"
                ),
            ) from None
        if not _well_formed(reply):
            slot.kill()
            raise RuntimeError(_MALFORMED)
        return reply

    def close(self) -> None:
        """Stop every worker: idle ones are closed, busy ones killed (their caller reaps)."""
        with self._free:
            self._closed = True
            idle = [slot for slot in self._slots if not slot.busy]
            for slot in idle:
                slot.busy = True  # no call can take it any more
            busy = [slot for slot in self._slots if slot not in idle]
            self._free.notify_all()
        for slot in busy:
            slot.signal_stop()
        for slot in idle:
            slot.close()
