"""An argument that is already in percent reads `12%` as 12 %, the same as `12`."""

from __future__ import annotations

from typing import Any

import pytest

from behemath.config import Settings
from behemath.run import execute

PERCENT_ARGUMENTS: list[tuple[str, str, dict[str, Any], str]] = [
    ("percent-apply", "percent", {"base": "200"}, "224"),
    ("loan-schedule", "rate", {"principal": "10000", "periods": 3}, "3400.22"),
    ("future-value", "rate", {"present": "1000", "periods": 1}, "1120"),
    ("present-value", "rate", {"future": "1120", "periods": 1}, "1000"),
    ("simple-interest", "rate", {"principal": "1000", "periods": 1}, "1120"),
    ("npv", "rate", {"cashflows": ["-100", "112"]}, "0"),
]


def run(name: str, **args: Any) -> dict[str, Any]:
    return execute(name, args, Settings())[0]


@pytest.mark.parametrize(("name", "argument", "rest", "expected"), PERCENT_ARGUMENTS)
def test_a_percent_sign_does_not_change_a_percent_argument(
    name: str, argument: str, rest: dict[str, Any], expected: str
) -> None:
    plain = run(name, **rest, steps=True, **{argument: "12"})
    assert (plain["payment"] if name == "loan-schedule" else plain)["value"] == expected
    for written in ("12%", " 12% ", "+12%", "12.0%"):
        assert run(name, **rest, steps=True, **{argument: written}) == plain, written


@pytest.mark.parametrize(("name", "argument", "rest", "expected"), PERCENT_ARGUMENTS)
def test_a_doubled_percent_sign_is_refused(
    name: str, argument: str, rest: dict[str, Any], expected: str
) -> None:
    doc = run(name, **rest, **{argument: "12%%"})
    assert doc["ok"] is False and doc["error"]["code"] == "invalid_input"
    assert f"`{argument}`" in doc["error"]["message"]


def test_signs_and_decimals_of_a_percent_argument() -> None:
    assert run("percent-apply", base="200", percent="-12%")["value"] == "176"
    assert run("percent-apply", base="200", percent="12,5%", locale="ru")["value"] == "225"
    assert run("percent-apply", base="200", percent="0.12")["value"] == "200.24"  # 0.12 %


def test_a_percent_elsewhere_is_still_a_hundredth() -> None:
    assert run("calculate", expression="12%")["value"] == "0.12"
    assert run("percent-apply", base="50%", percent="100%")["value"] == "1"
