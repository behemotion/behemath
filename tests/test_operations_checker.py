import json
import os
from pathlib import Path
from typing import Any

import pytest

from behemath.catalogue import OPERATION
from behemath.cli import app
from behemath.config import Settings
from behemath.run import SchemaError, execute
from tests.timing import budget

S = Settings()


def run(name: str, **args: Any) -> tuple[dict[str, Any], int]:
    return execute(name, args, S)


def fail(name: str, **args: Any) -> dict[str, Any]:
    doc, code = execute(name, args, S)
    assert (
        doc["ok"] is False
        and code
        == {"invalid_input": 11, "math_error": 12, "limit_exceeded": 13}[doc["error"]["code"]]
    )
    return doc["error"]  # type: ignore[no-any-return]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in [n for n in os.environ if n.startswith("BEHEMATH_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))


def cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = app.main(list(argv))
    return code, capsys.readouterr().out


# --- verify ----------------------------------------------------------------------------------


def test_verify_right() -> None:
    doc, code = run("verify", expression="24 × 35", claimed="840")
    assert code == 0
    assert doc == {
        "ok": True,
        "right": True,
        "expression": "24 × 35",
        "written": "840",
        "claimed": "840",
        "correct": "840",
        "exact": True,
        "formatted": "840",
        "reading": "plain",
        "tolerance": "0.5",
    }


def test_verify_wrong_exits_10() -> None:
    doc, code = run("verify", expression="620 × 24 × 30", claimed="430 thousand")
    assert code == 10
    assert doc == {
        "ok": True,
        "right": False,
        "expression": "620 × 24 × 30",
        "written": "430 thousand",
        "claimed": "430000",
        "correct": "446400",
        "exact": True,
        "formatted": "446,400",
        "reading": "units",
        "tolerance": "500",
        "suggested": "446 thousand",
    }


def test_verify_ru_forms_and_rounding_the_author_applied() -> None:
    doc, code = run("verify", expression="1 385,1 / 3", claimed="461,7", locale="ru")
    assert code == 0 and doc["right"] is True
    assert (doc["correct"], doc["exact"], doc["formatted"]) == ("461.7", True, "461,7")
    doc, code = run("verify", expression="10 / 3", claimed="3,3", locale="ru")
    assert code == 0 and (doc["correct"], doc["exact"], doc["tolerance"]) == (
        "3.333333",
        False,
        "0.05",
    )
    doc, code = run("verify", expression="10 / 3", claimed="3,30", locale="ru")
    assert code == 10 and doc["suggested"] == "3,33"


def test_verify_percent_and_vars() -> None:
    doc, code = run(
        "verify",
        expression="part / whole",
        claimed="12,5%",
        vars={"part": 45, "whole": 360},
        locale="ru",
    )
    assert code == 0 and (doc["reading"], doc["claimed"], doc["correct"]) == (
        "percent",
        "12.5",
        "12.5",
    )
    doc, code = run("verify", expression="45 / 360 * 100", claimed="12.5%")
    assert code == 0 and doc["correct"] == "12.5"


def test_verify_integer_claim_and_json_numbers() -> None:
    doc, code = run("verify", expression="24 × 35", claimed=840, numbers="json")
    assert code == 0 and (doc["written"], doc["claimed"], doc["correct"], doc["tolerance"]) == (
        "840",
        840,
        840,
        0.5,
    )


def test_verify_steps_end_with_the_comparison() -> None:
    doc, code = run("verify", expression="45 / 180", claimed="26%", steps=True)
    assert code == 10
    assert doc["steps"] == [
        {"n": 1, "op": "divide", "inputs": ["45", "180"], "result": "0.25"},
        {
            "n": 2,
            "op": "multiply",
            "inputs": ["0.25", "100"],
            "result": "25",
            "note": "ratio to percent",
        },
        {
            "n": 3,
            "op": "compare",
            "inputs": ["25", "26"],
            "result": "wrong",
            "note": "allowed difference 0.5",
        },
    ]


def test_verify_errors() -> None:
    assert fail("verify", expression="1 / 0", claimed="1")["code"] == "math_error"
    error = fail("verify", expression="2 + 2", claimed="four")
    assert error["code"] == "invalid_input" and error["message"].startswith("`claimed`:")
    assert fail("verify", expression="2 +", claimed="4")["code"] == "invalid_input"
    assert (
        fail("verify", expression="1,5 + 1", claimed="2.5")["code"] == "invalid_input"
    )  # en comma
    assert fail("verify", expression="2 ^ 100000", claimed="1")["code"] == "limit_exceeded"
    assert (
        fail("verify", expression="2 + 2", claimed="5 млн%", locale="ru")["code"] == "invalid_input"
    )


@pytest.mark.parametrize(
    ("args", "word"),
    [
        ({"expression": "1"}, "claimed"),
        ({"claimed": "1"}, "expression"),
        ({"expression": "1", "claimed": 2.5}, "claimed"),
        ({"expression": "1", "claimed": True}, "claimed"),
    ],
)
def test_verify_schema(args: dict[str, Any], word: str) -> None:
    with pytest.raises(SchemaError) as caught:
        execute("verify", args, S)
    assert word in caught.value.detail


def test_verify_on_the_cli(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = cli(
        capsys, "verify", "--expression", "620 × 24 × 30", "--claimed", "430 thousand", "--json"
    )
    assert code == 10 and json.loads(out)["correct"] == "446400"
    code, out = cli(capsys, "verify", "--expression", "620 × 24 × 30", "--claimed", "430 thousand")
    assert code == 10
    assert out.splitlines() == [
        "wrong: 620 × 24 × 30 = 446,400, written 430 thousand; write 446 thousand"
    ]
    code, out = cli(
        capsys, "verify", "--expression", "10 / 3", "--claimed", "3,3", "--locale", "ru"
    )
    assert code == 0 and out.splitlines() == ["right: 10 / 3 ≈ 3,333333, written 3,3"]


def test_verify_in_the_catalogue() -> None:
    op = OPERATION["verify"]
    assert (op.area, op.pinned, op.needs_worker) == ("B", False, False)
    assert op.found_wrong is not None and op.human is not None


# --- check -----------------------------------------------------------------------------------

ACCEPTANCE = "The warehouse holds 430 thousand (620 × 24 × 30) boxes."


def test_check_acceptance_case() -> None:
    doc, code = run("check", text=ACCEPTANCE)
    assert code == 10
    assert doc == {
        "ok": True,
        "count": 1,
        "wrong": 1,
        "calculations": [
            {
                "shape": "parenthesized",
                "expression": "620 × 24 × 30",
                "written": "430 thousand",
                "value": "430000",
                "right": False,
                "correct": "446400",
                "exact": True,
                "formatted": "446,400",
                "reading": "units",
                "tolerance": "500",
                "suggested": "446 thousand",
                "start": 20,
                "end": 48,
                "result_start": 20,
                "result_end": 32,
            }
        ],
        "unchecked": [],
    }


def test_check_all_right_exits_0_and_lists_everything() -> None:
    text = "Пекарня: 120 × 3 = 360 булочек, доля 90 / 360 = 25 %, мука 1,2 + 0,8 = 2 тыс. кг."
    doc, code = run("check", text=text, locale="ru")
    assert code == 0 and (doc["count"], doc["wrong"], doc["unchecked"]) == (3, 0, [])
    assert [
        (c["expression"], c["written"], c["correct"], c["formatted"], c["reading"])
        for c in doc["calculations"]
    ] == [
        ("120 × 3", "360", "360", "360", "plain"),
        ("90 / 360", "25 %", "25", "25", "percent"),
        ("1,2 + 0,8", "2 тыс.", "2000", "2 000", "scaled"),
    ]


def test_check_corrections_in_three_locales() -> None:
    doc, _ = run("check", text=ACCEPTANCE, corrections=True)
    assert (
        doc["calculations"][0]["correction"]
        == "620 × 24 × 30 = 446.4 thousand, not 430 thousand; write 446 thousand."
    )
    doc, _ = run("check", text="Школа: 24 × 35 = 830 тетрадей.", locale="ru", corrections=True)
    assert doc["calculations"][0]["correction"] == "24 × 35 = 840, а не 830."
    doc, _ = run("check", text="Мектеп: 24 × 35 = 830 дәптер.", locale="kk", corrections=True)
    assert doc["calculations"][0]["correction"] == "24 × 35 = 840, 830 емес."
    doc, _ = run("check", text="24 × 35 = 840", corrections=True)
    assert "correction" not in doc["calculations"][0]  # only wrong ones carry a sentence


def test_check_says_what_it_could_not_judge() -> None:
    doc, code = run("check", text="The bakery sold 1,5 + 2 = 3,5 kg and 1 / 0 = 5 pies.")
    assert code == 0 and doc["count"] == 0 and doc["wrong"] == 0
    assert doc["unchecked"] == [
        {
            "shape": "equals",
            "start": 16,
            "end": 29,
            "text": "1,5 + 2 = 3,5",
            "message": "ambiguous comma",
            "hint": "in locale en a comma groups thousands (`1,385`); write a decimal as `1.5`, or pass locale ru",
        },
        {
            "shape": "equals",
            "start": 37,
            "end": 46,
            "text": "1 / 0 = 5",
            "message": "division by zero",
            "hint": "the divisor `0` is 0",
        },
    ]


def test_check_places_and_json_numbers() -> None:
    doc, code = run("check", text="10 / 3 = 3,33", locale="ru", places=2, numbers="json")
    assert code == 0
    item = doc["calculations"][0]
    assert (
        item["value"],
        item["correct"],
        item["exact"],
        item["formatted"],
        item["tolerance"],
    ) == (3.33, 3.33, False, "3,33", 0.005)


def test_check_steps() -> None:
    doc, _ = run("check", text="24 × 35 = 840", steps=True)
    assert doc["steps"] == [
        {"n": 1, "op": "multiply", "inputs": ["24", "35"], "result": "840"},
        {
            "n": 2,
            "op": "compare",
            "inputs": ["840", "840"],
            "result": "right",
            "note": "allowed difference 0.5",
        },
    ]
    assert "steps" not in run("check", text="24 × 35 = 840")[0]


def test_check_empty_text_and_limits() -> None:
    assert run("check", text="") == (
        {"ok": True, "count": 0, "wrong": 0, "calculations": [], "unchecked": []},
        0,
    )
    assert fail("check", text="1" * 200_001)["code"] == "limit_exceeded"
    with pytest.raises(SchemaError):
        execute("check", {}, S)


def test_check_on_the_cli(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = cli(capsys, "check", "--text", ACCEPTANCE, "--json")
    assert code == 10 and json.loads(out)["calculations"][0]["correct"] == "446400"
    code, out = cli(capsys, "check", "--text", ACCEPTANCE + " Also 1 / 0 = 5.")
    assert code == 10
    assert out.splitlines() == [
        "1 checked, 1 wrong, 1 unchecked",
        "wrong at 20: 620 × 24 × 30 = 446,400, written 430 thousand; write 446 thousand",
        "unchecked at 61: 1 / 0 = 5: division by zero",
    ]
    code, out = cli(capsys, "check", "--text", ACCEPTANCE, "--corrections")
    assert (
        out.splitlines()[1]
        == "620 × 24 × 30 = 446.4 thousand, not 430 thousand; write 446 thousand."
    )
    code, out = cli(capsys, "check", "--text", "24 × 35 = 840")
    assert code == 0 and out.splitlines() == ["1 checked, 0 wrong, 0 unchecked"]


def test_check_in_the_catalogue() -> None:
    op = OPERATION["check"]
    assert (op.area, op.pinned, op.needs_worker, op.tool) == ("B", True, False, "behemath_check")


# --- the review's regression list (review-report.md, "Regression list") ----------------------


def verdicts(text: str, locale: str = "ru") -> list[str]:
    """Each found calculation in text order: right / wrong / unchecked."""
    doc, code = run("check", text=text, locale=locale)
    assert doc["ok"] is True
    items = [(c["start"], "right" if c["right"] else "wrong") for c in doc["calculations"]]
    items += [(u["start"], "unchecked") for u in doc["unchecked"]]
    assert code == (10 if any(v == "wrong" for _, v in items) else 0)
    return [v for _, v in sorted(items)]


R, W, U = "right", "wrong", "unchecked"

REGRESSIONS: list[tuple[str, str, list[str]]] = [
    ("10 / 3 = 3,33", "ru", [R]),
    ("10 / 3 = 3,34", "ru", [W]),
    ("2 / 3 = 0,67", "ru", [R]),
    ("2 / 3 = 0,66", "ru", [W]),
    ("2 / 3 = 0,7", "ru", [W]),  # decision B: one digit after =
    ("1 / 8 = 0,13", "ru", [R]),
    ("1 / 8 = 0,12", "ru", [R]),
    ("5 / 2 = 2,50", "ru", [R]),
    ("10 / 3 = 3,330", "ru", [W]),
    ("0,1 + 0,2 = 0,3", "ru", [R]),
    ("3 − 5 = −2", "ru", [R]),
    ("3 - 5 = -2", "ru", [R]),
    ("3 − 5 = 2", "ru", [W]),
    ("2 × 3 = -6", "ru", [W]),
    ("-5 + 3 = -2", "ru", [R]),
    ("620 × 24 × 30 = 446 400", "ru", [R]),
    ("620 × 24 × 30 = 44 640", "ru", [W]),
    ("620 × 24 × 30 = 446 040", "ru", [W]),
    ("620 × 24 × 30 = 464 400", "ru", [W]),
    ("620 × 24 × 30 = 446 401", "ru", [W]),
    ("430 тыс. (620 × 24 × 30)", "ru", [W]),
    ("430 thousand (620 × 24 × 30)", "en", [W]),
    ("620 × 24 × 30 = 446 тыс.", "ru", [R]),
    ("620 × 24 × 30 = 0,45 млн", "ru", [R]),
    ("800 000 + 400 000 = 1,2 млн", "ru", [R]),
    ("1,2 + 0,8 = 2 млн", "ru", [R]),
    ("1 200 + 800 = 2 тыс.", "ru", [R]),
    ("Выручка 1,2 млн + 0,8 млн = 2,1 млн", "ru", [W]),
    ("30 / 120 = 25 %", "ru", [R]),
    ("30 / 120 = 25 %", "ru", [R]),
    ("30 / 120 = 26 %", "ru", [W]),
    ("30 / 120 × 100 = 25 %", "ru", [R]),
    ("100 × 30 / 120 = 25%", "ru", [R]),
    ("(45 − 30) / 30 = 50 %", "ru", [R]),
    ("25 % + 25 % = 50 %", "ru", [R]),
    ("90 / 100 − 1 = −10 %", "ru", [R]),
    ("НДС 1 000 × 12 % = 120", "ru", [R]),
    ("1 / 3 = 34 %", "ru", [W]),
    ("5 + 3 = 8 100 раз", "ru", [U]),
    ("4 + 4 = 8 000", "ru", [U]),
    ("1 / 0 = 5", "ru", [U]),
    ("2 ^ 100000 = 1", "ru", [U]),
    ("(-8) ^ (1/3) = -2", "ru", [R]),  # decision A: odd roots are real
    ("5 млн % (1+1)", "ru", [U]),
    ("pages 10–15 + 5 × 2 = 25", "ru", [U]),
    ("1,5 + 2 = 3,5", "en", [U]),
    ("2 + 2 = 3 + 1", "ru", [R]),
    ("2 + 2 = 3 + 2", "ru", [W]),
    ("620 × 24 = 14 880 × 30 = 446 400", "ru", [R, R]),
    ("620 × 24 = 14 880 × 30 = 44 640", "ru", [R, W]),
    ("620 т × 24 ч = 14 880 т × 30 сут = 446 400 т", "ru", [R, R]),
    ("Plant A 199,1 + Plant B 203,3 = 402,4", "ru", [R]),
    ("Зауыт 199,1 + цех 203,3 = 402,4", "kk", [R]),
    ("620 x 24 = 14 880", "ru", [R]),
    ("620x24 = 14 880", "ru", [R]),
    ("620 х 24 = 14 880", "ru", [R]),
    ("2 x (3 + 4) = 14", "ru", [R]),
    ("размер 2 x 3 x 4 = 25", "ru", [W]),
    ("$100 + $50 = $150", "ru", [R]),
    ("100 ₸ × 3 = 300 ₸", "ru", [R]),
    ("**446 400** (620 × 24 × 30)", "ru", [R]),
    ("620 × 24 × 30 = **446 400**", "ru", [R]),
    ("620 × 24 × 30 = __44 640__", "ru", [W]),
    ("Шаги: 1) 5 + 5 = 10; 2) 3 × 3 = 9", "ru", [R, R]),
    ("1) 2 + 2 = 4", "ru", [R]),
    ("1. 2 + 2 = 4", "ru", [R]),
    ("2.1 Results\n3 + 4 = 7", "ru", [R]),
    ("2 + 2 = 4 и 3 + 3 = 7", "ru", [R, W]),
    ("2 + 2 = 5; 2 + 2 = 5", "ru", [W, W]),
    ("Итого 3 − 5 (1 + 1)", "ru", []),
    ("Итого −5 (−2 − 3)", "ru", [R]),
    ("5 (2 + 3) и 6 (2 + 3)", "ru", [R, W]),
    ("n = 5", "ru", []),
    ("x = 3", "ru", []),
    ("S = a × b", "ru", []),
    ("p < 0.05", "ru", []),
    ("x = 2 + 3", "ru", []),
    # changed by fix-2 ruling 9: a letter next to an operator makes a formula, reported as
    # unchecked ("contains a variable") when it holds `=` and a number
    ("y = 2 * x + 1", "ru", [U]),
    ("2 + 2", "ru", []),
    ("5 (5)", "ru", []),
    ("12.03.2024", "ru", []),
    # changed by ruling 17 / the governing principle: a time cannot start a calculation, and
    # the passage is calculation-like, so it is reported as unchecked instead of vanishing
    ("10:30 + 5 = 15", "ru", [U]),
    ("5-7 = 2", "ru", []),
    ("10-15 = 5", "ru", []),
    ("Ту-154 + 2 = 156", "ru", []),
    ("v1.2.3 + 1 = 2", "ru", []),
    ("+7 (701) 123-45-67", "ru", []),
    ("10 - 15 = -5", "ru", [R]),
    ("10 -15 = -5", "ru", [R]),
    ("5 × −2 = −10", "ru", [R]),
    ("5 - -2 = 7", "ru", [R]),
    ("1,200 + 800 = 2,000", "en", [R]),
    ("1,385.1 × 2 = 2,770.2", "en", [R]),
    ("3 + 2 = 5 thousand", "en", [R]),
    ("2 * 4 = 9", "en", [W]),
    ("620 × 24 × 30 = 44 640 т", "kk", [W]),
    ("430 мың (620 × 24 × 30)", "kk", [W]),
    ("1 200 + 800 = 2 мың", "kk", [R]),
    ("30 / 120 = 25 %", "kk", [R]),
    ("1,2 млрд + 0,8 млрд = 2 млрд", "kk", [R]),
    ("😀😀 Итого 👍 620 × 24 × 30 = 44 640 т 🚀 и 2 + 2 = 5", "ru", [W, W]),
]


@pytest.mark.parametrize(("text", "locale", "expected"), REGRESSIONS)
def test_review_regression_list(text: str, locale: str, expected: list[str]) -> None:
    assert verdicts(text, locale) == expected


def test_review_regression_details() -> None:
    def first(text: str, locale: str = "ru", **extra: Any) -> dict[str, Any]:
        doc, _ = run("check", text=text, locale=locale, **extra)
        return doc["calculations"][0]  # type: ignore[no-any-return]

    assert first("10 / 3 = 3,34")["suggested"] == "3,33"
    assert first("620 × 24 × 30 = 44 640")["correct"] == "446400"
    assert (
        first("430 тыс. (620 × 24 × 30)")["reading"],
        first("430 тыс. (620 × 24 × 30)")["correct"],
    ) == ("units", "446400")
    assert first("Выручка 1,2 млн + 0,8 млн = 2,1 млн")["suggested"] == "2,0 млн"
    assert first("30 / 120 = 26 %")["suggested"] == "26 %".replace("26", "25")
    assert first("1 / 3 = 34 %")["suggested"] == "33 %"
    assert first("2 + 2 = 3 + 1")["reading"] == "equation"
    assert first("2 * 4 = 9", "en", corrections=True)["correction"] == "2 * 4 = 8, not 9."
    assert (
        first("620 × 24 × 30 = 44 640 т", "kk", corrections=True)["correction"]
        == "620 × 24 × 30 = 446 400, 44 640 емес."
    )
    assert first("430 мың (620 × 24 × 30)", "kk")["suggested"] == "446 мың"
    text = "😀😀 Итого 👍 620 × 24 × 30 = 44 640 т 🚀 и 2 + 2 = 5"
    doc, _ = run("check", text=text, locale="ru")
    assert [text[c["start"] : c["end"]] for c in doc["calculations"]] == [
        "620 × 24 × 30 = 44 640",
        "2 + 2 = 5",
    ]
    doc, _ = run("check", text="5 + 3 = 8 100 раз", locale="ru")
    assert "one number or two" in doc["unchecked"][0]["message"]
    doc, _ = run("check", text="1 / 0 = 5", locale="ru")
    assert doc["unchecked"][0]["message"] == "division by zero"
    doc, _ = run("check", text="2 ^ 100000 = 1", locale="ru")
    assert doc["unchecked"][0]["message"] == "exponent is too large"
    doc, _ = run("check", text="pages 10–15 + 5 × 2 = 25", locale="ru")
    assert doc["unchecked"][0]["message"] == "the start of the calculation cannot be read"
    doc, _ = run("check", text="1,5 + 2 = 3,5", locale="en")
    assert "locale ru" in doc["unchecked"][0]["hint"]


def test_review_regression_volume_and_surfaces(capsys: pytest.CaptureFixture[str]) -> None:
    import time

    started = time.perf_counter()
    doc, code = run("check", text="2 + 2 = 4\n" * 4999, locale="ru")
    assert code == 0 and doc["count"] == 4999 and time.perf_counter() - started < budget(2.0)
    assert fail("check", text="2 + 2 = 4\n" * 5001, locale="ru")["code"] == "limit_exceeded"
    error = fail("check", text="1" * 200_001, locale="ru")
    assert error["message"] == "the text is too long"
    for text in ["(" * 200_000, "= " * 100_000, "\n" * 100_000, "7" * 200_000]:
        started = time.perf_counter()
        doc, code = run("check", text=text, locale="ru")
        assert (code, doc["count"], doc["unchecked"]) == (0, 0, [])
        assert time.perf_counter() - started < budget(2.0)
    doc, code = run("verify", expression="620 × 24 × 30", claimed=44640, locale="ru")
    assert (code, doc["right"], doc["correct"]) == (10, False, "446400")
    doc, code = run(
        "verify", expression="a × b", claimed="12", vars={"a": 3, "b": "4"}, locale="ru"
    )
    assert (code, doc["right"]) == (0, True)
    with pytest.raises(SchemaError):
        execute("verify", {"expression": "1+1", "claimed": 1.5}, S)
    code, out = cli(capsys, "check", "--text", "2 + 2 = 5", "--json")
    assert code == 10 and json.loads(out)["ok"] is True
    code, out = cli(capsys, "check", "--text", "1 / 0 = 5", "--json")
    assert code == 0 and json.loads(out)["unchecked"]


def test_verify_accepts_what_check_accepts() -> None:
    doc, code = run("verify", expression="620 × 24 × 30", claimed="430 тыс.", locale="ru")
    assert (code, doc["right"], doc["suggested"]) == (10, False, "446 тыс.")
    doc, code = run("verify", expression="1 200 + 800", claimed="2 тысячи", locale="ru")
    assert (code, doc["right"], doc["reading"]) == (0, True, "units")
    doc, code = run("verify", expression="30 / 120", claimed="25 процентов", locale="ru")
    assert (code, doc["right"], doc["formatted"]) == (0, True, "25 процентов")
    error = fail("verify", expression="12 × 2", claimed="2 дюжины", locale="ru")
    assert error["code"] == "invalid_input"


def test_verify_percent_shows_the_percent_sign() -> None:
    doc, code = run("verify", expression="30 / 120", claimed="25 %", locale="ru")
    assert (code, doc["formatted"], doc["correct"]) == (0, "25 %", "25")
    doc, code = run("verify", expression="45 / 180", claimed="26%")
    assert (code, doc["formatted"], doc["suggested"]) == (10, "25%", "25%")
    error = fail("verify", expression="25 + 25", claimed="50 %", locale="ru")
    assert error["message"] == "cannot tell whether the operands are percentages"
    # changed by fix-2 rulings 3 and 10: as in `check`, the as-written reading fits alone
    error = fail("verify", expression="30 / 120", claimed="0,25 %", locale="ru")
    assert error["message"] == "cannot tell whether the operands are percentages"
    doc, code = run("verify", expression="(45 - 30) / 30 * 100", claimed="50 %", locale="ru")
    assert code == 0 and "assumed" not in doc


def test_check_reports_the_assumed_reading() -> None:
    doc, code = run("check", text="Цех 1 199,1 + Цех 2 203,3 = 402,4", locale="ru")
    assert code == 0
    assert doc["calculations"][0]["assumed"] == "the first digit group belongs to the name"
    assert "assumed" not in run("check", text="2 + 2 = 4")[0]["calculations"][0]


def test_kazakh_correction_keeps_comma_decimals_apart() -> None:
    doc, _ = run("check", text="2,5 × 4 = 11,0", locale="kk", corrections=True)
    assert doc["calculations"][0]["correction"] == "2,5 × 4 = 10; 11,0 емес; 10,0 деп жазыңыз."


def test_check_output_is_bounded() -> None:
    import dataclasses

    from behemath.kernel.limits import Limits

    small = dataclasses.replace(S, limits=Limits(max_output_chars=2_000))
    doc, code = execute("check", {"text": "2 + 2 = 5; " * 20, "locale": "ru"}, small)
    assert (code, doc["error"]["code"]) == (13, "limit_exceeded")
    doc, code = execute("check", {"text": "2 + 2 = 5", "locale": "ru"}, small)
    assert code == 10
    doc, code = run("check", text="620 × 24 × 30 = 44 640; " * 4999, locale="ru", corrections=True)
    assert code == 10 and doc["wrong"] == 4999


def test_correction_keeps_the_authors_notation() -> None:
    doc, _ = run("check", text="10 / 3 = 3.34", locale="ru", corrections=True)
    assert (
        doc["calculations"][0]["correction"] == "10 / 3 ≈ 3.333333, а не 3.34; следует писать 3.33."
    )
    doc, _ = run("check", text="620 × 24 × 30 = 446401", locale="ru", corrections=True)
    assert doc["calculations"][0]["correction"] == "620 × 24 × 30 = 446400, а не 446401."
