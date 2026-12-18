"""The operation catalogue: one entry per tool, in presentation order (spec 8)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from behemath.operations import arith, checker, finance, symbolic, tables, units
from behemath.operations.common import Call, CommonArgs, Result, ValueResult
from behemath.operations.health import HealthResult, health


@dataclass(frozen=True)
class Operation:
    name: str
    area: str
    summary: str
    input_model: type[CommonArgs]
    output_model: type[Result]
    handler: Callable[[Any, Call], dict[str, Any]]
    example: dict[str, Any]
    pinned: bool = False
    needs_worker: bool = False
    # an `ok` document for which this is true exits 10 on the CLI (spec 8.1)
    found_wrong: Callable[[Mapping[str, Any]], bool] | None = None
    # the CLI's human-mode lines; None prints `formatted`, else indented JSON
    human: Callable[[Mapping[str, Any]], list[str]] | None = None
    # like `human`, for lines that also need the arguments the caller gave (wire names)
    human_args: Callable[[Mapping[str, Any], Mapping[str, Any]], list[str]] | None = None

    @property
    def tool(self) -> str:
        return "behemath_" + self.name.replace("-", "_")


OPERATIONS: tuple[Operation, ...] = (
    Operation(
        "calculate",
        "A",
        "Evaluate an expression exactly (+ - * / ^, n!, sqrt, ln, sin, log, 30°); use it instead "
        "of computing yourself. `define` takes named formulas. Odd roots are real: "
        "(-8)^(1/3) = -2.",
        arith.CalculateArgs,
        arith.CalculateResult,
        arith.calculate,
        {"expression": "620 × 24 × 30"},
        pinned=True,
        human=arith.calculate_lines,
    ),
    Operation(
        "percent-of",
        "A",
        "What percent one number is of another (part / whole x 100).",
        arith.PercentOfArgs,
        ValueResult,
        arith.percent_of_op,
        {"part": 45, "whole": 180},
    ),
    Operation(
        "percent-change",
        "A",
        "The percentage change from an old value to a new one, with the difference.",
        arith.PercentChangeArgs,
        arith.PercentChangeResult,
        arith.percent_change_op,
        {"old": 200, "new": 250},
    ),
    Operation(
        "percent-apply",
        "A",
        "Raise or lower a base value by a percentage (base x (1 + percent / 100)).",
        arith.PercentApplyArgs,
        arith.PercentApplyResult,
        arith.percent_apply_op,
        {"base": 200, "percent": 15},
    ),
    Operation(
        "shares",
        "A",
        "Each value's percentage share of the total; can balance rounding so shares sum to 100.",
        arith.SharesArgs,
        arith.SharesResult,
        arith.shares_op,
        {"values": [1, 1, 2], "labels": ["a", "b", "c"]},
        human=arith.shares_lines,
    ),
    Operation(
        "round",
        "A",
        "Round a number to a number of decimal places or significant digits.",
        arith.RoundArgs,
        ValueResult,
        arith.round_op,
        {"value": "2.5"},
    ),
    Operation(
        "format",
        "A",
        "Write a number with the locale's digit grouping and decimal mark.",
        arith.FormatArgs,
        ValueResult,
        arith.format_op,
        {"value": 446400},
    ),
    Operation(
        "check",
        "B",
        "Find every calculation a text states («a × b = c», «c (a × b)»), recompute it and list "
        "the wrong and the unjudged; a rounding must keep 2 significant digits (1 after `≈`).",
        checker.CheckArgs,
        checker.CheckResult,
        checker.check,
        {"text": "The school orders 24 × 35 = 840 notebooks."},
        pinned=True,
        found_wrong=checker.check_found_wrong,
        human=checker.check_lines,
    ),
    Operation(
        "verify",
        "B",
        "Whether a claimed result equals an expression's value within the claim's own written "
        "rounding (`430 thousand` allows ±500) and keeps 2 significant digits (1 after `≈`).",
        checker.VerifyArgs,
        checker.VerifyResult,
        checker.verify,
        {"expression": "24 × 35", "claimed": "840"},
        found_wrong=checker.verify_found_wrong,
        human=checker.verify_lines,
    ),
    Operation(
        "aggregate",
        "C",
        "Sum, mean, median, count, min or max of fields over rows, per group, with each "
        "group's share of a sum.",
        tables.AggregateArgs,
        tables.AggregateResult,
        tables.aggregate_op,
        {
            "rows": [
                {"shop": "North", "sales": 120},
                {"shop": "South", "sales": "95.5"},
                {"shop": "North", "sales": 80.25},
            ],
            "agg_fields": {"sales": "sum"},
            "group_field": "shop",
        },
        pinned=True,
    ),
    Operation(
        "stats",
        "C",
        "Count, sum, mean, median, standard deviation, min, max and quartiles of a field, "
        "per group.",
        tables.StatsArgs,
        tables.StatsResult,
        tables.stats_op,
        {"rows": [{"sales": 120}, {"sales": "95.5"}, {"sales": 80.25}], "metric_field": "sales"},
    ),
    Operation(
        "diff",
        "C",
        "Compare two tables by key: each value in both, the difference b - a and its "
        "percentage; keys found on one side only are listed.",
        tables.DiffArgs,
        tables.DiffResult,
        tables.diff_op,
        {
            "rows_a": [{"item": "bread", "sales": 120}, {"item": "cake", "sales": 80}],
            "rows_b": [{"item": "bread", "sales": 150}, {"item": "tart", "sales": 25}],
            "key_field": "item",
            "value_fields": ["sales"],
        },
    ),
    Operation(
        "rank",
        "C",
        "Rank groups by the sum of a field, with each sum's deviation from the mean in %, "
        "its z-score and an outlier flag.",
        tables.RankArgs,
        tables.RankResult,
        tables.rank_op,
        {
            "rows": [
                {"shop": "North", "sales": 120},
                {"shop": "South", "sales": "95.5"},
                {"shop": "North", "sales": 80.25},
                {"shop": "East", "sales": 40},
            ],
            "metric_field": "sales",
            "group_field": "shop",
        },
    ),
    Operation(
        "anomalies",
        "C",
        "Find rows whose value is far from the rest, by z-score, interquartile range or "
        "median absolute deviation.",
        tables.AnomaliesArgs,
        tables.AnomaliesResult,
        tables.anomalies_op,
        {
            "rows": [{"score": s} for s in (72, 75, 71, 74, 73, 98, 70, 74, 40, 73)],
            "metric_field": "score",
        },
    ),
    Operation(
        "trend",
        "C",
        "Order rows by a date field and give a moving average, the change per row in %, "
        "the total change, a direction and the volatility.",
        tables.TrendArgs,
        tables.TrendResult,
        tables.trend_op,
        {
            "rows": [
                {"day": "2026-03-02", "loaves": 105},
                {"day": "2026-03-01", "loaves": 100},
                {"day": "2026-03-03", "loaves": 110},
            ],
            "metric_field": "loaves",
            "date_field": "day",
            "window": 2,
        },
    ),
    Operation(
        "correlate",
        "C",
        "The Pearson or Spearman correlation of two fields over rows, with its direction "
        "and strength.",
        tables.CorrelateArgs,
        tables.CorrelateResult,
        tables.correlate_op,
        {
            "rows": [
                {"hours": 1, "score": 52},
                {"hours": 2, "score": 55},
                {"hours": 3, "score": 61},
                {"hours": 4, "score": 64},
                {"hours": 5, "score": 70},
            ],
            "field_a": "hours",
            "field_b": "score",
        },
    ),
    Operation(
        "reconcile",
        "C",
        "Check paired columns `<field>_a` and `<field>_b` row by row; flag rows whose "
        "difference exceeds a ratio of the larger value.",
        tables.ReconcileArgs,
        tables.ReconcileResult,
        tables.reconcile_op,
        {
            "rows": [
                {"day": "mon", "cash_a": 1200.5, "cash_b": 1200.5},
                {"day": "tue", "cash_a": 950, "cash_b": 1000},
            ],
            "fields": ["cash"],
        },
    ),
    Operation(
        "solve",
        "D1",
        "Solve an equation or a system exactly (`x^2 - 5x + 6 = 0`; separate equations with `;`); "
        "returns every solution.",
        symbolic.SolveArgs,
        symbolic.SolveResult,
        symbolic.solve,
        {"equations": "x^2 - 5x + 6 = 0"},
        needs_worker=True,
    ),
    Operation(
        "simplify",
        "D1",
        "Simplify an expression exactly (`sin(x)^2 + cos(x)^2` gives `1`).",
        symbolic.ExpressionArgs,
        symbolic.ExpressionResult,
        symbolic.simplify,
        {"expression": "sin(x)^2 + cos(x)^2"},
        needs_worker=True,
    ),
    Operation(
        "expand",
        "D1",
        "Expand products and powers into a sum of terms (`(x + 1)^2` gives `x^2 + 2*x + 1`).",
        symbolic.ExpressionArgs,
        symbolic.ExpressionResult,
        symbolic.expand,
        {"expression": "(x + 1)^2"},
        needs_worker=True,
    ),
    Operation(
        "factor",
        "D1",
        "Factor an expression into a product (`x^2 - 1` gives `(x - 1)*(x + 1)`).",
        symbolic.ExpressionArgs,
        symbolic.ExpressionResult,
        symbolic.factor,
        {"expression": "x^2 - 1"},
        needs_worker=True,
    ),
    Operation(
        "differentiate",
        "D1",
        "The derivative of an expression by a variable, of any order.",
        symbolic.DifferentiateArgs,
        symbolic.ExpressionResult,
        symbolic.differentiate,
        {"expression": "x^2 * sin(x)"},
        needs_worker=True,
    ),
    Operation(
        "integrate",
        "D1",
        "An antiderivative, or the definite integral between `from` and `to`, exactly.",
        symbolic.IntegrateArgs,
        symbolic.ExpressionResult,
        symbolic.integrate,
        {"expression": "x^2", "from": 0, "to": 3},
        needs_worker=True,
    ),
    Operation(
        "substitute",
        "D1",
        "Replace variables by values or expressions and simplify the result exactly.",
        symbolic.SubstituteArgs,
        symbolic.ExpressionResult,
        symbolic.substitute,
        {"expression": "x^2 + y", "values": {"x": 3, "y": 2}},
        needs_worker=True,
    ),
    Operation(
        "npv",
        "D2",
        "Net present value at a rate in % per period; the first flow is at period 0 and not "
        "discounted (first_period 0, the default); for a spreadsheet's NPV(rate; flows) pass "
        "first_period 1.",
        finance.NpvArgs,
        ValueResult,
        finance.npv_op,
        {"rate": 10, "cashflows": [-1000, 500, 400, 300]},
    ),
    Operation(
        "irr",
        "D2",
        "Internal rate of return in % per period of the flows (not annualised); refuses when "
        "there is none or more than one.",
        finance.IrrArgs,
        ValueResult,
        finance.irr_op,
        {"cashflows": [-1000, 300, 400, 500]},
        human=finance.percent_lines,
    ),
    Operation(
        "loan-schedule",
        "D2",
        "Loan repayment schedule (annuity or differentiated), payments at period end: payment, "
        "a row per period, totals; ends at exactly 0.",
        finance.LoanScheduleArgs,
        finance.LoanScheduleResult,
        finance.loan_schedule_op,
        {"principal": 1000, "rate": 12, "periods": 12},
        human=finance.loan_schedule_lines,
    ),
    Operation(
        "future-value",
        "D2",
        "Future value of an amount plus optional payments; convention is plain (default) or "
        "cashflow (spreadsheet signs), payment_at is end (default) or begin of the period.",
        finance.FutureValueArgs,
        ValueResult,
        finance.future_value_op,
        {"present": 1000, "rate": 5, "periods": 3},
    ),
    Operation(
        "present-value",
        "D2",
        "Present value of an amount plus optional payments; convention is plain (default) or "
        "cashflow (spreadsheet signs), payment_at is end (default) or begin of the period.",
        finance.PresentValueArgs,
        ValueResult,
        finance.present_value_op,
        {"future": 1157.625, "rate": 5, "periods": 3},
    ),
    Operation(
        "cagr",
        "D2",
        "Compound annual growth rate in % from a start value to an end value over periods.",
        finance.CagrArgs,
        ValueResult,
        finance.cagr_op,
        {"start": 100, "end": 121, "periods": 2},
        human=finance.percent_lines,
    ),
    Operation(
        "simple-interest",
        "D2",
        "Simple (not compounded) interest and the total: principal x rate % x periods.",
        finance.SimpleInterestArgs,
        finance.SimpleInterestResult,
        finance.simple_interest_op,
        {"principal": 1000, "rate": 12, "periods": 1.5},
        human=finance.simple_interest_lines,
    ),
    Operation(
        "convert",
        "D3",
        "Convert a value between units exactly (bbl, t, m3, kWh, °C, ...); density or exchange "
        "rate go in factors; a currency is an active ISO 4217 code (KZT, USD), any other "
        "three-capital code is refused.",
        units.ConvertArgs,
        units.ConvertResult,
        units.convert_op,
        {"value": 1000, "from": "bbl", "to": "t", "factors": {"density": "0.85 t/m3"}},
        pinned=True,
        human_args=units.convert_lines,
    ),
    Operation(
        "calculate-units",
        "D3",
        "Evaluate numbers with units (`120 t + 500 kg`) exactly; refuses incompatible "
        "dimensions; a currency is an active ISO 4217 code (KZT, USD), any other "
        "three-capital code is refused.",
        units.CalculateUnitsArgs,
        units.CalculateUnitsResult,
        units.calculate_units_op,
        {"expression": "120 t + 500 kg"},
        human=units.calculate_units_lines,
    ),
    Operation(
        "health",
        "H",
        "Report the tool's version, library versions and a self-test.",
        CommonArgs,
        HealthResult,
        health,
        {},
        pinned=True,
        needs_worker=True,
    ),
)

OPERATION: Mapping[str, Operation] = {op.name: op for op in OPERATIONS}
