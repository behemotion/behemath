"""Owner decision B: a rounding counts as right only when it keeps enough of the value: with
`=` at least 2 significant digits survive in the written number, with an approximation mark
(`≈`, `~`, `около`, `примерно`, `шамамен`, `about`, `approximately`, ...) at least 1. Exact
equality is always right."""

from typing import Any

import pytest

from behemath.config import Settings
from behemath.run import execute

S = Settings()
R, W, U = "right", "wrong", "unchecked"
COARSE = "rounding too coarse"


def run(name: str, **args: Any) -> tuple[dict[str, Any], int]:
    return execute(name, args, S)


def verdicts(text: str, locale: str) -> list[str]:
    doc, code = run("check", text=text, locale=locale)
    assert doc["ok"] is True, doc
    items = [(c["start"], R if c["right"] else W) for c in doc["calculations"]]
    items += [(u["start"], U) for u in doc["unchecked"]]
    assert code == (10 if any(v == W for _, v in items) else 0)
    return [v for _, v in sorted(items)]


def first(text: str, locale: str = "ru", **extra: Any) -> dict[str, Any]:
    doc, _ = run("check", text=text, locale=locale, **extra)
    return doc["calculations"][0]  # type: ignore[no-any-return]


# --- the examples the owner pinned -------------------------------------------------------------

PINNED: list[tuple[str, str, str, str | None]] = [
    # text, locale, verdict, suggestion when wrong
    ("1/3 = 0", "ru", W, "0,33"),
    ("1/3 ≈ 0", "ru", W, None),
    ("1/3 = 0,3", "ru", W, "0,33"),
    ("1/3 ≈ 0,3", "ru", R, None),
    ("1/3 = 0,33", "ru", R, None),
    ("10/3 = 3", "ru", W, "3,3"),
    ("10/3 ≈ 3", "ru", R, None),
    ("100/3 = 33", "ru", R, None),
    ("1 000 000 / 3 = 333 333", "ru", R, None),
    ("7/2 = 4", "ru", W, "3,5"),
    ("2/3 = 0,7", "ru", W, "0,67"),
    ("2/3 ≈ 0,7", "ru", R, None),
    ("0,004 × 2 = 0,01", "ru", W, "0,008"),
    ("0,004 × 2 ≈ 0,01", "ru", R, None),
    ("199,6 + 0,3 = 200", "ru", R, None),
    ("6/2 = 3", "ru", R, None),
    ("1/4 = 0,25", "ru", R, None),
    ("1/3 = 33 %", "ru", R, None),
    ("1/3 = 30 %", "ru", W, "33 %"),
    ("1 234 567 × 2 = 2,5 млн", "ru", R, None),
    ("1 234 567 × 2 = 2 млн", "ru", W, "2,5 млн"),
    ("1 234 567 × 2 ≈ 2 млн", "ru", R, None),
    ("0,3 + 0,4 = 1", "ru", W, "0,7"),
]


@pytest.mark.parametrize(("text", "locale", "verdict", "suggested"), PINNED)
def test_pinned_examples(text: str, locale: str, verdict: str, suggested: str | None) -> None:
    item = first(text, locale)
    assert (R if item["right"] else W) == verdict, item
    if suggested is not None:
        assert item["suggested"] == suggested


@pytest.mark.parametrize(
    ("text", "reason"),
    [("1/3 = 0", COARSE), ("1/3 = 0,3", COARSE), ("10/3 = 3", COARSE), ("1/3 = 0,34", None)],
)
def test_reason_says_why(text: str, reason: str | None) -> None:
    item = first(text)
    assert item.get("reason") == reason
    assert item["right"] is False


def test_right_results_carry_no_reason() -> None:
    assert "reason" not in first("1/3 ≈ 0,3")


@pytest.mark.parametrize(
    ("text", "locale", "sentence"),
    [
        ("1/3 = 0.3", "en", "1 / 3 ≈ 0.333333; 0.3 is rounded too coarsely; write 0.33."),
        ("10/3 = 3", "ru", "10 / 3 ≈ 3,333333; 3 — слишком грубое округление; следует писать 3,3."),
        ("10/3 = 3", "kk", "10 / 3 ≈ 3,333333; 3 — тым өрескел дөңгелектеу; 3,3 деп жазыңыз."),
    ],
)
def test_correction_says_the_rounding_is_too_coarse(text: str, locale: str, sentence: str) -> None:
    assert first(text, locale, corrections=True)["correction"] == sentence


def test_verify_follows_the_same_rule() -> None:
    doc, code = run("verify", expression="1/3", claimed="0,3", locale="ru")
    assert (code, doc["right"], doc["reason"], doc["suggested"]) == (10, False, COARSE, "0,33")
    for claimed in ("≈ 0,3", "~0,3", "около 0,3", "примерно 0,3"):
        doc, code = run("verify", expression="1/3", claimed=claimed, locale="ru")
        assert (code, doc["right"]) == (0, True), (claimed, doc)
    doc, code = run("verify", expression="x / 3", claimed="≈ 0,3", vars={"x": 1}, locale="ru")
    assert (code, doc["right"]) == (0, True), doc
    doc, code = run("verify", expression="x / 3", claimed="0,3", vars={"x": 1}, locale="ru")
    assert (code, doc["right"], doc["reason"]) == (10, False, COARSE)
    doc, code = run("verify", expression="1/3", claimed="about 0.3", locale="en")
    assert (code, doc["right"]) == (0, True), doc
    doc, code = run("verify", expression="6/2", claimed="3", locale="en")
    assert (code, doc["right"]) == (0, True)


# --- sixty lines written for this rule; verdicts decided before the first run -------------------

LINES: list[tuple[str, str, list[str]]] = [
    # ru (30)
    ("Доля: 1 / 3 = 0,3", "ru", [W]),
    ("Доля составила примерно 0,3 (1 / 3)", "ru", [R]),
    ("Средний чек 1 000 / 7 = 142,86 тенге", "ru", [R]),
    ("Выработка 250 / 3 = 83 т", "ru", [R]),
    ("Выработка 25 / 3 = 8 т", "ru", [W]),
    ("Выработка 25 / 3 ≈ 8 т", "ru", [R]),
    ("Рост 5 / 6 = 83 %", "ru", [R]),
    ("Рост 5 / 6 = 80 %", "ru", [W]),
    ("Рост 1 / 30 = 3 %", "ru", [W]),
    ("Рост 1 / 30 ≈ 3 %", "ru", [R]),
    ("Итого 1 234 567 + 1 000 000 = 2,2 млн", "ru", [R]),
    ("Итого 1 234 567 + 1 000 000 = 2 млн", "ru", [W]),
    ("Итого 1 234 567 + 1 000 000 ≈ 2 млн", "ru", [R]),
    ("Сумма 0,15 + 0,15 = 0,3", "ru", [R]),
    ("Доля 1 / 3 = примерно 0,3", "ru", [R]),
    ("Цена 7 / 8 = 0,9", "ru", [W]),
    ("Цена 7 / 8 ≈ 0,9", "ru", [R]),
    ("Цена 7 / 8 = 0,88", "ru", [R]),
    ("Объём 2 / 7 = 0,29", "ru", [R]),
    ("Объём 2 / 7 = 0,28", "ru", [W]),
    ("Объём 2 / 7 ≈ 0,28", "ru", [W]),
    ("Пробег 999 + 0,6 = 1000", "ru", [R]),
    ("Пробег 99 + 0,6 = 100", "ru", [R]),
    ("Пробег 9 + 0,6 = 10", "ru", [R]),
    ("Остаток 5 - 4,6 = 0", "ru", [W]),
    ("Остаток 5 - 4,6 ≈ 0", "ru", [W]),
    ("Остаток 5 - 5 = 0", "ru", [R]),
    ("Доля 1 / 6 = 0,17", "ru", [R]),
    ("Скорость 100 / 7 = 14", "ru", [R]),
    ("Скорость 10 / 7 = 1", "ru", [W]),
    # kk (10)
    ("Үлес 1 / 3 = 0,3", "kk", [W]),
    ("Үлес 1 / 3 ≈ 0,3", "kk", [R]),
    ("Үлес 1 / 3 = 0,33", "kk", [R]),
    ("Өсім 2 / 3 = 67 %", "kk", [R]),
    ("Өсім 2 / 3 = 70 %", "kk", [W]),
    ("Барлығы 10 / 3 = 3", "kk", [W]),
    ("Барлығы 10 / 3 = шамамен 3", "kk", [R]),
    ("Табыс 4 / 2 = 2", "kk", [R]),
    ("Табыс 1 234 567 × 2 = 2,5 млн", "kk", [R]),
    ("Табыс 1 234 567 × 2 = 2 млн", "kk", [W]),
    # en (20)
    ("Share: 1 / 3 = 0.3", "en", [W]),
    ("Share: 1 / 3 ≈ 0.3", "en", [R]),
    ("Share: 1 / 3 ~ 0.3", "en", [R]),
    ("Share: 1 / 3 = about 0.3", "en", [R]),
    ("Share: 1 / 3 = approximately 0.33", "en", [R]),
    ("Share: 1 / 3 = 0.33", "en", [R]),
    ("Growth 1 / 3 = 33%", "en", [R]),
    ("Growth 1 / 3 = 30%", "en", [W]),
    ("Total 7 / 2 = 4", "en", [W]),
    ("Total 7 / 2 = 3.5", "en", [R]),
    ("Total 22 / 7 = 3.14", "en", [R]),
    ("Total 22 / 7 = 3.1", "en", [R]),
    ("Total 22 / 7 = 3", "en", [W]),
    ("Total 22 / 7 ≈ 3", "en", [R]),
    ("Cost 0.004 × 2 = 0.01", "en", [W]),
    ("Cost 0.004 × 2 ≈ 0.01", "en", [R]),
    ("Cost 0.004 × 2 = 0.008", "en", [R]),
    ("Revenue 1,234,567 × 2 = 2.5 million", "en", [R]),
    ("Revenue 1,234,567 × 2 = 2 million", "en", [W]),
    ("Revenue 1,234,567 × 2 ≈ 2 million", "en", [R]),
]


def test_sixty_lines() -> None:
    assert len(LINES) == 60
    assert [loc for _, loc, _ in LINES].count("ru") == 30
    assert [loc for _, loc, _ in LINES].count("kk") == 10


@pytest.mark.parametrize(("text", "locale", "expected"), LINES)
def test_rounding_rule_lines(text: str, locale: str, expected: list[str]) -> None:
    assert verdicts(text, locale) == expected
