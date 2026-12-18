"""`check` reads prose as it did on v0.1.3 (expansion spec 5.1): the fixture was written by
v0.1.3 code and is never regenerated to make this test pass."""

import json
from pathlib import Path

import pytest

from behemath.config import Settings
from behemath.run import execute

FIXTURE = Path(__file__).with_name("check_frozen.json")

TEXTS = [
    "sum (120 + 30)",
    "Total sum (120 + 30) = 150",
    "mean (10 + 20) / 2 = 15",
    "5! = 120",
    "3! + 1 = 8",
    "an angle of 30° and 20 + 10 = 40",
    "30 deg + 15 = 45",
    "1e3 + 1 = 1001",
    "2.5E-3 × 2 = 0.005",
    "sin(30) + 1 = 2",
    "log(8; 2) = 3",
    "gcd(12; 18) = 6",
    "root(27; 3) = 3",
    "sqrt(16) = 4",
    "max(3; 5) = 6",
    "ln(1) + 2 = 3",
    "430 thousand (620 × 24 × 30)",
    "mod (7 + 3) = 10",
    "факториал 5! равен 120, а 2 + 2 = 5",
]

# verify's text form: a statement without `=` in `expression`, its claim in `claimed`
# (the counterparts of texts 1, 4, 6 and 8 above).
VERIFY = [
    ("sum (120 + 30)", "150"),
    ("5!", "120"),
    ("an angle of 30° and 20 + 10", "40"),
    ("1e3 + 1", "1001"),
]


def _run(op: str, args: dict[str, object]) -> object:
    try:
        doc, code = execute(op, args, Settings())
    except Exception as error:  # the fixture freezes a raise too
        return {"raised": type(error).__name__}
    return {"code": code, "doc": doc}


def documents() -> dict[str, object]:
    out: dict[str, object] = {}
    for text in TEXTS:
        out[text] = _run("check", {"text": text, "corrections": True, "locale": "en"})
    for expression, claimed in VERIFY:
        out[f"verify:{expression}"] = _run(
            "verify", {"expression": expression, "claimed": claimed, "locale": "en"}
        )
    return out


KEYS = [*TEXTS, *(f"verify:{expression}" for expression, _ in VERIFY)]


@pytest.mark.parametrize("key", KEYS)
def test_check_reads_prose_as_on_0_1_3(key: str) -> None:
    frozen = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert documents()[key] == frozen[key]


def test_check_has_its_own_ten_function_names() -> None:
    from behemath.kernel import check

    expected = frozenset(
        {"sqrt", "abs", "min", "max", "round", "floor", "ceil", "ln", "log10", "exp"}
    )
    assert expected == check._FUNCTIONS
    assert "FUNCTIONS" not in vars(check)
