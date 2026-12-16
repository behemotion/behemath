"""Every count-like field is a JSON integer on every verb (final review minor 5)."""

from collections.abc import Iterator
from typing import Any

import pytest

from behemath.catalogue import OPERATIONS
from behemath.config import Settings
from behemath.run import execute
from behemath.supervisor import Supervisor

COUNTS = {
    "count",
    "n",
    "checked",
    "flagged",
    "points",
    "rank",
    "periods_paid",
    "groups",
    "rows",
    "critical_rows",
    "missing_rows",
    "critical",
    "missing",
    "wrong",
    "row",
    "period",
    "start",
    "end",
}
EXTRA = {
    "reconcile": {
        "rows": [{"x_a": 1, "x_b": 2}, {"x_a": 1}],
        "fields": ["x"],
    },
}


@pytest.fixture(scope="module")
def sup() -> Iterator[Supervisor]:
    with Supervisor(Settings().limits) as supervisor:
        yield supervisor


def _scalars(node: Any, path: str = "") -> Iterator[tuple[str, str, Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, dict | list):
                yield from _scalars(value, f"{path}/{key}")
            else:
                yield f"{path}/{key}", key, value
    elif isinstance(node, list):
        for value in node:
            yield from _scalars(value, f"{path}[]")


@pytest.mark.parametrize("op", OPERATIONS, ids=lambda op: op.name)
@pytest.mark.parametrize("numbers", ["string", "json"])
def test_counts_are_integers(op: Any, numbers: str, sup: Supervisor) -> None:
    for args in (op.example, EXTRA.get(op.name)):
        if args is None:
            continue
        doc, _ = execute(op.name, {**args, "numbers": numbers, "steps": True}, Settings(), sup)
        assert doc["ok"] is True, doc
        for path, key, value in _scalars({k: v for k, v in doc.items() if k != "steps"}):
            if key in COUNTS and value is not None and not isinstance(value, bool):
                assert type(value) is int, (op.name, path, value)
