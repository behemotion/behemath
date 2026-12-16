"""No document is larger than `max_output_chars` (final review C2): `shares` refuses early, and
one generic guard in `execute` stands behind every operation's own estimate."""

import json
from dataclasses import replace
from typing import Any

import pytest

from behemath.config import Settings
from behemath.kernel.limits import Limits
from behemath.operations import arith
from behemath.run import execute

S = Settings()


def emitted_size(doc: dict[str, Any]) -> int:
    """The UTF-8 bytes of the JSON the CLI prints (beheaxi's encoder)."""
    return len(json.dumps(doc, default=str, allow_nan=False).encode("utf-8"))


def capped(chars: int) -> Settings:
    return replace(S, limits=replace(Limits(), max_output_chars=chars))


@pytest.fixture
def no_shares_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any, **__: Any) -> Any:
        raise AssertionError("the rows were built")

    monkeypatch.setattr(arith, "shares", refuse)


@pytest.mark.parametrize(
    "args",
    [
        {"values": ["9" * 1999] * 3000},
        {"values": [1] * 40000, "labels": ["L" * 200] * 40000},
    ],
    ids=["long-values", "long-labels"],
)
def test_the_review_shares_inputs_are_refused_before_the_rows_are_built(
    args: dict[str, Any], no_shares_kernel: None
) -> None:
    doc, code = execute("shares", args, S)
    assert code == 13 and doc["error"]["code"] == "limit_exceeded"
    assert emitted_size(doc) < 1000


def test_the_generic_guard_refuses_an_oversized_document() -> None:
    doc, code = execute("format", {"value": "7" * 1999}, capped(3000))
    assert code == 13 and doc["ok"] is False and doc["error"]["code"] == "limit_exceeded"
    assert "3000" in doc["error"]["hint"] and emitted_size(doc) < 1000


def test_the_guard_counts_escaped_characters() -> None:
    # the CLI escapes non-ASCII text, so `×` costs six bytes there
    text = "×" * 1500
    doc, code = execute("shares", {"values": [1], "labels": [text]}, capped(5000))
    assert code == 13 and doc["error"]["code"] == "limit_exceeded"


_ROWS = [
    {"g": f"group-{i}", "v": i, "w": i % 7, "d": f"2026-01-{i % 28 + 1:02d}"} for i in range(400)
]
_CAP = 3000

HOSTILE: list[tuple[str, dict[str, Any]]] = [
    ("calculate", {"expression": " + ".join(["1/3"] * 300), "steps": True}),
    ("format", {"value": "1" * 1999}),
    ("round", {"value": "1" * 1999}),
    ("percent-change", {"old": "1" * 2000, "new": "3" * 2000}),
    ("shares", {"values": list(range(1, 400))}),
    ("check", {"text": " ".join(f"{i} + {i} = {2 * i + 1}." for i in range(300))}),
    ("verify", {"expression": "1" * 1500 + " * 3", "claimed": "1", "steps": True}),
    ("aggregate", {"rows": _ROWS, "agg_fields": {"v": "sum"}, "group_field": "g"}),
    ("stats", {"rows": _ROWS, "metric_field": "v", "group_field": "g"}),
    ("diff", {"rows_a": _ROWS, "rows_b": _ROWS, "key_field": "g", "value_fields": ["v"]}),
    ("rank", {"rows": _ROWS, "metric_field": "v", "group_field": "g"}),
    ("anomalies", {"rows": _ROWS, "metric_field": "v", "threshold": "0.01"}),
    ("trend", {"rows": _ROWS, "metric_field": "v", "date_field": "g", "window": 1}),
    (
        "reconcile",
        {"rows": [{"x_a": i, "x_b": i + 1} for i in range(400)], "fields": ["x"]},
    ),
    ("npv", {"rate": "7", "cashflows": [str(i) for i in range(400)], "steps": True}),
    ("loan-schedule", {"principal": 100000, "rate": 12, "periods": 360}),
    ("calculate-units", {"expression": " + ".join(["1 kg"] * 300), "steps": True}),
    ("expand", {"expression": "(x + y + 1)^30"}),
    ("solve", {"equations": "x^60 = 1", "domain": "complex"}),
]


@pytest.mark.parametrize(("name", "args"), HOSTILE, ids=[name for name, _ in HOSTILE])
def test_no_document_exceeds_the_cap(name: str, args: dict[str, Any]) -> None:
    doc, code = execute(name, args, capped(_CAP))
    assert emitted_size(doc) <= _CAP, (name, emitted_size(doc))
    if not doc["ok"]:
        assert code == 13 and doc["error"]["code"] == "limit_exceeded"
