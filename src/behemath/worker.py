"""The symbolic worker: JSON lines on stdin, JSON lines on stdout (spec 10).

Run as `python -m behemath.worker`. It exits on stdin EOF, so it never outlives its parent.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import fields
from typing import Any, BinaryIO, cast, get_args

from behemath.kernel.errors import BehemathError
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale

OpRunner = Callable[[str, Mapping[str, Any], Locale, Limits, bool], dict[str, Any]]
_LOCALES: tuple[str, ...] = get_args(Locale)

_LIMIT_FIELDS = {f.name for f in fields(Limits)}


def _error(request_id: Any, code: str, message: str, hint: str | None = None) -> dict[str, Any]:
    return {
        "id": request_id,
        "ok": False,
        "error": {"code": code, "message": message, "hint": hint},
    }


def handle(request: dict[str, Any], run: OpRunner) -> tuple[dict[str, Any], bool]:
    """Answer one request. The flag says the worker must exit afterwards (suspect state)."""
    request_id = request.get("id")
    try:
        raw = request.get("limits") or {}
        limits = Limits(**{k: v for k, v in raw.items() if k in _LIMIT_FIELDS})
        locale = request.get("locale", "en")
        if locale not in _LOCALES:
            return _error(request_id, "invalid_input", f"unknown locale {locale!r}"), False
        out = run(
            request["op"],
            request.get("args") or {},
            cast(Locale, locale),
            limits,
            bool(request.get("steps", False)),
        )
        return {
            "id": request_id,
            "ok": True,
            "result": out["result"],
            "steps": out.get("steps", []),
        }, False
    except BehemathError as exc:
        return _error(request_id, exc.code, exc.message, exc.hint), False
    except MemoryError:
        return _error(request_id, "limit_exceeded", "the calculation needs too much memory"), True
    except RecursionError:
        return _error(request_id, "limit_exceeded", "the expression is nested too deeply"), True
    except Exception:  # the protocol must answer every request; no Python name leaks out
        return _error(request_id, "internal", "an unexpected error in the calculation"), False


_GRACE_S = 2.0
_POLL_S = 0.2


def _limit_memory(megabytes: int) -> None:
    try:
        import resource

        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        resource.setrlimit(resource.RLIMIT_AS, (megabytes * 1024 * 1024, hard))
    except (ValueError, OSError, ImportError):
        pass  # not enforceable on this platform; the watchdog and the time limit remain


def _peak_rss_mb() -> float:
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # bytes on macOS, kilobytes elsewhere
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024


class _Watchdog(threading.Thread):
    """Ends the process when the parent is gone, a request overruns, or memory runs out.

    The supervisor's own deadline is the primary mechanism; this only stops runaway work that
    would otherwise outlive a dead parent.
    """

    def __init__(self, parent_pid: int, memory_mb: int) -> None:
        super().__init__(daemon=True, name="behemath-watchdog")
        self._parent_pid = parent_pid
        self._memory_mb = memory_mb
        self.current: tuple[float, float] | None = None  # (started, allowed seconds)

    def begin(self, allowed_s: float) -> None:
        self.current = (time.monotonic(), allowed_s + _GRACE_S)

    def end(self) -> None:
        self.current = None

    def run(self) -> None:
        while True:
            time.sleep(_POLL_S)
            if os.getppid() != self._parent_pid:
                os._exit(0)
            current = self.current
            if current is not None and time.monotonic() - current[0] > current[1]:
                os._exit(0)
            if _peak_rss_mb() > self._memory_mb:
                os._exit(0)


def _send(out: BinaryIO, doc: dict[str, Any]) -> None:
    out.write(json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n")
    out.flush()


def _allowed_seconds(request: dict[str, Any]) -> float:
    raw = request.get("time_limit_s")
    if raw is None:
        raw = (request.get("limits") or {}).get("time_limit_s")
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw <= 0:
        return Limits().time_limit_s
    return float(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="behemath.worker")
    parser.add_argument("--memory-mb", type=int, default=Limits().worker_memory_mb)
    options = parser.parse_args(argv)
    parent_pid = os.getppid()
    protocol = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # a stray C-level write to fd 1 cannot enter the protocol
    sys.stdout = sys.stderr  # nor can a stray print
    _limit_memory(options.memory_mb)
    import sympy

    from behemath.kernel.symbolic import ops

    watchdog = _Watchdog(parent_pid, options.memory_mb)
    watchdog.start()
    _send(protocol, {"ready": True, "sympy": sympy.__version__})
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError
        except ValueError:
            _send(protocol, _error(None, "internal", "bad request"))
            continue
        watchdog.begin(_allowed_seconds(request))
        try:
            reply, stop = handle(request, ops.run)
        finally:
            watchdog.end()
        try:
            _send(protocol, reply)
        except (ValueError, TypeError):
            _send(protocol, _error(reply.get("id"), "internal", "unserialisable result"))
        if stop:
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
