"""Human mode marks every inexact value the same way, `≈` before it (final review I5)."""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from behemath.catalogue import OPERATIONS
from behemath.cli import app

ROWS = [{"a": 1, "b": 2}, {"a": 2, "b": 3}, {"a": 3, "b": 5}]
LINE = [{"a": 1, "b": 2}, {"a": 2, "b": 4}, {"a": 3, "b": 6}]

# operation -> (arguments giving an inexact value, arguments giving only exact values)
CASES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "calculate": ({"expression": "1/3"}, {"expression": "0.1 + 0.2"}),
    "percent-of": ({"part": 1, "whole": 3}, {"part": 1, "whole": 4}),
    "percent-change": ({"old": 3, "new": 4}, {"old": 4, "new": 5}),
    "percent-apply": ({"base": 1, "percent": "33.333", "places": 1}, {"base": 200, "percent": 15}),
    "shares": ({"values": [1, 1, 1], "labels": ["a", "b", "c"]}, {"values": [1, 1, 2]}),
    "round": ({"value": "2.5"}, {"value": "2", "places": 2}),
    "format": ({"value": "1.25", "places": 1}, {"value": 446400}),
    "check": ({"text": "10 / 3 = 3.5"}, {"text": "2 + 2 = 5"}),
    "verify": (
        {"expression": "10/3", "claimed": "3.33"},
        {"expression": "24 × 35", "claimed": "840"},
    ),
    "correlate": (
        {"rows": ROWS, "field_a": "a", "field_b": "b"},
        {"rows": LINE, "field_a": "a", "field_b": "b"},
    ),
    "solve": ({"equations": "x^5 + x + 3 = 0"}, {"equations": "2x = 4"}),
    "simplify": ({"expression": "sqrt(2)*1.5"}, {"expression": "2 + 2"}),
    "expand": ({"expression": "(sqrt(2) + 1)^2"}, {"expression": "(1 + 1)^2"}),
    "factor": ({"expression": "sqrt(8)"}, {"expression": "6"}),
    "differentiate": ({"expression": "x*sqrt(2)"}, {"expression": "3x"}),
    "integrate": (
        {"expression": "exp(-x^2)", "from": 0, "to": 1},
        {"expression": "x", "from": 0, "to": 2},
    ),
    "substitute": (
        {"expression": "sqrt(x)", "values": "x=2"},
        {"expression": "x + 1", "values": "x=2"},
    ),
    "npv": ({"rate": 10, "cashflows": [-100, 50, 70]}, {"rate": 0, "cashflows": [-100, 50, 70]}),
    "irr": ({"cashflows": [-100, 50, 70]}, {"cashflows": [-100, 110]}),
    "loan-schedule": (
        {"principal": 1000, "rate": 10, "periods": 3},
        {"principal": 1000, "rate": 12, "periods": 1},
    ),
    "future-value": (
        {"present": 100, "rate": 3, "periods": 7, "places": 2},
        {"present": 100, "rate": 10, "periods": 1},
    ),
    "present-value": (
        {"future": 100, "rate": 3, "periods": 7},
        {"future": 110, "rate": 10, "periods": 1},
    ),
    "cagr": ({"start": 1, "end": 3, "periods": 2}, {"start": 100, "end": 121, "periods": 2}),
    "simple-interest": (
        {"principal": 1000, "rate": "3.333", "periods": 1, "places": 1},
        {"principal": 1000, "rate": 12, "periods": 1},
    ),
    "convert": (
        {"value": 1, "from": "mi", "to": "km", "places": 2},
        {"value": 1, "from": "km", "to": "m"},
    ),
    "calculate-units": ({"expression": "1 m / 3"}, {"expression": "120 t + 500 kg"}),
}


def _inexact(node: Any) -> bool:
    if isinstance(node, dict):
        return node.get("exact") is False or any(_inexact(v) for v in node.values())
    if isinstance(node, list):
        return any(_inexact(v) for v in node)
    return False


def test_every_operation_with_exactness_has_a_case() -> None:
    marked = set()
    for op in OPERATIONS:
        schema = json.dumps(op.output_model.model_json_schema(mode="serialization"))
        if '"exact"' in schema:
            marked.add(op.name)
    assert marked | {"solve"} == set(CASES)  # solve's numeric cells carry `exact` too


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in [n for n in os.environ if n.startswith("BEHEMATH_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))


def both(
    name: str, args: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[dict[str, Any], str]:
    path = tmp_path / "args.json"
    path.write_text(json.dumps(args))
    app.main([name, "--input", str(path), "--json"])
    doc = json.loads(capsys.readouterr().out)
    app.main([name, "--input", str(path)])
    return doc, capsys.readouterr().out


@pytest.mark.parametrize("name", sorted(CASES))
def test_inexact_values_carry_the_mark(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    inexact, exact = CASES[name]
    doc, human = both(name, inexact, tmp_path, capsys)
    assert doc["ok"] is True and _inexact(doc), doc
    assert "≈" in human and "(inexact)" not in human, human
    doc, human = both(name, exact, tmp_path, capsys)
    assert doc["ok"] is True and not _inexact(doc), doc
    assert "≈" not in human and "(inexact)" not in human, human
