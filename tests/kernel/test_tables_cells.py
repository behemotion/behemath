from decimal import Decimal
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.tables.cells import (
    MISSING,
    SkipExample,
    SkipLog,
    check_cells,
    check_rows,
    clip,
    key_id,
    key_text,
    lookup,
    name_list,
    numeric_column,
    read_number,
    reject_repeats,
    require_field,
    require_numbers,
    trace_input,
)
from behemath.kernel.trace import Trace

L = Limits()


def test_lookup_plain_dotted_and_literal() -> None:
    row = {"sales": 5, "plant": {"title": "North", "id": 7}, "a.b": 1, "a": {"b": 2}}
    assert lookup(row, "sales") == 5
    assert lookup(row, "plant.title") == "North"
    assert lookup(row, "a.b") == 1  # a literal key wins over the dotted path
    assert lookup(row, "plant.name") is MISSING
    assert lookup(row, "sales.x") is MISSING
    assert lookup(row, "volume") is MISSING
    assert lookup({"v": None}, "v") is None


@pytest.mark.parametrize(
    ("raw", "locale", "expected"),
    [
        (5, "en", F(5)),
        (0.1, "en", F(1, 10)),
        (Decimal("12345678901234567890.123"), "en", F("12345678901234567890.123")),
        ("1,385.1", "en", F("1385.1")),
        ("1 385,1", "ru", F("1385.1")),
        ("1 385,1", "kk", F("1385.1")),
        ("2,5 тыс", "ru", F(2500)),
        ("2.5k", "en", F(2500)),
        ("12%", "en", F(12, 100)),
        ("-4", "en", F(-4)),
        (MISSING, "en", "missing"),
        (None, "en", "null"),
        ("  ", "en", "empty"),
        ("n/a", "en", "not a number"),
        ("1,5", "en", "ambiguous"),  # an ambiguous comma is never guessed
        (True, "en", "not a number"),
        ({"v": 1}, "en", "not a number"),
        ([1], "en", "not a number"),
        (float("nan"), "en", "not a number"),
        (Decimal("Infinity"), "en", "not a number"),
    ],
)
def test_read_number(raw: object, locale: str, expected: object) -> None:
    assert read_number(raw, locale, L) == expected  # type: ignore[arg-type]


def test_read_number_refuses_giant_cells() -> None:
    with pytest.raises(LimitExceeded):
        read_number(Decimal("1e200000"), "en", L)
    with pytest.raises(LimitExceeded):
        read_number(10**200_000, "en", L)


def test_key_text() -> None:
    assert key_text("North", "shop", 0) == "North"
    assert key_text(2024, "year", 0) == "2024"
    assert key_text(Decimal("2024.0"), "year", 0) == "2024"
    assert key_text(1.5, "size", 0) == "1.5"
    assert key_text(True, "open", 0) == "true"
    assert key_text({"id": 7, "name": "North"}, "plant", 0) == "North"
    assert key_text({"id": 7, "title": "N"}, "plant", 0) == "N"
    assert key_text({"id": 7}, "plant", 0) == "7"
    assert key_text({"name": None, "id": 7}, "plant", 0) == "7"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (None, "`rows[3]` has no value in `shop`"),
        (MISSING, "`rows[3]` has no value in `shop`"),
        ({"code": 1}, "`rows[3].shop` is an object without name, title or id"),
        ([1, 2], "`rows[3].shop` is not a key"),
        ({"name": {"x": 1}}, "`rows[3].shop` is not a key"),
        (float("inf"), "`rows[3].shop` is not a key"),
        (Decimal("1e5000"), "`rows[3].shop` is not a key"),
    ],
)
def test_key_text_refusals(raw: object, message: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        key_text(raw, "shop", 3)
    assert caught.value.message == message and caught.value.hint


def test_key_text_names_the_table() -> None:
    with pytest.raises(InvalidInput) as caught:
        key_text(None, "item", 0, name="rows_b")
    assert caught.value.message == "`rows_b[0]` has no value in `item`"


def test_require_field() -> None:
    rows = [{"shop": "N", "sales": 1}, {"shop": "S"}]
    require_field(rows, "sales")  # one row with the field is enough
    with pytest.raises(InvalidInput) as caught:
        require_field(rows, "volume")
    assert caught.value.message == "field `volume` is in no row of `rows`"
    assert caught.value.hint == "fields of the first row: shop, sales"
    with pytest.raises(InvalidInput) as caught:
        require_field([{"a": 1}], "b", name="rows_b")
    assert caught.value.message == "field `b` is in no row of `rows_b`"
    wide = {f"k{i}": i for i in range(25)}
    with pytest.raises(InvalidInput) as caught:
        require_field([wide], "b")
    assert (caught.value.hint or "").endswith("k9, … and 15 more")


def test_check_rows() -> None:
    with pytest.raises(InvalidInput) as caught:
        check_rows({"rows": []}, L)
    assert caught.value.message == "`rows` is empty"
    with pytest.raises(LimitExceeded) as caught:
        check_rows({"rows": [{}] * 4}, Limits(max_rows=3))
    assert caught.value.message == "too many rows"
    assert caught.value.hint == "4 rows given; the limit is 3"
    # the limit holds per table (final review minor 8)
    check_rows({"rows_a": [{}] * 3, "rows_b": [{}] * 3}, Limits(max_rows=3))
    with pytest.raises(LimitExceeded) as caught:
        check_rows({"rows_a": [{}] * 2, "rows_b": [{}] * 4}, Limits(max_rows=3))
    assert caught.value.hint == "4 rows given in `rows_b`; the limit is 3 per table"
    check_rows({"rows": [{}] * 3}, Limits(max_rows=3))


def test_check_cells() -> None:
    check_cells(12, Limits(max_rows=3))
    with pytest.raises(LimitExceeded) as caught:
        check_cells(13, Limits(max_rows=3))
    assert caught.value.hint == "13 cells to read; the limit is 12 (4 × max_rows)"


def test_numeric_column_logs_every_skip() -> None:
    rows = [{"v": 1}, {"v": None}, {}, {"v": "n/a"}, {"v": "2,5"}, {"v": None}]
    log = SkipLog()
    assert numeric_column(rows, "v", "ru", L, log) == [F(1), None, None, None, F(5, 2), None]
    skips = log.fields["v"]
    assert (skips.count, skips.reasons) == (4, {"null": 2, "missing": 1, "not a number": 1})
    assert skips.first == SkipExample(1, "null", None)
    assert log.note("v") == "4 rows skipped: `v` is null (2), missing (1), not a number (1)"
    other = SkipLog()
    numeric_column([{"v": "abc" * 20}], "v", "en", L, other, label="rows_b.v")
    assert other.fields["rows_b.v"].first == SkipExample(0, "not a number", "abc" * 13 + "…")
    assert other.note("rows_b.v") == "1 row skipped: `rows_b.v` is not a number (1)"
    assert other.count("rows_b.v") == 1 and other.count("v") == 0


def test_require_numbers() -> None:
    log = SkipLog()
    column = numeric_column([{"v": None}, {"v": "x"}], "v", "en", L, log)
    with pytest.raises(InvalidInput) as caught:
        require_numbers(column, "v", log)
    assert caught.value.message == "`v` has no number in any row"
    assert caught.value.hint == "2 rows skipped: `v` is null (1), not a number (1)"
    require_numbers([None, F(1)], "v", log)


def test_trace_input() -> None:
    log = SkipLog()
    numeric_column([{"v": None}, {"v": 2}], "v", "en", L, log)
    trace = Trace()
    trace_input(trace, {"rows": 2}, log)
    assert [(s.op, s.inputs, s.result, s.note) for s in trace.steps] == [
        ("read", ("rows",), Num(F(2)), "2 rows read from `rows`"),
        ("skip", ("v",), Num(F(1)), "1 row skipped: `v` is null (1)"),
    ]
    trace_input(None, {"rows": 2}, log)  # without a trace nothing is built


def test_key_id_tells_numbers_booleans_and_text_apart() -> None:
    assert key_id(1.5, "k", 0, "en") == (("s", "1.5"), "1.5")
    assert key_id("1.50", "k", 0, "en") == (("s", "1.5"), "1.50")  # shown as written
    assert key_id("1,5", "k", 0, "ru") == (("s", "1.5"), "1,5")
    assert key_id("1,5", "k", 0, "en") == (("s", "1,5"), "1,5")  # an ambiguous comma stays text
    assert key_id(2024, "k", 0, "en")[0] == key_id("2024", "k", 0, "en")[0]
    assert key_id("0.5", "k", 0, "en")[0] == key_id(0.5, "k", 0, "en")[0]
    assert key_id("0", "k", 0, "en")[0] == key_id(0, "k", 0, "en")[0]
    assert key_id("-4", "k", 0, "en")[0] == key_id(-4, "k", 0, "en")[0]
    assert key_id("1 385,5", "k", 0, "ru")[0] == key_id(1385.5, "k", 0, "ru")[0]
    assert key_id(True, "k", 0, "en")[0] == ("b", "true") != key_id("true", "k", 0, "en")[0]
    assert key_id({"id": "7.0"}, "k", 0, "en") == (("s", "7"), "7.0")


@pytest.mark.parametrize(
    "text", [" x", "007", "0123", "00", "+7", "1e3", "5k", "10%", " 12", "12 ", "0,5,", "1.5.2"]
)
def test_key_id_leaves_other_strings_as_text(text: str) -> None:
    assert key_id(text, "k", 0, "en") == (("s", text), text)
    assert key_id(text, "k", 0, "en")[0] != key_id(7, "k", 0, "en")[0]


def test_cells_are_bounded_to_1000_digits() -> None:
    assert read_number(10**999, "en", L) == F(10**999)
    for raw in (10**1000, Decimal("1e1000"), Decimal("1e-1001"), "9" * 1001, "1" * 100_001):
        with pytest.raises(LimitExceeded) as caught:
            read_number(raw, "en", L)
        assert caught.value.message == "a cell is too large for a table"
    assert read_number("x" * 100_001, "en", L) == "not a number"


def test_reject_repeats_and_clip() -> None:
    reject_repeats(["a", "b"])
    with pytest.raises(InvalidInput) as caught:
        reject_repeats(["a", "b" * 100, "b" * 100])
    assert caught.value.message == f"field `{'b' * 39}…` is listed twice"
    assert clip("x" * 40) == "x" * 40 and clip("x" * 41) == "x" * 39 + "…"
    assert name_list(["a", "b"]) == "a, b"


def test_a_numeric_cell_reads_e_notation() -> None:
    assert read_number("1e3", "en", L) == F(1000)
    assert read_number("2.5E-4", "en", L) == F(25, 100000)
    assert read_number("1e1001", "en", L) == "not a number"


# -- final review I2: an e-notation cell beyond what a cell holds is skipped, as in 0.1.3 --------


@pytest.mark.parametrize(
    "text",
    ["1e1000", "12e999", "-1e1000", "1e997 k", "1e998 млн", "1e01000", "1e-1001", "0.01e-999",
     "1e1001", "0e5000"],
)  # fmt: skip
def test_an_e_notation_cell_beyond_the_cell_range_is_not_a_number(text: str) -> None:
    assert read_number(text, "en", L) == "not a number"


def test_e_notation_cells_inside_the_range_are_numbers() -> None:
    assert read_number("1e999", "en", L) == F(10) ** 999
    assert read_number("9.99e999", "en", L) == F(999) * F(10) ** 997
    assert read_number("1e-1000", "en", L) == F(1, 10**1000)
    assert read_number("1e5", "en", L) == F(100_000)


def test_a_plain_digits_cell_that_is_too_large_still_refuses_the_table() -> None:
    for raw in ("1" + "0" * 1000, "9" * 1001, "0." + "0" * 1000 + "1"):
        with pytest.raises(LimitExceeded) as caught:
            read_number(raw, "en", L)
        assert caught.value.message == "a cell is too large for a table"
    assert read_number("1" + "0" * 999, "en", L) == F(10) ** 999
