"""`execute`: one catalogue entry, validated, run, as one JSON document and an exit code."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from behemath.catalogue import OPERATION
from behemath.config import Settings
from behemath.kernel.errors import BehemathError, Busy, InvalidInput, LimitExceeded, MathError
from behemath.kernel.trace import Trace
from behemath.operations.common import Call, Runner
from behemath.supervisor import Supervisor

_EXIT_CODES = {cls.code: cls.exit_code for cls in (InvalidInput, MathError, LimitExceeded, Busy)}

WRONG_FOUND = 10  # spec 8.1: `check` or `verify` found a wrong calculation (the document is ok)


class SchemaError(Exception):
    """The arguments break the operation's schema."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def exit_code_of(doc: Mapping[str, Any]) -> int:
    if doc.get("ok"):
        return 0
    return _EXIT_CODES.get(doc.get("error", {}).get("code", ""), 1)


def _schema_detail(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}" for err in exc.errors()
    )


def error_document(exc: BehemathError) -> dict[str, Any]:
    """The `ok: false` document for a domain failure (no `hint` key when there is none)."""
    error: dict[str, Any] = {"code": exc.code, "message": exc.message}
    if exc.hint is not None:
        error["hint"] = exc.hint
    return {"ok": False, "error": error}


def _size(value: object) -> int:
    return len(str(value))


def _step_docs(call: Call, trace: Trace) -> tuple[list[dict[str, Any]], bool]:
    """Render the steps; past half the output budget only the closing step is kept."""
    budget = call.settings.limits.max_output_chars // 2
    used = 0
    docs: list[dict[str, Any]] = []
    cut = False
    last = len(trace.steps) - 1
    for index, step in enumerate(trace.steps):
        if used > budget and index != last:
            cut = True
            continue
        inputs = [call.step(item) for item in step.inputs]
        result = call.step(step.result)
        used += sum(_size(item) for item in inputs) + _size(result)
        doc: dict[str, Any] = {
            "n": len(docs) + 1,
            "op": step.op,
            "inputs": inputs,
            "result": result,
        }
        if step.note is not None:
            doc["note"] = step.note
        docs.append(doc)
    return docs, cut


def _add_steps(doc: dict[str, Any], call: Call, trace: Trace) -> None:
    steps, cut = _step_docs(call, trace)
    if "value" in doc and steps and not trace.truncated and steps[-1]["result"] != doc["value"]:
        steps.append(
            {
                "n": len(steps) + 1,
                "op": "round",
                "inputs": [steps[-1]["result"]],
                "result": doc["value"],
            }
        )
    doc["steps"] = steps
    if trace.truncated or cut:
        doc["steps_truncated"] = True


def execute(
    name: str, raw: Mapping[str, Any], settings: Settings, runner: Runner | None = None
) -> tuple[dict[str, Any], int]:
    """Run one operation. A symbolic operation given no `runner` opens a one-shot worker, started
    on first use and always closed again."""
    deadline = time.monotonic() + settings.limits.time_limit_s  # waiting for a worker counts
    operation = OPERATION[name]
    if operation.needs_worker and runner is None:
        with Supervisor(settings.limits) as one_shot:
            return _execute(name, raw, settings, one_shot, deadline)
    return _execute(name, raw, settings, runner, deadline)


def _execute(
    name: str,
    raw: Mapping[str, Any],
    settings: Settings,
    runner: Runner | None,
    deadline: float,
) -> tuple[dict[str, Any], int]:
    operation = OPERATION[name]
    if not isinstance(raw, Mapping):
        raise SchemaError("arguments must be an object")
    try:
        args = operation.input_model.model_validate(dict(raw))
    except ValidationError as exc:
        raise SchemaError(_schema_detail(exc)) from None
    call = Call(
        settings=settings,
        locale=args.locale or settings.locale,
        places=args.places,
        rounding=args.rounding,
        numbers=args.numbers,
        trace=Trace() if args.steps else None,
        runner=runner,
        deadline=deadline,
    )
    try:
        body = operation.handler(args, call)
        doc: dict[str, Any] = {"ok": True, **body}
        if call.trace is not None:
            _add_steps(doc, call, call.trace)
    except BehemathError as exc:
        return error_document(exc), exc.exit_code  # small by construction
    if operation.found_wrong is not None and operation.found_wrong(doc):
        return _within_cap(doc, WRONG_FOUND, settings)
    return _within_cap(doc, 0, settings)


def emitted_size(doc: Mapping[str, Any]) -> int:
    """The UTF-8 bytes of the JSON the CLI prints for `doc` (beheaxi's encoder: ASCII escapes)."""
    return len(json.dumps(doc, default=str, allow_nan=False).encode("utf-8"))


def _within_cap(doc: dict[str, Any], code: int, settings: Settings) -> tuple[dict[str, Any], int]:
    """The one guard behind every operation's own estimate (`max_output_chars`)."""
    limit = settings.limits.max_output_chars
    size = emitted_size(doc)
    if size <= limit:
        return doc, code
    error = LimitExceeded(
        "the result is too large to return",
        hint=f"it would be {size} characters and the limit is {limit} (max_output_chars); "
        "ask for less: fewer rows or values, fewer places, or no steps",
    )
    return error_document(error), error.exit_code
