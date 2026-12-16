from typing import Any

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import Limits
from behemath.worker import handle


def request(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": 7,
        "op": "x",
        "args": {"a": 1},
        "locale": "en",
        "steps": True,
        "limits": {"max_depth": 5},
    }
    return {**base, **over}


def test_success_passes_arguments_and_limits() -> None:
    seen: list[Any] = []

    def run(
        op: str, args: dict[str, Any], locale: str, limits: Limits, steps: bool
    ) -> dict[str, Any]:
        seen.append((op, args, locale, limits, steps))
        return {"result": {"v": 1}, "steps": [1]}

    reply, stop = handle(request(), run)
    assert reply == {"id": 7, "ok": True, "result": {"v": 1}, "steps": [1]}
    assert not stop
    assert seen == [("x", {"a": 1}, "en", Limits(max_depth=5), True)]


def test_domain_errors_keep_their_code() -> None:
    for cls in (InvalidInput, MathError, LimitExceeded):

        def run(*_: Any, cls: type = cls) -> dict[str, Any]:
            raise cls("m", hint="h")

        reply, stop = handle(request(), run)
        assert reply["error"] == {"code": cls.code, "message": "m", "hint": "h"}  # type: ignore[attr-defined]
        assert not stop


def test_memory_and_recursion_errors_stop_the_worker() -> None:
    for exc, text in ((MemoryError, "memory"), (RecursionError, "nested")):

        def run(*_: Any, exc: type = exc) -> dict[str, Any]:
            raise exc()

        reply, stop = handle(request(), run)
        assert reply["error"]["code"] == "limit_exceeded" and text in reply["error"]["message"]
        assert stop


def test_other_exceptions_are_internal_and_name_nothing() -> None:
    def run(*_: Any) -> dict[str, Any]:
        raise KeyError("secret detail")

    reply, stop = handle(request(), run)
    assert reply["error"] == {
        "code": "internal",
        "message": "an unexpected error in the calculation",
        "hint": None,
    }
    assert not stop


def test_unknown_locale_is_invalid_input() -> None:
    def run(*_: Any) -> dict[str, Any]:
        raise AssertionError

    reply, stop = handle(request(locale="xx"), run)
    assert reply["error"]["code"] == "invalid_input" and not stop
