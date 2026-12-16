"""Irrational special parameter values (final review I1) and the neutral internal error."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from behemath.config import Settings
from behemath.run import execute
from behemath.supervisor import Supervisor
from behemath.worker import handle

S = Settings()
README = (Path(__file__).resolve().parent.parent / "README.md").read_text("utf-8")

CASES = [
    ("(a^2-2)*x = 1", "x", {"sqrt(2)", "-sqrt(2)"}),
    ("(a^2-2)*x = a", "x", {"sqrt(2)", "-sqrt(2)"}),
    ("(a^2+a-1)*x = 2", "x", None),
    ("a*x + y = 2; 2*x + a*y = 2", "x y", {"sqrt(2)", "-sqrt(2)"}),
    ("a*x + y = 3; 3*x + a*y = 1", "x y", {"sqrt(3)", "-sqrt(3)"}),
]


@pytest.fixture(scope="module")
def sup() -> Iterator[Supervisor]:
    with Supervisor(S.limits) as supervisor:
        yield supervisor


def _shape(doc: dict[str, Any]) -> tuple[Any, ...]:
    rows = sorted(
        tuple(sorted((name, cell.get("expression")) for name, cell in row.items()))
        for row in doc["solutions"]
    )
    return doc["kind"], doc["count"], tuple(rows)


@pytest.mark.parametrize(("equations", "unknowns", "values"), CASES)
def test_irrational_special_values_are_solved_exactly(
    sup: Supervisor, equations: str, unknowns: str, values: set[str] | None
) -> None:
    doc, code = execute("solve", {"equations": equations, "for": unknowns}, S, sup)
    assert code == 0 and doc["ok"] is True, doc
    assert doc["kind"] == "parametric"
    cases = doc["special_cases"]
    found = set()
    for case in cases:
        match = re.fullmatch(r"a = (.+)", case["when"])
        assert match, case["when"]
        found.add(match.group(1))
        # the case agrees with a solve that has no parameter left
        plain = equations.replace("a", f"({match.group(1)})")
        again, code = execute("solve", {"equations": plain, "for": unknowns}, S, sup)
        assert code == 0, again
        assert _shape(again) == _shape(case["result"]), (case, again)
    assert any("sqrt" in value for value in found)
    if values is not None:
        assert values <= found


def test_an_unexpected_worker_exception_is_neutral() -> None:
    def broken(*_: Any) -> dict[str, Any]:
        raise TypeError("cannot create mpf from sqrt(2)")

    reply, stop = handle({"id": 7, "op": "solve"}, broken)
    assert reply["ok"] is False and reply["error"]["code"] == "internal"
    text = f"{reply['error']['message']} {reply['error']['hint']}"
    assert "TypeError" not in text and "mpf" not in text and not stop


class Failing:
    def call(self, *_: Any, **__: Any) -> dict[str, Any]:
        raise RuntimeError("internal error in the symbolic worker")


def test_an_internal_failure_is_a_documented_outcome() -> None:
    doc, code = execute("solve", {"equations": "x = 1"}, S, Failing())
    assert doc["ok"] is False and doc["error"]["code"] == "internal"
    assert "Error" not in doc["error"]["message"] + doc["error"]["hint"]
    assert code == 1
    assert re.search(r"^\| 1 \| `internal`", README, re.MULTILINE)
