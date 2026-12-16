import json
import time
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from fractions import Fraction
from typing import Any

import pytest

from behemath.config import Settings
from behemath.kernel.limits import Limits
from behemath.run import SchemaError, execute
from tests.timing import budget

S = Settings()
ROOMY = Settings(limits=Limits(max_output_chars=50_000_000))  # timing tests measure the work


def ok(name: str, settings: Settings = S, **args: object) -> dict[str, Any]:
    doc, code = execute(name, args, settings)
    assert code == 0, doc
    return doc


def fail(name: str, settings: Settings = S, **args: object) -> tuple[str, dict[str, Any]]:
    doc, code = execute(name, args, settings)
    assert code != 0 and doc["ok"] is False
    return doc["error"]["code"], doc["error"]


def timed(name: str, settings: Settings = ROOMY, **args: object) -> tuple[dict[str, Any], float]:
    started = time.monotonic()
    doc, code = execute(name, args, settings)
    elapsed = time.monotonic() - started
    assert code == 0, doc["error"] if not doc["ok"] else ""
    print(f"{name} over the row limit took {elapsed:.2f}s")
    return doc, elapsed


BAKERY = [
    {"shop": "North", "item": "bread", "sales": 120, "units": 40},
    {"shop": "South", "item": "bread", "sales": "95.5", "units": 30},
    {"shop": "North", "item": "cake", "sales": 80.25, "units": 10},
    {"shop": "East", "item": "bread", "sales": None, "units": 25},
    {"shop": "South", "item": "cake", "sales": 64.5, "units": "n/a"},
    {"shop": "East", "item": "cake", "sales": 40, "units": 8},
]
SALES_NULL = {
    "count": 1,
    "reasons": {"null": 1},
    "first": {"row": 3, "reason": "null", "value": None},
}
UNITS_NAN = {
    "count": 1,
    "reasons": {"not a number": 1},
    "first": {"row": 4, "reason": "not a number", "value": "n/a"},
}


def big_bakery(n: int = 50_000) -> list[dict[str, object]]:
    return [
        {
            "shop": f"shop{i % 40}",
            "day": f"2026-{1 + i % 12:02d}-{1 + i % 28:02d}",
            "sales": f"{(i * 7919) % 10007}.{i % 100:02d}",
            "units": (i * 31) % 97,
            "price": ((i * 13) % 500) / 4,
        }
        for i in range(n)
    ]


# --- aggregate -------------------------------------------------------------------------------


def test_aggregate_groups_shares_and_skips() -> None:
    doc = ok(
        "aggregate", rows=BAKERY, agg_fields={"sales": "sum", "units": "mean"}, group_field="shop"
    )
    assert doc["rows"] == [
        {
            "group": "North",
            "values": {"sales": "200.25", "units": "25", "sales_share_pct": "50.0312"},
            "exact": False,
        },
        {
            "group": "South",
            "values": {"sales": "160", "units": "30", "sales_share_pct": "39.975"},
            "exact": False,
        },
        {
            "group": "East",
            "values": {"sales": "40", "units": "16.5", "sales_share_pct": "9.9938"},
            "exact": False,
        },
    ]
    assert doc["total"] == {
        "values": {"sales": "400.25", "units": "22.6", "sales_share_pct": "100"},
        "exact": True,
    }
    assert doc["skipped"] == {"sales": SALES_NULL, "units": UNITS_NAN}
    assert "notes" not in doc


def test_aggregate_without_a_group() -> None:
    doc = ok(
        "aggregate", rows=BAKERY, agg_fields={"sales": "median", "item": "count", "units": "max"}
    )
    assert doc["rows"] == [
        {"values": {"sales": "80.25", "item": "6", "units": "40"}, "exact": True}
    ]
    assert "total" not in doc
    doc = ok("aggregate", rows=BAKERY, agg_fields={"sales": "sum", "units": "min"})
    assert doc["rows"] == [
        {"values": {"sales": "400.25", "units": "8", "sales_share_pct": "100"}, "exact": True}
    ]


def test_aggregate_count_counts_present_cells() -> None:
    rows = [{"v": "n/a"}, {"v": None}, {}, {"v": 0}]
    doc = ok("aggregate", rows=rows, agg_fields={"v": "count"})
    assert doc["rows"][0]["values"] == {"v": "2"}
    assert doc["skipped"]["v"]["reasons"] == {"null": 1, "missing": 1}


def test_aggregate_shares_need_a_positive_total_and_no_negative_group() -> None:
    doc = ok(
        "aggregate",
        rows=[{"g": "a", "v": 5}, {"g": "b", "v": -2}],
        agg_fields={"v": "sum"},
        group_field="g",
    )
    assert doc["rows"][0]["values"] == {"v": "5"}
    assert doc["notes"] == ["`v` has no shares: a group's sum is negative"]
    doc = ok("aggregate", rows=[{"g": "a", "v": 0}], agg_fields={"v": "sum"}, group_field="g")
    assert doc["notes"] == ["`v` has no shares: the total is 0"]


def test_aggregate_group_by_object_and_dotted_path() -> None:
    rows = [
        {"plant": {"id": 1, "title": "Mill"}, "t": 2},
        {"plant": {"id": 2, "name": "Dam"}, "t": 3},
        {"plant": {"id": 1, "title": "Mill"}, "t": 4},
    ]
    doc = ok("aggregate", rows=rows, agg_fields={"t": "sum"}, group_field="plant")
    assert [(r["group"], r["values"]["t"]) for r in doc["rows"]] == [("Mill", "6"), ("Dam", "3")]
    doc = ok("aggregate", rows=rows, agg_fields={"t": "sum"}, group_field="plant.id")
    assert [(r["group"], r["values"]["t"]) for r in doc["rows"]] == [("1", "6"), ("2", "3")]


def test_aggregate_floats_stay_exact() -> None:
    doc = ok("aggregate", rows=[{"v": 0.1}, {"v": 0.2}], agg_fields={"v": "sum"})
    assert doc["rows"][0] == {"values": {"v": "0.3", "v_share_pct": "100"}, "exact": True}


def test_aggregate_number_forms() -> None:
    ru = [{"v": "1 385,1"}, {"v": "2,5 тыс"}]
    assert (
        ok("aggregate", rows=ru, agg_fields={"v": "sum"}, locale="ru")["rows"][0]["values"]["v"]
        == "3885.1"
    )
    en = [{"v": "1,385.1"}, {"v": "2.5k"}, {"v": "1,5"}]
    doc = ok("aggregate", rows=en, agg_fields={"v": "sum"}, locale="en")
    assert doc["rows"][0]["values"]["v"] == "3885.1"
    assert doc["skipped"]["v"]["first"] == {"row": 2, "reason": "ambiguous", "value": "1,5"}


def test_aggregate_numbers_json() -> None:
    doc = ok(
        "aggregate", rows=BAKERY, agg_fields={"sales": "sum"}, group_field="shop", numbers="json"
    )
    assert doc["rows"][0]["values"] == {"sales": 200.25, "sales_share_pct": 50.0312}


def test_aggregate_steps() -> None:
    rows = [
        {"shop": "North", "sales": 2},
        {"shop": "South", "sales": "1.5"},
        {"shop": "North", "sales": None},
    ]
    doc = ok("aggregate", rows=rows, agg_fields={"sales": "sum"}, group_field="shop", steps=True)
    assert doc["steps"] == [
        {
            "n": 1,
            "op": "read",
            "inputs": ["rows"],
            "result": "3",
            "note": "3 rows read from `rows`",
        },
        {
            "n": 2,
            "op": "skip",
            "inputs": ["sales"],
            "result": "1",
            "note": "1 row skipped: `sales` is null (1)",
        },
        {"n": 3, "op": "sum", "inputs": ["`sales` in North"], "result": "2", "note": "1 value"},
        {"n": 4, "op": "sum", "inputs": ["`sales` in South"], "result": "1.5", "note": "1 value"},
        {"n": 5, "op": "total", "inputs": ["`sales`"], "result": "3.5", "note": "2 values"},
        {"n": 6, "op": "share", "inputs": ["2", "3.5"], "result": "57.142857"},
        {"n": 7, "op": "share", "inputs": ["1.5", "3.5"], "result": "42.857143"},
    ]
    assert [r["values"]["sales_share_pct"] for r in doc["rows"]] == ["57.1429", "42.8571"]


@pytest.mark.parametrize(
    ("args", "code", "message"),
    [
        ({"rows": [], "agg_fields": {"v": "sum"}}, "invalid_input", "`rows` is empty"),
        (
            {"rows": [{"v": 1}], "agg_fields": {"w": "sum"}},
            "invalid_input",
            "field `w` is in no row of `rows`",
        ),
        (
            {
                "rows": [{"v": 1, "g": "a"}, {"v": 2}],
                "agg_fields": {"v": "sum"},
                "group_field": "g",
            },
            "invalid_input",
            "`rows[1]` has no value in `g`",
        ),
        (
            {"rows": [{"v": None}, {"v": "x"}], "agg_fields": {"v": "mean"}},
            "invalid_input",
            "`v` has no number in any row",
        ),
        (
            {
                "rows": [{"v": 1, "v_share_pct": 2}],
                "agg_fields": {"v": "sum", "v_share_pct": "sum"},
            },
            "invalid_input",
            "`v_share_pct` is both a field and the share of `v`",
        ),
    ],
)
def test_aggregate_failures(args: dict[str, object], code: str, message: str) -> None:
    got, error = fail("aggregate", **args)
    assert (got, error["message"]) == (code, message) and error["hint"]


def test_aggregate_schema_problems() -> None:
    for args in (
        {"rows": [{"v": 1}], "agg_fields": {"v": "total"}},
        {"rows": [{"v": 1}], "agg_fields": {}},
        {"rows": [1, 2], "agg_fields": {"v": "sum"}},
        {"rows": "v\n1", "agg_fields": {"v": "sum"}},
        {"agg_fields": {"v": "sum"}},
    ):
        with pytest.raises(SchemaError):
            execute("aggregate", args, S)


def test_aggregate_limits() -> None:
    tight = Settings(limits=Limits(max_rows=3))
    code, error = fail("aggregate", tight, rows=[{"v": 1}] * 4, agg_fields={"v": "sum"})
    assert (code, error["message"], error["hint"]) == (
        "limit_exceeded",
        "too many rows",
        "4 rows given; the limit is 3",
    )
    code, error = fail(
        "aggregate",
        tight,
        rows=[{"a": 1, "b": 1, "c": 1, "d": 1, "e": 1}] * 3,
        agg_fields={k: "sum" for k in "abcde"},
    )
    assert (code, error["message"]) == ("limit_exceeded", "too many cells")
    small = Settings(limits=Limits(max_output_chars=200))
    rows = [{"g": f"group{i}", "v": i} for i in range(20)]
    code, error = fail("aggregate", small, rows=rows, agg_fields={"v": "sum"}, group_field="g")
    assert (code, error["message"]) == ("limit_exceeded", "the result is too large")


def test_aggregate_at_the_row_limit() -> None:
    rows = big_bakery()
    doc, elapsed = timed(
        "aggregate",
        S,
        rows=rows,
        agg_fields={"sales": "sum", "units": "mean", "price": "median"},
        group_field="shop",
    )
    assert len(doc["rows"]) == 40 and elapsed < budget(3.0)


# --- stats -----------------------------------------------------------------------------------


def test_stats_population_by_default() -> None:
    doc = ok("stats", rows=BAKERY, metric_field="sales")
    assert doc["rows"] == [
        {
            "count": 5,
            "sum": "400.25",
            "mean": "80.05",
            "median": "80.25",
            "std": "27.1313",
            "min": "40",
            "max": "120",
            "q1": "64.5",
            "q3": "95.5",
            "exact": False,
        }
    ]
    assert doc["skipped"] == {"sales": SALES_NULL}
    assert ok("stats", rows=BAKERY, metric_field="sales", ddof=1)["rows"][0]["std"] == "30.3338"


def test_stats_by_group() -> None:
    doc = ok("stats", rows=BAKERY, metric_field="sales", group_field="shop")
    assert doc["rows"] == [
        {
            "group": "North",
            "count": 2,
            "sum": "200.25",
            "mean": "100.125",
            "median": "100.125",
            "std": "19.875",
            "min": "80.25",
            "max": "120",
            "q1": "90.1875",
            "q3": "110.0625",
            "exact": True,
        },
        {
            "group": "South",
            "count": 2,
            "sum": "160",
            "mean": "80",
            "median": "80",
            "std": "15.5",
            "min": "64.5",
            "max": "95.5",
            "q1": "72.25",
            "q3": "87.75",
            "exact": True,
        },
        {
            "group": "East",
            "count": 1,
            "sum": "40",
            "mean": "40",
            "median": "40",
            "std": "0",
            "min": "40",
            "max": "40",
            "q1": "40",
            "q3": "40",
            "exact": True,
        },
    ]
    sample = ok("stats", rows=BAKERY, metric_field="sales", group_field="shop", ddof=1)["rows"]
    assert [(r["std"], r["exact"]) for r in sample] == [
        ("28.1075", False),
        ("21.9203", False),
        (None, True),
    ]


def test_stats_group_without_numbers() -> None:
    doc = ok(
        "stats", rows=[{"g": "a", "v": 1}, {"g": "b", "v": None}], metric_field="v", group_field="g"
    )
    assert doc["rows"][1] == {
        "group": "b",
        "count": 0,
        "sum": None,
        "mean": None,
        "median": None,
        "std": None,
        "min": None,
        "max": None,
        "q1": None,
        "q3": None,
        "exact": True,
    }


def test_stats_number_forms_and_places() -> None:
    doc = ok("stats", rows=[{"v": "1 385,1"}, {"v": "2 614,9"}], metric_field="v", locale="ru")
    assert (doc["rows"][0]["sum"], doc["rows"][0]["mean"], doc["rows"][0]["std"]) == (
        "4000",
        "2000",
        "614.9",
    )
    doc = ok("stats", rows=[{"v": "1,385.1"}, {"v": "2,614.9"}], metric_field="v", places=0)
    assert (doc["rows"][0]["std"], doc["rows"][0]["exact"]) == ("615", False)


def test_stats_steps() -> None:
    doc = ok("stats", rows=BAKERY, metric_field="sales", steps=True)
    assert [s["op"] for s in doc["steps"]] == [
        "read",
        "skip",
        "sum",
        "mean",
        "variance",
        "sqrt",
        "median",
        "quantile",
        "quantile",
    ]
    assert doc["steps"][4] == {
        "n": 5,
        "op": "variance",
        "inputs": ["`sales`"],
        "result": "736.11",
        "note": "population",
    }
    assert doc["steps"][5]["result"] == "27.131347"


def test_stats_failures() -> None:
    assert (
        fail("stats", Settings(limits=Limits(max_rows=5)), rows=BAKERY, metric_field="sales")[0]
        == "limit_exceeded"
    )
    assert fail("stats", rows=BAKERY, metric_field="volume")[0] == "invalid_input"
    assert fail("stats", rows=[], metric_field="v")[0] == "invalid_input"
    with pytest.raises(SchemaError):
        execute("stats", {"rows": BAKERY, "metric_field": "sales", "ddof": 2}, S)
    with pytest.raises(SchemaError):
        execute("stats", {"rows": BAKERY, "metric_field": "sales", "ddof": True}, S)


def test_stats_at_the_row_limit() -> None:
    doc, elapsed = timed("stats", S, rows=big_bakery(), metric_field="sales", group_field="shop")
    assert len(doc["rows"]) == 40 and elapsed < budget(3.0)


# --- diff ------------------------------------------------------------------------------------

MONTH_A = [
    {"item": "bread", "sales": 120, "units": 40},
    {"item": "cake", "sales": 80, "units": 10},
    {"item": "pie", "sales": 30, "units": 5},
    {"item": "bun", "sales": 0, "units": 12},
]
MONTH_B = [
    {"item": "bread", "sales": 150, "units": 44},
    {"item": "cake", "sales": 72, "units": None},
    {"item": "bun", "sales": 6, "units": 12},
    {"item": "tart", "sales": 25, "units": 5},
]


def test_diff_matches_keys_and_lists_one_sided_ones() -> None:
    doc = ok(
        "diff", rows_a=MONTH_A, rows_b=MONTH_B, key_field="item", value_fields=["sales", "units"]
    )
    assert doc["rows"] == [
        {
            "key": "bread",
            "values": {
                "sales": {"a": "120", "b": "150", "diff": "30", "diff_pct": "25"},
                "units": {"a": "40", "b": "44", "diff": "4", "diff_pct": "10"},
            },
            "exact": True,
        },
        {
            "key": "cake",
            "values": {
                "sales": {"a": "80", "b": "72", "diff": "-8", "diff_pct": "-10"},
                "units": {"a": "10", "b": None, "diff": None, "diff_pct": None},
            },
            "exact": True,
        },
        {
            "key": "bun",
            "values": {
                "sales": {"a": "0", "b": "6", "diff": "6", "diff_pct": None},
                "units": {"a": "12", "b": "12", "diff": "0", "diff_pct": "0"},
            },
            "exact": True,
        },
    ]
    assert (doc["only_a"], doc["only_b"]) == (["pie"], ["tart"])
    assert doc["skipped"] == {
        "rows_b.units": {
            "count": 1,
            "reasons": {"null": 1},
            "first": {"row": 1, "reason": "null", "value": None},
        }
    }


def test_diff_pct_is_relative_to_the_size_of_a() -> None:
    doc = ok(
        "diff",
        rows_a=[{"k": "x", "v": 3}, {"k": "y", "v": -200}],
        rows_b=[{"k": "x", "v": 4}, {"k": "y", "v": -100}],
        key_field="k",
        value_fields=["v"],
    )
    assert doc["rows"][0]["values"]["v"] == {"a": "3", "b": "4", "diff": "1", "diff_pct": "33.3333"}
    assert doc["rows"][0]["exact"] is False
    assert doc["rows"][1]["values"]["v"]["diff_pct"] == "50"  # a rise from a negative a


def test_diff_labels_and_keys() -> None:
    rows_a = [{"id": 2024, "name": "this year", "v": 1}, {"id": 2023, "name": None, "v": 1}]
    rows_b = [{"id": "2024", "v": 2}, {"id": "2023", "name": "last year", "v": 3}]
    doc = ok(
        "diff", rows_a=rows_a, rows_b=rows_b, key_field="id", value_fields=["v"], label_field="name"
    )
    assert [(r["key"], r["label"]) for r in doc["rows"]] == [
        ("2024", "this year"),
        ("2023", "last year"),
    ]
    assert doc["only_a"] == [] and doc["only_b"] == []


def test_diff_number_forms() -> None:
    doc = ok(
        "diff",
        rows_a=[{"k": "x", "v": "1 000,5"}],
        rows_b=[{"k": "x", "v": "1 100,5"}],
        key_field="k",
        value_fields=["v"],
        locale="ru",
    )
    assert doc["rows"][0]["values"]["v"] == {
        "a": "1000.5",
        "b": "1100.5",
        "diff": "100",
        "diff_pct": "9.995",
    }
    doc = ok(
        "diff",
        rows_a=[{"k": "x", "v": "1,000.5"}],
        rows_b=[{"k": "x", "v": "1,100.5"}],
        key_field="k",
        value_fields=["v"],
        locale="en",
    )
    assert doc["rows"][0]["values"]["v"]["diff"] == "100"


def test_diff_steps() -> None:
    doc = ok(
        "diff",
        rows_a=MONTH_A,
        rows_b=MONTH_B,
        key_field="item",
        value_fields=["sales", "units"],
        steps=True,
    )
    assert [s["op"] for s in doc["steps"]] == [
        "read",
        "read",
        "skip",
        "match",
        "sum",
        "sum",
        "subtract",
        "sum",
        "sum",
        "subtract",
    ]
    assert doc["steps"][3] == {
        "n": 4,
        "op": "match",
        "inputs": ["4", "4"],
        "result": "3",
        "note": "3 keys on both sides, 1 only in rows_a, 1 only in rows_b",
    }
    assert [s["result"] for s in doc["steps"][4:]] == ["200", "228", "28", "52", "56", "4"]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            {"rows_a": [{"k": "x", "v": 1}, {"k": "x", "v": 2}], "rows_b": [{"k": "x", "v": 1}]},
            "key `x` repeats in `rows_a` (rows 0 and 1)",
        ),
        ({"rows_a": [{"k": "x", "v": 1}], "rows_b": []}, "`rows_b` is empty"),
        (
            {"rows_a": [{"k": "x", "v": 1}], "rows_b": [{"key": "x", "v": 1}]},
            "field `k` is in no row of `rows_b`",
        ),
        (
            {"rows_a": [{"k": "x", "v": 1}], "rows_b": [{"k": None, "v": 1}, {"k": "y", "v": 1}]},
            "`rows_b[0]` has no value in `k`",
        ),
        (
            {"rows_a": [{"k": "x", "v": 1}], "rows_b": [{"k": "x", "v": 1}], "label_field": "name"},
            "field `name` is in no row of `rows_a` or `rows_b`",
        ),
    ],
)
def test_diff_failures(args: dict[str, object], message: str) -> None:
    code, error = fail("diff", **{"key_field": "k", "value_fields": ["v"], **args})
    assert (code, error["message"]) == ("invalid_input", message) and error["hint"]


def test_diff_limits_and_schema() -> None:
    tight = Settings(limits=Limits(max_rows=3))
    code, error = fail(
        "diff",
        tight,
        rows_a=[{"k": str(i), "v": 1} for i in range(4)],
        rows_b=[{"k": "x", "v": 1}] * 2,
        key_field="k",
        value_fields=["v"],
    )
    assert (code, error["hint"]) == (
        "limit_exceeded",
        "4 rows given in `rows_a`; the limit is 3 per table",
    )
    # the limit holds per side: two full tables are compared (final review minor 8)
    doc, code_ok = execute(
        "diff",
        {
            "rows_a": [{"k": str(i), "v": i} for i in range(3)],
            "rows_b": [{"k": str(i), "v": i + 1} for i in range(3)],
            "key_field": "k",
            "value_fields": ["v"],
            "label_field": "k",
        },
        tight,
    )
    assert code_ok == 0 and doc["ok"] is True and len(doc["rows"]) == 3
    with pytest.raises(SchemaError):
        execute(
            "diff",
            {"rows_a": [{"k": 1}], "rows_b": [{"k": 1}], "key_field": "k", "value_fields": []},
            S,
        )


def test_diff_at_the_row_limit() -> None:
    rows_a = [{"k": f"item{i}", "sales": i, "units": f"{i}.5"} for i in range(25_000)]
    rows_b = [{"k": f"item{i}", "sales": i + 1, "units": f"{i}.25"} for i in range(1, 25_001)]
    doc, elapsed = timed(
        "diff", rows_a=rows_a, rows_b=rows_b, key_field="k", value_fields=["sales", "units"]
    )
    assert (
        len(doc["rows"]) == 24_999 and doc["only_a"] == ["item0"] and doc["only_b"] == ["item25000"]
    )
    assert elapsed < budget(3.0)


# --- reconcile -------------------------------------------------------------------------------

TILL = [
    {"day": "mon", "cash_a": 1200.5, "cash_b": 1200.5, "card_a": 800, "card_b": 790},
    {"day": "tue", "cash_a": 950, "cash_b": 1000, "card_a": 610, "card_b": 610},
    {"day": "wed", "cash_a": 0, "cash_b": 0, "card_a": None, "card_b": 400},
]


def test_reconcile_default_ratio() -> None:
    doc = ok("reconcile", rows=TILL, fields=["cash", "card"])
    assert doc["rows"][:2] == [
        {
            "row": 0,
            "values": {
                "cash_a": "1200.5",
                "cash_b": "1200.5",
                "cash_diff": "0",
                "card_a": "800",
                "card_b": "790",
                "card_diff": "-10",
            },
            "critical": False,
            "critical_fields": [],
            "exact": True,
        },
        # 50 is exactly 0.05 × 1000: on the threshold is not critical
        {
            "row": 1,
            "values": {
                "cash_a": "950",
                "cash_b": "1000",
                "cash_diff": "50",
                "card_a": "610",
                "card_b": "610",
                "card_diff": "0",
            },
            "critical": False,
            "critical_fields": [],
            "exact": True,
        },
    ]
    assert doc["skipped"] == {
        "card_a": {
            "count": 1,
            "reasons": {"null": 1},
            "first": {"row": 2, "reason": "null", "value": None},
        }
    }


def test_reconcile_tighter_ratio() -> None:
    doc = ok("reconcile", rows=TILL, fields=["cash", "card"], critical_ratio="0.01")
    assert [(r["critical"], r["critical_fields"]) for r in doc["rows"]] == [
        (True, ["card"]),
        (True, ["cash"]),
        (True, ["card"]),  # the third row has no `card_a`
    ]
    assert [r.get("reason") for r in doc["rows"]] == ["threshold", "threshold", "missing"]
    assert doc["summary"]["critical_rows"] == 3 and doc["summary"]["missing_rows"] == 1
    assert doc["summary"]["fields"] == {
        "cash": {"diff_total": "50", "critical": 1, "missing": 0},
        "card": {"diff_total": "-10", "critical": 1, "missing": 1},
    }


def test_reconcile_suffixes_and_number_forms() -> None:
    rows = [{"cash_till": "1 200,50", "cash_bank": "1 150"}]
    doc = ok("reconcile", rows=rows, fields=["cash"], suffix_a="till", suffix_b="bank", locale="ru")
    assert doc["rows"][0]["values"] == {
        "cash_till": "1200.5",
        "cash_bank": "1150",
        "cash_diff": "-50.5",
    }
    assert doc["rows"][0]["critical"] is False
    doc = ok(
        "reconcile",
        rows=rows,
        fields=["cash"],
        suffix_a="till",
        suffix_b="bank",
        locale="ru",
        critical_ratio="0,04",
    )
    assert doc["rows"][0]["critical"] is True
    rows = [{"cash_a": "1,200.50", "cash_b": "1,150"}]
    assert ok("reconcile", rows=rows, fields=["cash"], locale="en")["rows"][0]["values"] == {
        "cash_a": "1200.5",
        "cash_b": "1150",
        "cash_diff": "-50.5",
    }


def test_reconcile_steps() -> None:
    doc = ok("reconcile", rows=TILL, fields=["cash", "card"], steps=True)
    assert [s["op"] for s in doc["steps"]] == [
        "read",
        "skip",
        "subtract",
        "compare",
        "subtract",
        "compare",
    ]
    assert doc["steps"][2] == {
        "n": 3,
        "op": "subtract",
        "inputs": ["`cash_b`", "`cash_a`"],
        "result": "50",
        "note": "the total of 3 row differences",
    }
    assert doc["steps"][3]["inputs"] == ["`cash`", "0.05"] and doc["steps"][3]["result"] == "0"


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"suffix_a": "x", "suffix_b": "x"}, "`suffix_a` and `suffix_b` are the same"),
        ({"critical_ratio": "-0.1"}, "`critical_ratio` is negative"),
        ({"fields": ["cash", "tips"]}, "field `tips_a` is in no row of `rows`"),
        ({"rows": []}, "`rows` is empty"),
    ],
)
def test_reconcile_failures(args: dict[str, object], message: str) -> None:
    code, error = fail("reconcile", **{"rows": TILL, "fields": ["cash"], **args})
    assert (code, error["message"]) == ("invalid_input", message)


def test_reconcile_bad_ratio_and_schema() -> None:
    code, error = fail("reconcile", rows=TILL, fields=["cash"], critical_ratio="five")
    assert code == "invalid_input" and error["message"].startswith("`critical_ratio`:")
    for args in ({"rows": TILL, "fields": []}, {"rows": TILL, "fields": ["cash"], "suffix_a": ""}):
        with pytest.raises(SchemaError):
            execute("reconcile", args, S)


def test_reconcile_output_is_bounded() -> None:
    small = Settings(limits=Limits(max_output_chars=300))
    code, error = fail("reconcile", small, rows=TILL * 4, fields=["cash", "card"])
    assert (code, error["message"]) == ("limit_exceeded", "the result is too large")


def test_reconcile_at_the_row_limit() -> None:
    rows = [
        {
            "cash_a": f"{i}.10",
            "cash_b": f"{i}.15",
            "card_a": i * 3,
            "card_b": i * 3 + (i % 50 == 0) * 100,
        }
        for i in range(50_000)
    ]
    doc, elapsed = timed("reconcile", rows=rows, fields=["cash", "card"])
    assert doc["summary"]["rows"] == 50000 and elapsed < budget(3.0)


# --- rank ------------------------------------------------------------------------------------


def test_rank_groups_by_sum() -> None:
    doc = ok("rank", rows=BAKERY, metric_field="sales", group_field="shop")
    assert doc["rows"] == [
        {
            "rank": 1,
            "group": "North",
            "sum": "200.25",
            "count": 2,
            "deviation_pct": "50.0937",
            "z": "0.9819",
            "outlier": False,
            "exact": False,
        },
        {
            "rank": 2,
            "group": "South",
            "sum": "160",
            "count": 2,
            "deviation_pct": "19.925",
            "z": "0.3905",
            "outlier": False,
            "exact": False,
        },
        {
            "rank": 3,
            "group": "East",
            "sum": "40",
            "count": 1,
            "deviation_pct": "-70.0187",
            "z": "-1.3724",
            "outlier": False,
            "exact": False,
        },
    ]
    assert doc["summary"] == {"groups": 3, "mean": "133.4167", "std": "68.0687", "exact": False}
    assert doc["unranked"] == [] and doc["skipped"] == {"sales": SALES_NULL}
    lower = ok("rank", rows=BAKERY, metric_field="sales", group_field="shop", outlier_z="1.2")
    assert [r["outlier"] for r in lower["rows"]] == [False, False, True]


def test_rank_ties_share_the_best_rank() -> None:
    rows = [{"g": "a", "v": 5}, {"g": "b", "v": 9}, {"g": "c", "v": 5}, {"g": "d", "v": 1}]
    doc = ok("rank", rows=rows, metric_field="v", group_field="g")
    assert [(r["rank"], r["group"], r["deviation_pct"], r["z"]) for r in doc["rows"]] == [
        (1, "b", "80", "1.4142"),
        (2, "a", "0", "0"),
        (2, "c", "0", "0"),
        (4, "d", "-80", "-1.4142"),
    ]


def test_rank_edge_cases() -> None:
    doc = ok(
        "rank",
        rows=[{"g": "a", "v": 1}, {"g": "b", "v": None}, {"g": "c", "v": 3}],
        metric_field="v",
        group_field="g",
    )
    assert doc["unranked"] == ["b"]
    assert [(r["group"], r["deviation_pct"], r["z"], r["exact"]) for r in doc["rows"]] == [
        ("c", "50", "1", True),
        ("a", "-50", "-1", True),
    ]
    doc = ok(
        "rank", rows=[{"g": "a", "v": 2}, {"g": "b", "v": 2}], metric_field="v", group_field="g"
    )
    assert [(r["rank"], r["z"], r["outlier"]) for r in doc["rows"]] == [
        (1, None, False),
        (1, None, False),
    ]
    assert doc["summary"]["std"] == "0"
    doc = ok(
        "rank", rows=[{"g": "a", "v": 3}, {"g": "b", "v": -3}], metric_field="v", group_field="g"
    )
    assert [(r["deviation_pct"], r["z"]) for r in doc["rows"]] == [(None, "1"), (None, "-1")]


def test_rank_number_forms() -> None:
    doc = ok(
        "rank", rows=BAKERY, metric_field="sales", group_field="shop", outlier_z="1,2", locale="ru"
    )
    assert [r["outlier"] for r in doc["rows"]] == [False, False, True]
    rows = [{"g": "a", "v": "1,000.5"}, {"g": "b", "v": "2,000.5"}]
    assert (
        ok("rank", rows=rows, metric_field="v", group_field="g", locale="en")["rows"][0]["sum"]
        == "2000.5"
    )


def test_rank_steps() -> None:
    doc = ok("rank", rows=BAKERY, metric_field="sales", group_field="shop", steps=True)
    assert [s["op"] for s in doc["steps"]] == [
        "read",
        "skip",
        "sum",
        "sum",
        "sum",
        "mean",
        "variance",
        "sqrt",
        "rank",
    ]
    assert doc["steps"][-1] == {
        "n": 9,
        "op": "rank",
        "inputs": ["2"],
        "result": "0",
        "note": "3 groups ranked by sum, largest first; 0 with |z| above the threshold",
    }


def test_rank_failures() -> None:
    assert (
        fail(
            "rank",
            Settings(limits=Limits(max_rows=5)),
            rows=BAKERY,
            metric_field="sales",
            group_field="shop",
        )[0]
        == "limit_exceeded"
    )
    code, error = fail(
        "rank", rows=BAKERY, metric_field="sales", group_field="shop", outlier_z="-1"
    )
    assert (code, error["message"]) == ("invalid_input", "`outlier_z` is negative")
    code, error = fail(
        "rank", rows=[{"g": "a", "v": 1}, {"v": 2}], metric_field="v", group_field="g"
    )
    assert (code, error["message"]) == ("invalid_input", "`rows[1]` has no value in `g`")
    with pytest.raises(SchemaError):
        execute("rank", {"rows": BAKERY, "metric_field": "sales"}, S)


def test_rank_at_the_row_limit() -> None:
    rows = [{"g": f"g{i % 5000}", "v": f"{(i * 7919) % 10007}.5"} for i in range(50_000)]
    doc, elapsed = timed("rank", rows=rows, metric_field="v", group_field="g")
    assert doc["summary"]["groups"] == 5000 and elapsed < budget(3.0)


# --- anomalies -------------------------------------------------------------------------------

SCORES = [
    {"pupil": f"p{i}", "score": s} for i, s in enumerate([72, 75, 71, 74, 73, 98, 70, 74, 40, 73])
]


def test_anomalies_zscore() -> None:
    doc = ok("anomalies", rows=SCORES, metric_field="score")
    # 98 has z = 1.9802 and stays in; 40 has z = 2.4371
    assert doc["anomalies"] == [
        {
            "row": 8,
            "value": "40",
            "score": "2.4371",
            "direction": "low",
            "reason": "more than 2 standard deviations below the mean",
            "exact": False,
        }
    ]
    assert doc["summary"] == {
        "method": "zscore",
        "checked": 10,
        "flagged": 1,
        "threshold": "2",
        "center": "72",
        "spread": "13.1301",
        "lower": "45.7398",
        "upper": "98.2602",
        "exact": False,
    }
    lower = ok("anomalies", rows=SCORES, metric_field="score", threshold="1,9", locale="ru")
    assert [a["row"] for a in lower["anomalies"]] == [5, 8]


def test_anomalies_iqr() -> None:
    doc = ok("anomalies", rows=SCORES, metric_field="score", method="iqr")
    assert doc["anomalies"] == [
        {
            "row": 5,
            "value": "98",
            "score": "8.7273",
            "direction": "high",
            "reason": "above Q3 + 1.5 × IQR",
            "exact": False,
        },
        {
            "row": 8,
            "value": "40",
            "score": "11.3636",
            "direction": "low",
            "reason": "below Q1 − 1.5 × IQR",
            "exact": False,
        },
    ]
    assert doc["summary"] == {
        "method": "iqr",
        "checked": 10,
        "flagged": 2,
        "threshold": "1.5",
        "center": "73",
        "spread": "2.75",
        "lower": "67.125",
        "upper": "78.125",
        "exact": True,
    }


def test_anomalies_mad() -> None:
    doc = ok("anomalies", rows=SCORES, metric_field="score", method="mad")
    assert doc["anomalies"] == [
        {
            "row": 5,
            "value": "98",
            "score": "11.2417",
            "direction": "high",
            "reason": "modified z-score above 3.5, above the median",
            "exact": False,
        },
        {
            "row": 8,
            "value": "40",
            "score": "14.839",
            "direction": "low",
            "reason": "modified z-score above 3.5, below the median",
            "exact": True,
        },
    ]
    summary = doc["summary"]
    assert (summary["center"], summary["spread"], summary["lower"], summary["upper"]) == (
        "73",
        "1.5",
        "65.2165",
        "80.7835",
    )


def test_anomalies_skips_and_number_forms() -> None:
    rows = [*SCORES, {"pupil": "p10", "score": None}, {"pupil": "p11", "score": "absent"}]
    doc = ok("anomalies", rows=rows, metric_field="score")
    assert doc["summary"]["checked"] == 10 and doc["skipped"]["score"]["count"] == 2
    ru = [{"v": f"{s},0"} for s in (72, 75, 71, 74, 73, 98, 70, 74, 40, 73)]
    assert [
        a["row"] for a in ok("anomalies", rows=ru, metric_field="v", locale="ru")["anomalies"]
    ] == [8]
    en = [{"v": f"{s}.0"} for s in (72, 75, 71, 74, 73, 98, 70, 74, 40, 73)]
    assert [
        a["row"] for a in ok("anomalies", rows=en, metric_field="v", locale="en")["anomalies"]
    ] == [8]


def test_anomalies_steps() -> None:
    doc = ok("anomalies", rows=SCORES, metric_field="score", steps=True)
    assert [s["op"] for s in doc["steps"]] == ["read", "mean", "variance", "sqrt", "flag"]
    assert doc["steps"][-1] == {
        "n": 5,
        "op": "flag",
        "inputs": ["2"],
        "result": "1",
        "note": "1 of 10 values beyond the threshold",
    }


@pytest.mark.parametrize(
    ("method", "values", "message"),
    [
        (
            "mad",
            [5, 5, 5, 9],
            "the median absolute deviation is 0, so `mad` cannot score the values",
        ),
        ("zscore", [3, 3], "the standard deviation is 0, so `zscore` cannot score the values"),
        (
            "iqr",
            [1, 5, 5, 5, 5, 9],
            "the interquartile range is 0, so `iqr` cannot score the values",
        ),
    ],
)
def test_anomalies_zero_spread_is_a_math_error(
    method: str, values: list[int], message: str
) -> None:
    code, error = fail(
        "anomalies", rows=[{"v": v} for v in values], metric_field="v", method=method
    )
    assert (code, error["message"]) == ("math_error", message) and error["hint"]


def test_anomalies_failures() -> None:
    assert (
        fail("anomalies", Settings(limits=Limits(max_rows=9)), rows=SCORES, metric_field="score")[0]
        == "limit_exceeded"
    )
    code, error = fail("anomalies", rows=SCORES, metric_field="score", threshold="-2")
    assert (code, error["message"]) == ("invalid_input", "`threshold` is negative")
    assert fail("anomalies", rows=SCORES, metric_field="grade")[0] == "invalid_input"
    with pytest.raises(SchemaError):
        execute("anomalies", {"rows": SCORES, "metric_field": "score", "method": "grubbs"}, S)


def test_anomalies_at_the_row_limit() -> None:
    rows = [{"v": (i * 7919) % 10007 if i % 1000 else 10**6} for i in range(50_000)]
    for method in ("zscore", "iqr", "mad"):
        doc, elapsed = timed("anomalies", S, rows=rows, metric_field="v", method=method)
        assert doc["summary"]["flagged"] == 50 and elapsed < budget(3.0)


# --- trend -----------------------------------------------------------------------------------

DAYS = [
    {"day": "2026-03-03", "loaves": 110},
    {"day": "2026-03-01", "loaves": 100},
    {"day": "2026-03-02", "loaves": "105"},
    {"day": "2026-03-05", "loaves": 120},
    {"day": "2026-03-04", "loaves": None},
    {"day": "2026-03-06", "loaves": 99},
]


def test_trend() -> None:
    doc = ok("trend", rows=DAYS, metric_field="loaves", date_field="day", window=3)
    assert doc["points"] == [
        {
            "row": 1,
            "date": "2026-03-01",
            "value": "100",
            "moving_avg": None,
            "change_pct": None,
            "exact": True,
        },
        {
            "row": 2,
            "date": "2026-03-02",
            "value": "105",
            "moving_avg": None,
            "change_pct": "5",
            "exact": True,
        },
        {
            "row": 0,
            "date": "2026-03-03",
            "value": "110",
            "moving_avg": "105",
            "change_pct": "4.7619",
            "exact": False,
        },
        {
            "row": 3,
            "date": "2026-03-05",
            "value": "120",
            "moving_avg": "111.6667",
            "change_pct": "9.0909",
            "exact": False,
        },
        {
            "row": 5,
            "date": "2026-03-06",
            "value": "99",
            "moving_avg": "109.6667",
            "change_pct": "-17.5",
            "exact": False,
        },
    ]
    # exactly 1 % is not "under 1 %", so the direction is down, not flat
    assert doc["summary"] == {
        "points": 5,
        "first": "100",
        "last": "99",
        "total_change_pct": "-1",
        "volatility": "7.6785",
        "direction": "down",
        "exact": False,
    }
    assert doc["skipped"] == {
        "loaves": {
            "count": 1,
            "reasons": {"null": 1},
            "first": {"row": 4, "reason": "null", "value": None},
        }
    }


@pytest.mark.parametrize(
    ("values", "direction", "total"),
    [
        ([100, "100.5"], "flat", "0.5"),
        ([100, 101], "up", "1"),
        ([0, 5], "up", None),
        ([4, 4], "flat", "0"),
        ([-50, -60], "down", "-20"),
    ],
)
def test_trend_direction(values: list[object], direction: str, total: str | None) -> None:
    rows = [{"d": f"2026-01-0{i + 1}", "v": v} for i, v in enumerate(values)]
    summary = ok("trend", rows=rows, metric_field="v", date_field="d")["summary"]
    assert (summary["direction"], summary["total_change_pct"]) == (direction, total)


def test_trend_edges() -> None:
    doc = ok("trend", rows=[{"d": "x", "v": 5}], metric_field="v", date_field="d", window=1)
    assert doc["points"] == [
        {"row": 0, "date": "x", "value": "5", "moving_avg": "5", "change_pct": None, "exact": True}
    ]
    assert (doc["summary"]["direction"], doc["summary"]["volatility"]) == ("flat", "0")
    assert all(
        p["moving_avg"] is None
        for p in ok("trend", rows=DAYS, metric_field="loaves", date_field="day")["points"]
    )
    # dates are ordered as text: "10" sorts before "9"; equal dates keep their input order
    rows = [{"d": 9, "v": 1}, {"d": 10, "v": 2}, {"d": 9, "v": 3}]
    assert [
        p["row"] for p in ok("trend", rows=rows, metric_field="v", date_field="d")["points"]
    ] == [1, 0, 2]


def test_trend_number_forms() -> None:
    rows = [{"d": "1", "v": "1 000"}, {"d": "2", "v": "1 100,5"}]
    doc = ok("trend", rows=rows, metric_field="v", date_field="d", locale="ru")
    assert doc["points"][1]["change_pct"] == "10.05"
    rows = [{"d": "1", "v": "1,000"}, {"d": "2", "v": "1,100.5"}]
    assert (
        ok("trend", rows=rows, metric_field="v", date_field="d", locale="en")["points"][1][
            "change_pct"
        ]
        == "10.05"
    )


def test_trend_steps() -> None:
    doc = ok("trend", rows=DAYS, metric_field="loaves", date_field="day", window=3, steps=True)
    assert [s["op"] for s in doc["steps"]] == [
        "read",
        "skip",
        "sort",
        "moving_average",
        "percent_change",
        "variance",
        "sqrt",
    ]
    assert doc["steps"][4] == {
        "n": 5,
        "op": "percent_change",
        "inputs": ["100", "99"],
        "result": "-1",
    }


def test_trend_failures() -> None:
    assert (
        fail(
            "trend",
            Settings(limits=Limits(max_rows=5)),
            rows=DAYS,
            metric_field="loaves",
            date_field="day",
        )[0]
        == "limit_exceeded"
    )
    code, error = fail(
        "trend", rows=[{"day": "a", "v": 1}, {"v": 2}], metric_field="v", date_field="day"
    )
    assert (code, error["message"]) == ("invalid_input", "`rows[1]` has no value in `day`")
    assert fail("trend", rows=DAYS, metric_field="loaves", date_field="date")[0] == "invalid_input"
    with pytest.raises(SchemaError):
        execute(
            "trend", {"rows": DAYS, "metric_field": "loaves", "date_field": "day", "window": 0}, S
        )


def test_trend_at_the_row_limit() -> None:
    rows = big_bakery()
    doc, elapsed = timed("trend", rows=rows, metric_field="sales", date_field="day")
    assert doc["summary"]["points"] == 50000 and elapsed < budget(3.0)
    started = time.monotonic()
    code, error = fail("trend", S, rows=rows, metric_field="sales", date_field="day")
    assert (code, error["message"]) == ("limit_exceeded", "the result is too large")
    assert time.monotonic() - started < budget(3.0)


# --- correlate -------------------------------------------------------------------------------

STUDY = [{"hours": h, "score": s} for h, s in [(1, 52), (2, 55), (3, 61), (4, 64), (5, 70)]]


def pairs(xs: list[object], ys: list[object]) -> list[dict[str, object]]:
    return [{"a": x, "b": y} for x, y in zip(xs, ys, strict=True)]


def test_correlate_pearson() -> None:
    doc = ok("correlate", rows=STUDY, field_a="hours", field_b="score")
    assert doc == {
        "ok": True,
        "value": "0.993399",
        "exact": False,
        "formatted": "0.993399",
        "method": "pearson",
        "n": 5,
        "direction": "positive",
        "strength": "strong",
        "skipped": {},
    }
    assert (
        ok("correlate", rows=STUDY, field_a="hours", field_b="score", locale="ru")["formatted"]
        == "0,993399"
    )


@pytest.mark.parametrize(
    ("xs", "ys", "value", "exact", "direction", "strength"),
    [
        ([1, 2, 3], [2, 4, 6], "1", True, "positive", "strong"),
        ([1, 2, 3], [3, 2, 1], "-1", True, "negative", "strong"),
        ([1, 2, 3, 4], [2, 1, 4, 3], "0.6", True, "positive", "moderate"),
        ([1, 2, 3, 4], [1, 3, 2, 1], "-0.13484", False, "negative", "weak"),
        ([1, 2, 3, 4, 5], [2, 1, 4, 3, 1], "0", True, "none", "weak"),
    ],
)
def test_correlate_classes(
    xs: list[object], ys: list[object], value: str, exact: bool, direction: str, strength: str
) -> None:
    doc = ok("correlate", rows=pairs(xs, ys), field_a="a", field_b="b")
    assert (doc["value"], doc["exact"], doc["direction"], doc["strength"]) == (
        value,
        exact,
        direction,
        strength,
    )


def test_correlate_spearman_averages_tied_ranks() -> None:
    doc = ok(
        "correlate",
        rows=pairs([1, 2, 2, 3], [10, 20, 30, 40]),
        field_a="a",
        field_b="b",
        method="spearman",
    )
    assert (doc["value"], doc["exact"], doc["strength"], doc["method"]) == (
        "0.948683",
        False,
        "strong",
        "spearman",
    )


def test_correlate_uses_rows_where_both_are_numbers() -> None:
    rows = [*pairs([1, 2, 3], [2, 4, 6]), {"a": None, "b": 100}, {"a": 50, "b": "n/a"}]
    doc = ok("correlate", rows=rows, field_a="a", field_b="b")
    assert (doc["value"], doc["n"]) == ("1", 3)
    assert set(doc["skipped"]) == {"a", "b"}
    doc = ok(
        "correlate",
        rows=pairs(["1,5", "2,5", "3,5"], ["1 000", "2 000", "3 000"]),
        field_a="a",
        field_b="b",
        locale="ru",
    )
    assert doc["value"] == "1"
    doc = ok(
        "correlate",
        rows=pairs(["1.5", "2.5", "3.5"], ["1,000", "3,000", "2,000"]),
        field_a="a",
        field_b="b",
        locale="en",
    )
    assert (doc["value"], doc["strength"]) == ("0.5", "moderate")


def test_correlate_steps() -> None:
    doc = ok("correlate", rows=STUDY, field_a="hours", field_b="score", steps=True)
    assert [s["op"] for s in doc["steps"]] == ["read", "pair", "r_squared", "sqrt"]
    assert doc["steps"][2]["result"] == "0.986842" and doc["steps"][-1]["result"] == doc["value"]
    spearman = ok(
        "correlate", rows=STUDY, field_a="hours", field_b="score", method="spearman", steps=True
    )
    assert [s["op"] for s in spearman["steps"]] == ["read", "pair", "rank", "r_squared", "sqrt"]


def test_correlate_failures() -> None:
    assert (
        fail(
            "correlate",
            Settings(limits=Limits(max_rows=4)),
            rows=STUDY,
            field_a="hours",
            field_b="score",
        )[0]
        == "limit_exceeded"
    )
    code, error = fail("correlate", rows=pairs([1, 2, 3], [5, 5, 5]), field_a="a", field_b="b")
    assert (code, error["message"]) == ("math_error", "`b` has the same value in every row")
    code, error = fail(
        "correlate", rows=[{"a": 1, "b": 2}, {"a": None, "b": 3}], field_a="a", field_b="b"
    )
    assert (code, error["message"]) == ("invalid_input", "`a` and `b` are both numbers in 1 row(s)")
    assert fail("correlate", rows=STUDY, field_a="hours", field_b="grade")[0] == "invalid_input"
    with pytest.raises(SchemaError):
        execute(
            "correlate",
            {"rows": STUDY, "field_a": "hours", "field_b": "score", "method": "kendall"},
            S,
        )


def test_correlate_at_the_row_limit() -> None:
    rows = big_bakery()
    for method in ("pearson", "spearman"):
        doc, elapsed = timed(
            "correlate", S, rows=rows, field_a="sales", field_b="price", method=method
        )
        assert doc["n"] == 50000 and elapsed < budget(3.0)


# --- fix round 1 ------------------------------------------------------------------------------


def _sqrt(value: Fraction) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 200
        return (Decimal(value.numerator) / Decimal(value.denominator)).sqrt()


def _agrees_to_50_digits(text: str, reference: Decimal) -> None:
    """`text` is `reference` rounded to 50 significant digits, the rest zero."""
    want = Context(prec=50, rounding=ROUND_HALF_UP).plus(reference)
    assert Decimal(text) == want, (text, want)


def _population_variance(values: list[int]) -> Fraction:
    mean = Fraction(sum(values), len(values))
    return sum(((Fraction(v) - mean) ** 2 for v in values), Fraction(0)) / len(values)


def test_a_field_listed_twice_is_refused() -> None:
    code, error = fail("reconcile", rows=TILL, fields=["cash", "cash"])
    assert (code, error["message"]) == ("invalid_input", "field `cash` is listed twice")
    assert error["hint"]
    code, error = fail(
        "diff",
        rows_a=MONTH_A,
        rows_b=MONTH_B,
        key_field="item",
        value_fields=["sales", "units", "sales"],
    )
    assert (code, error["message"]) == ("invalid_input", "field `sales` is listed twice")
    # refused before the rows are looked at
    code, error = fail("reconcile", rows=[], fields=["v", "v"])
    assert error["message"] == "field `v` is listed twice"


def test_inexact_figures_have_50_significant_digits() -> None:
    sums = [1, 2, 4]
    rows = [{"g": g, "v": v} for g, v in zip("abc", sums, strict=True)]
    sd = _sqrt(_population_variance(sums))
    doc = ok("rank", rows=rows, metric_field="v", group_field="g", places=150)
    by_group = {r["group"]: r for r in doc["rows"]}
    with localcontext() as ctx:
        ctx.prec = 200
        mean = Decimal(7) / Decimal(3)
        for g, v in zip("abc", sums, strict=True):
            _agrees_to_50_digits(by_group[g]["z"], (Decimal(v) - mean) / sd)
    _agrees_to_50_digits(doc["summary"]["std"], sd)

    values = [1, 2, 3, 4, 50]
    rows = [{"v": v} for v in values]
    sd = _sqrt(_population_variance(values))
    doc = ok("anomalies", rows=rows, metric_field="v", threshold="1", places=150)
    assert [a["row"] for a in doc["anomalies"]] == [4]
    with localcontext() as ctx:
        ctx.prec = 200
        _agrees_to_50_digits(doc["anomalies"][0]["score"], (Decimal(50) - Decimal(12)) / sd)
    _agrees_to_50_digits(doc["summary"]["spread"], sd)
    doc = ok("stats", rows=rows, metric_field="v", places=150)
    _agrees_to_50_digits(doc["rows"][0]["std"], sd)
    days = [{"d": f"2026-01-0{i + 1}", "v": v} for i, v in enumerate(values)]
    doc = ok("trend", rows=days, metric_field="v", date_field="d", places=150)
    _agrees_to_50_digits(doc["summary"]["volatility"], sd)

    xs, ys = [1, 2, 3, 4, 5], [2, 1, 4, 3, 7]
    n = len(xs)
    sxx = n * sum(x * x for x in xs) - sum(xs) ** 2
    syy = n * sum(y * y for y in ys) - sum(ys) ** 2
    sxy = n * sum(x * y for x, y in zip(xs, ys, strict=True)) - sum(xs) * sum(ys)
    doc = ok("correlate", rows=pairs(xs, ys), field_a="a", field_b="b", places=150)
    _agrees_to_50_digits(doc["value"], _sqrt(Fraction(sxy * sxy, sxx * syy)))


HUGE = [{"v": Decimal("1e99999"), "w": Decimal("1e-99999")}]
CELL_REFUSAL = ("limit_exceeded", "a cell is too large for a table")


def test_a_huge_cell_is_refused_fast() -> None:
    for name, args in (
        ("stats", {"rows": HUGE * 200, "metric_field": "v"}),
        ("stats", {"rows": HUGE * 200, "metric_field": "w"}),
        ("aggregate", {"rows": HUGE * 2000, "agg_fields": {"v": "sum", "w": "mean"}}),
    ):
        started = time.monotonic()
        code, error = fail(name, **args)
        assert (code, error["message"]) == CELL_REFUSAL
        assert (
            error["hint"]
            == "table cells are limited to 1000 digits; use calculate for one large number"
        )
        assert time.monotonic() - started < budget(1.0)


@pytest.mark.parametrize(
    "cell",
    [
        Decimal("1e1000"),
        Decimal("1e-1001"),
        10**1000,
        "1" * 100_001,
        "1" * 1001,
        "0." + "0" * 1500 + "1",
    ],
)
def test_cell_size_bounds(cell: object) -> None:
    code, error = fail("stats", rows=[{"v": 1}, {"v": cell}], metric_field="v")
    assert (code, error["message"]) == CELL_REFUSAL


def test_a_thousand_digit_cell_still_works() -> None:
    big = 10**999 + 7
    doc = ok("stats", rows=[{"v": big}, {"v": 1}], metric_field="v")
    assert doc["rows"][0]["sum"] == str(big + 1)
    doc = ok("aggregate", rows=[{"v": str(big)}], agg_fields={"v": "max"})
    assert doc["rows"][0]["values"]["v"] == str(big)


def test_a_long_text_cell_is_still_skipped() -> None:
    doc = ok(
        "stats",
        rows=[{"v": 1}, {"v": "x" * 100_001}, {"v": "3 " + "word " * 5000}],
        metric_field="v",
    )
    assert doc["skipped"]["v"]["reasons"] == {"not a number": 2}


def test_cells_are_not_formatted_for_the_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    import behemath.kernel.numbers as numbers

    def forbidden(*args: object) -> str:
        raise AssertionError("a table cell was localized")

    monkeypatch.setattr(numbers, "localized", forbidden)
    ok("aggregate", rows=BAKERY, agg_fields={"sales": "sum"}, group_field="shop")
    ok("stats", rows=BAKERY, metric_field="sales")


def _unique(n: int = 50_000) -> list[dict[str, object]]:
    return [{"g": f"g{i}", "k": f"g{i}", "v": i % 997, "day": f"d{i:06d}"} for i in range(n)]


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("rank", {"metric_field": "v", "group_field": "g"}),
        ("aggregate", {"agg_fields": {"v": "sum"}, "group_field": "g"}),
        ("stats", {"metric_field": "v", "group_field": "g"}),
        ("trend", {"metric_field": "v", "date_field": "day"}),
        ("anomalies", {"metric_field": "v", "threshold": "0"}),
    ],
)
def test_a_large_result_is_refused_before_it_is_built(name: str, args: dict[str, object]) -> None:
    started = time.monotonic()
    code, error = fail(name, rows=_unique(), places=1000, **args)
    assert (code, error["message"]) == ("limit_exceeded", "the result is too large")
    assert "places" in error["hint"] and "rows" in error["hint"]
    assert time.monotonic() - started < budget(1.0)


def test_a_large_diff_or_reconcile_is_refused_before_it_is_built() -> None:
    rows = _unique()
    started = time.monotonic()
    code, error = fail(
        "diff",
        rows_a=rows[:25_000],
        rows_b=rows[:25_000],
        key_field="k",
        value_fields=["v"],
        places=1000,
    )
    assert (code, error["message"]) == ("limit_exceeded", "the result is too large")
    assert time.monotonic() - started < budget(1.0)
    rec = [{"v_a": r["v"], "v_b": r["v"]} for r in rows]
    started = time.monotonic()
    code, error = fail("reconcile", rows=rec, fields=["v"], places=1000)
    assert (code, error["message"]) == ("limit_exceeded", "the result is too large")
    assert time.monotonic() - started < budget(1.0)


def test_a_small_result_from_many_rows_is_not_refused() -> None:
    doc = ok(
        "aggregate",
        S,
        rows=big_bakery(),
        agg_fields={"sales": "sum"},
        group_field="shop",
        places=1000,
    )
    assert len(doc["rows"]) == 40
    one = [{"k": "x", "v": 1}] + [{"k": f"a{i}", "v": 1} for i in range(20_000)]
    two = [{"k": "x", "v": 2}] + [{"k": f"b{i}", "v": 1} for i in range(20_000)]
    doc = ok("diff", rows_a=one, rows_b=two, key_field="k", value_fields=["v"], places=1000)
    assert len(doc["rows"]) == 1 and len(doc["only_a"]) == 20_000


def test_reconcile_flags_a_row_with_one_side_missing() -> None:
    doc = ok("reconcile", rows=TILL, fields=["cash", "card"])
    row = doc["rows"][2]
    assert row == {
        "row": 2,
        "values": {
            "cash_a": "0",
            "cash_b": "0",
            "cash_diff": "0",
            "card_a": None,
            "card_b": "400",
            "card_diff": None,
        },
        "critical": True,
        "critical_fields": ["card"],
        "missing_fields": ["card"],
        "reason": "missing",
        "exact": True,
    }
    assert doc["rows"][0]["values"] == {
        "cash_a": "1200.5",
        "cash_b": "1200.5",
        "cash_diff": "0",
        "card_a": "800",
        "card_b": "790",
        "card_diff": "-10",
    }
    assert "reason" not in doc["rows"][0]
    assert doc["summary"] == {
        "rows": 3,
        "critical_rows": 1,
        "missing_rows": 1,
        "fields": {
            "cash": {"diff_total": "50", "critical": 0, "missing": 0},
            "card": {"diff_total": "-10", "critical": 0, "missing": 1},
        },
        "exact": True,
    }


def test_reconcile_reasons_and_both_sides_missing() -> None:
    rows = [
        {"v_a": 1000, "v_b": 1},
        {"v_a": 1_000_000, "v_b": ""},
        {"v_a": None, "v_b": None},
        {"v_a": 5, "v_b": "n/a"},
    ]
    doc = ok("reconcile", rows=rows, fields=["v"])
    assert [(r["critical"], r.get("reason")) for r in doc["rows"]] == [
        (True, "threshold"),
        (True, "missing"),
        (False, None),
        (True, "missing"),
    ]
    assert doc["rows"][2]["values"] == {"v_a": None, "v_b": None, "v_diff": None}
    assert doc["summary"]["critical_rows"] == 3 and doc["summary"]["missing_rows"] == 2
    assert doc["summary"]["fields"]["v"] == {"diff_total": "-999", "critical": 1, "missing": 2}


def test_a_suffix_cannot_be_diff() -> None:
    code, error = fail("reconcile", rows=[{"v_diff": 1, "v_b": 2}], fields=["v"], suffix_a="diff")
    assert (code, error["message"]) == ("invalid_input", "a suffix cannot be `diff`")


def test_keys_are_compared_by_their_canonical_number() -> None:
    rows_a = [{"k": 1.5, "v": 1}, {"k": "2024", "v": 1}, {"k": True, "v": 1}, {"k": " x", "v": 1}]
    rows_b = [{"k": "1.50", "v": 2}, {"k": 2024, "v": 2}, {"k": "true", "v": 2}, {"k": "x", "v": 2}]
    doc = ok("diff", rows_a=rows_a, rows_b=rows_b, key_field="k", value_fields=["v"])
    assert [r["key"] for r in doc["rows"]] == ["1.5", "2024"]
    assert (doc["only_a"], doc["only_b"]) == (["true", " x"], ["true", "x"])
    doc = ok(
        "diff",
        rows_a=[{"k": "1,5", "v": 1}],
        rows_b=[{"k": 1.5, "v": 2}],
        key_field="k",
        value_fields=["v"],
        locale="ru",
    )
    assert [r["key"] for r in doc["rows"]] == ["1,5"]
    doc = ok(
        "diff",
        rows_a=[{"k": "1,5", "v": 1}],
        rows_b=[{"k": 1.5, "v": 2}],
        key_field="k",
        value_fields=["v"],
        locale="en",
    )
    assert doc["rows"] == [] and doc["only_a"] == ["1,5"]


def test_groups_are_compared_by_their_canonical_number() -> None:
    rows = [{"g": 1.5, "v": 1}, {"g": "1.50", "v": 2}, {"g": True, "v": 3}, {"g": "true", "v": 4}]
    doc = ok("aggregate", rows=rows, agg_fields={"v": "sum"}, group_field="g")
    assert [(r["group"], r["values"]["v"]) for r in doc["rows"]] == [
        ("1.5", "3"),
        ("true", "3"),
        ("true", "4"),
    ]
    doc = ok("rank", rows=rows, metric_field="v", group_field="g")
    assert sorted(r["sum"] for r in doc["rows"]) == ["3", "3", "4"]


def test_a_repeated_key_is_one_key_whatever_its_type() -> None:
    _, error = fail(
        "diff",
        rows_a=[{"k": 2024, "v": 1}, {"k": "2024", "v": 2}],
        rows_b=[{"k": 1, "v": 1}],
        key_field="k",
        value_fields=["v"],
    )
    assert error["message"] == "key `2024` repeats in `rows_a` (rows 0 and 1)"


def test_count_skips_blank_text() -> None:
    rows = [{"v": ""}, {"v": "   "}, {"v": "abc"}, {"v": 0}, {"v": None}, {}]
    doc = ok("aggregate", rows=rows, agg_fields={"v": "count"})
    assert doc["rows"][0]["values"] == {"v": "2"}
    assert doc["skipped"]["v"]["reasons"] == {"empty": 2, "null": 1, "missing": 1}


def test_error_messages_cut_what_they_quote() -> None:
    key = "k" * 1_000_000
    _, error = fail(
        "diff",
        rows_a=[{"k": key, "v": 1}, {"k": key, "v": 2}],
        rows_b=[{"k": "x", "v": 1}],
        key_field="k",
        value_fields=["v"],
    )
    assert error["message"] == f"key `{'k' * 39}…` repeats in `rows_a` (rows 0 and 1)"
    _, error = fail("stats", rows=[{"v": 1}], metric_field="f" * 10_000)
    assert len(json.dumps(error)) < 400 and "…" in error["message"]
    _, error = fail("reconcile", rows=TILL, fields=["cash"], critical_ratio="x" * 100_000)
    assert len(json.dumps(error)) < 600
    wide = [{f"k{i}": i for i in range(25)}]
    _, error = fail("stats", rows=wide, metric_field="nope")
    assert error["hint"] == (
        "fields of the first row: k0, k1, k2, k3, k4, k5, k6, k7, k8, k9, … and 15 more"
    )


def test_an_ambiguous_comma_is_said_to_be_ambiguous() -> None:
    doc = ok("stats", rows=[{"v": "1,5"}, {"v": 2}], metric_field="v", locale="en")
    assert doc["skipped"]["v"]["reasons"] == {"ambiguous": 1}


def test_shares_rounded_independently_are_noted() -> None:
    rows = [{"g": "a", "v": 1}, {"g": "b", "v": 1}, {"g": "c", "v": 1}]
    doc = ok("aggregate", rows=rows, agg_fields={"v": "sum"}, group_field="g")
    assert [r["values"]["v_share_pct"] for r in doc["rows"]] == ["33.3333"] * 3
    assert doc["notes"] == ["shares are rounded independently and may not add up to 100"]
    doc = ok("aggregate", rows=rows, agg_fields={"v": "sum"}, group_field="g", places=0)
    assert doc["notes"] == ["shares are rounded independently and may not add up to 100"]
    doc = ok("aggregate", rows=rows[:2], agg_fields={"v": "sum"}, group_field="g")
    assert "notes" not in doc


def test_two_points_always_correlate_perfectly() -> None:
    doc = ok("correlate", rows=pairs([1, 2], [5, 9]), field_a="a", field_b="b")
    assert doc["value"] == "1" and doc["notes"] == ["two points always correlate perfectly"]
    assert "notes" not in ok(
        "correlate", rows=pairs([1, 2, 3], [5, 9, 4]), field_a="a", field_b="b"
    )


def test_identifiers_with_leading_zeros_stay_text() -> None:
    rows_a = [{"k": "007", "v": 1}, {"k": "7", "v": 2}, {"k": 7, "v": 3}, {"k": "+7", "v": 4}]
    rows_b = [{"k": "007", "v": 10}, {"k": 7.0, "v": 20}, {"k": "+7", "v": 40}]
    _, error = fail("diff", rows_a=rows_a, rows_b=rows_b, key_field="k", value_fields=["v"])
    assert error["message"] == "key `7` repeats in `rows_a` (rows 1 and 2)"
    doc = ok("diff", rows_a=rows_a[:2], rows_b=rows_b, key_field="k", value_fields=["v"])
    assert [(r["key"], r["values"]["v"]["diff"]) for r in doc["rows"]] == [
        ("007", "9"),
        ("7", "18"),
    ]
    assert doc["only_b"] == ["+7"]
    rows = [{"g": "007", "v": 1}, {"g": "7", "v": 2}, {"g": 7, "v": 3}, {"g": "1e3", "v": 4}]
    doc = ok("aggregate", rows=rows, agg_fields={"v": "sum"}, group_field="g")
    assert [(r["group"], r["values"]["v"]) for r in doc["rows"]] == [
        ("007", "1"),
        ("7", "5"),
        ("1e3", "4"),
    ]
    doc = ok("rank", rows=rows, metric_field="v", group_field="g")
    assert sorted(r["group"] for r in doc["rows"]) == ["007", "1e3", "7"]


def test_a_group_is_shown_as_first_written() -> None:
    rows = [{"g": "1.50", "v": 1}, {"g": 1.5, "v": 2}, {"g": "1.5", "v": 3}, {"g": "0.5", "v": 4}]
    doc = ok("aggregate", rows=rows, agg_fields={"v": "sum"}, group_field="g")
    assert [(r["group"], r["values"]["v"]) for r in doc["rows"]] == [("1.50", "6"), ("0.5", "4")]
    doc = ok("stats", rows=rows, metric_field="v", group_field="g")
    assert [r["group"] for r in doc["rows"]] == ["1.50", "0.5"]
    doc = ok(
        "diff",
        rows_a=[{"k": "1.50", "v": 1}],
        rows_b=[{"k": 1.5, "v": 2}],
        key_field="k",
        value_fields=["v"],
    )
    assert [r["key"] for r in doc["rows"]] == ["1.50"]
    doc = ok(
        "diff",
        rows_a=[{"k": "1,5", "v": 1}],
        rows_b=[{"k": 1.5, "v": 2}],
        key_field="k",
        value_fields=["v"],
        locale="ru",
    )
    assert [r["key"] for r in doc["rows"]] == ["1,5"]
