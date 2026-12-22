"""«number word (calculation)»: a word `check` does not know between the two is reported as
unchecked, never dropped without a trace."""

from __future__ import annotations

import pytest

from tests.kernel.test_check_review2 import codes, run


@pytest.mark.parametrize(
    ("text", "locale"),
    [
        ("Revenue was 430 zillion (620 × 24 × 30).", "en"),
        ("Revenue was 430 grand USD (620 × 24 × 30).", "en"),
        ("Выручка 430 тыс. тенге (620 × 24 × 30).", "ru"),
        ("Выручка 446,4 тугриков в месяц (620 × 24 × 30).", "ru"),
        ("Түсім 430 белгісіз (620 × 24 × 30).", "kk"),
        ("Gəlir 430 naməlum AZN (620 × 24 × 30).", "az"),
        ("Gəlir −430 naməlum (620 × 24 × 30).", "az"),
        ("Income 430 min USD (620 × 24 × 30).", "en"),
        ("Revenue was 430 zillion(620 × 24 × 30).", "en"),
    ],
)
def test_an_unknown_word_before_the_bracket_is_unchecked(text: str, locale: str) -> None:
    doc, code = run("check", text=text, locale=locale)
    assert (doc["count"], code) == (0, 0)
    (item,) = doc["unchecked"]
    assert item["shape"] == "parenthesized"
    assert item["text"].endswith("(620 × 24 × 30)") and item["text"].lstrip("−")[0].isdigit()
    assert "between the number and the calculation" in item["message"] and item["hint"]


@pytest.mark.parametrize(
    "text",
    [
        "Revenue was 430 zillion (see the annex).",  # no calculation
        "Revenue was 430 zillion (in 2026).",
        "Revenue was 430, unlike before (620 × 24 × 30).",  # punctuation parts them
        "Revenue was 430.\nCosts (620 × 24 × 30).",
        "In 5 cases and (2 + 2) others",  # a new clause
    ],
)
def test_what_is_not_a_stated_result_stays_silent(text: str) -> None:
    assert codes(text, "en") == ""


def test_a_small_calculation_is_reported_too() -> None:
    assert codes("Revenue 43 grand (20 × 2)", "en") == "U"
    assert codes("Table 3 (1 + 1)", "en") == ""  # no word between: a label, as before


def test_known_words_are_judged_as_before() -> None:
    assert codes("Revenue was 446 400 kg (620 × 24 × 30).", "ru") == "R"
    assert codes("Revenue was 430 thousand (620 × 24 × 30).", "en") == "W"
    assert codes("10 + 5 boxes (2 + 3) = 15", "en") == codes("10 + 5 (2 + 3) = 15", "en")
