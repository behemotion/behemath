"""Inbound request from kmg-agents-core (2026-12-17): tonnes written «тн»/«тонн», and operand
names inside the parenthesized shape («R (name A + name B)»)."""

from typing import Any

import pytest

from behemath.config import Settings
from behemath.run import execute

S = Settings()


def check(text: str) -> dict[str, Any]:
    doc, _ = execute("check", {"text": text, "locale": "ru", "corrections": True}, S)
    assert doc["ok"] is True, doc
    return doc


TONNES = ["тыс.т", "тыс. т", "т", "мың т", "тыс.тн", "тыс.тонн", "тыс. тн", "тыс. тонн", "тн",
          "млн тн", "млн.тн", "мың тн", "тонны", "тыс. тонна"]  # fmt: skip


@pytest.mark.parametrize("unit", TONNES)
def test_tonnes_in_every_spelling(unit: str) -> None:
    doc = check(f"составляет 540 {unit} (750 × 24 × 31).")
    assert (doc["count"], doc["unchecked"]) == (1, []), unit
    item = doc["calculations"][0]
    assert item["right"] is False, unit


@pytest.mark.parametrize(("unit", "written"), [("тыс.тн", "540 тыс.тн"), ("тыс.т", "540 тыс.т")])
def test_glued_tonnes_keep_the_scale_word(unit: str, written: str) -> None:
    item = check(f"составляет 540 {unit} (750 × 24 × 31).")["calculations"][0]
    assert item["written"] == written
    assert item["correct"] == "558000"
    assert item["suggested"] == "558 тыс."


@pytest.mark.parametrize(
    "text",
    [
        "всего 606,8 тыс. т (АНПЗ 199,1 + ПКОП 203,3 + ПНХЗ 214,4)",
        "всего 606,8 тыс. т (Атырауский НПЗ 199,1 + ПКОП 203,3 + ПНХЗ 214,4)",
    ],
)
def test_named_operands_with_the_result_first(text: str) -> None:
    doc = check(text)
    assert (doc["count"], doc["unchecked"]) == (1, []), doc
    item = doc["calculations"][0]
    assert item["right"] is False
    assert item["expression"] == "199,1 + 203,3 + 214,4"
    assert item["suggested"] == "616,8 тыс."


@pytest.mark.parametrize(
    "text",
    [
        "спасает от дефицита в октябре–ноябре (415,2 / 393,9)",
        "### Изменение (09.12 − 08.12, т)",
        "Бензины +212 т, дизель +184 т, ТС-1 +81 т.",
        "доля, а не процент (0,432 = 43,2%)",
        "выпуск 86 (ТС-1 40 + АИ-92 40)",  # a name with digits is not a name
        "итого 9 (в 4 + 4)",  # one letter is not a name
    ],
)
def test_these_stay_silent(text: str) -> None:
    assert check(text)["count"] == 0
