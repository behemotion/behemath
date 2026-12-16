# behemath M4 (finance + units) Implementation Plan

> **For agentic workers:** use skill `executing-plans` (subagent mode recommended, or inline mode) to implement this plan task by task — or, when continuing in a fresh session, first use `handoff` with target `self` to write a resume document, then resume with `act` on it. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the seven finance verbs of spec § 6 D2 (`npv`, `irr`, `loan-schedule`, `future-value`, `present-value`, `cagr`, `simple-interest`) and the two unit verbs of § 6 D3 (`convert`, pinned, and `calculate-units`) on both surfaces, exact wherever the mathematics is exact, flagged and right to 50 significant digits where it is not, and never a guessed answer.

**Architecture:** three pure kernel modules — `kernel/finance.py` (time value of money and the loan schedule, all in `Fraction`), `kernel/irr.py` (Descartes' rule, exact root isolation over the integers, certified decimal refinement), `kernel/units.py` with its data table `kernel/unit_table.py` (exact factors by definition, affine temperatures, bridge factors, a small quantity-expression parser) — and two thin pydantic operation modules `operations/finance.py` and `operations/units.py` registered in `catalogue.py`. Everything runs in-process: nothing here touches SymPy or the worker.

**Tech Stack:** Python 3.12 `fractions.Fraction`, `decimal` (own `Context` objects only, never the global context), pydantic 2, pytest. No new dependency.

**Spec:** `docs/specs/2026-12-14-behemath-design.md` §§ 5, 6 D2, 6 D3, 7, 8.1, 9, 10, 12, 13 — executors read it. Builds on `docs/plans/2026-12-14-m1-skeleton-arithmetic.md` and `docs/plans/2026-12-14-m5-symbolic.md`; every interface they define exists. The tree is being extended concurrently by M2 (checker) and M3 (tables): every edit to a shared file in this plan is written relative to an anchor ("directly after …"), never as a whole-file replacement.

## Global Constraints

- Python ≥ 3.12; package name `behemath`; version stays `0.1.0` (later bumps are patch only).
- Dependencies: `beheaxi>=0.2.3,<0.3`, `pydantic>=2.8,<3`, `sympy`; extra `mcp`: `fastmcp>=4.1.2,<5`. No pandas, NumPy or pint. Spec § 6 D3 and § 10 say behemath ships **its own unit table, not pint**: this milestone adds no dependency.
- No binary floats anywhere in a computation. Values are `fractions.Fraction`; operations that leave the rationals (an irrational CAGR, an IRR) run in `decimal` and return 50 correct significant digits, flagged `exact: false`.
- The kernel does no I/O and imports neither surface; `import-linter` enforces it. Kernel code imports no `os`, `pathlib`, `time`, `subprocess`, `float` arithmetic.
- SymPy is not imported by any module of this milestone (they are added to the "sympy only in the worker" contract) and none of these operations sets `needs_worker`.
- `decimal` is used only through explicit `Context` objects (`ctx.add`, `ctx.multiply`, `ctx.abs`, `ctx.minus`, …). Python operators on `Decimal` (`+ - * abs() unary -`) round with the *global* context and are forbidden in these modules; constructors `Decimal(int)`, `Decimal(str)` and `Fraction(Decimal)` are exact and allowed.
- Every computed number in a result is a canonical string: digits, `.` as decimal mark, leading `-`, no grouping, no exponent. Default `places` is 6 for a headline value; loan money is rounded to `places`, default **2** (spec § 6 D2); rounding mode `half_up` (default) or `half_even`.
- When a token could mean two things, refuse with `invalid_input` and a hint that says how to write it (§ 5.2.1): `cal`, `ton`, `hp`, `oz`, `Btu`, `year`, `month`, `W/m2·K`.
- Error codes and CLI exits: `invalid_input` 11, `math_error` 12 (division by zero, IRR without a sign change, incompatible units, a missing bridge factor, no convergence), `limit_exceeded` 13; schema problems are usage errors (exit 2).
- Limits (defaults, `kernel/limits.py`): expression length 2 000 characters; exponent magnitude 10 000; digits in any intermediate value 100 000; rows per call 50 000; output 2 000 000 characters; nesting depth 200; at most 200 trace steps. Here: cash flows ≤ `min(max_rows, max_exponent + 1)` = 10 001; loan periods ≤ `min(max_rows, max_exponent)` = 10 000; `irr` with two or more sign changes ≤ 61 flows; every power is checked against `max_exponent` and `max_digits` **before** it is computed.
- `convert` is a **pinned** verb (§ 6): the pin list becomes `calculate`, `aggregate`, (`check` if M2 has landed), `convert`, `health`.
- MCP tool name is `behemath_<verb>` with hyphens as underscores; the wire names `from` (convert) is a Python keyword and is aliased in the model (`from_: str = Field(alias="from")`), exactly as `IntegrateArgs` does.
- All numbers in tests and examples are invented; nothing is copied from an earlier in-house implementation or any real company.
- Commits: none by the executor. Each task ends with "Leave the work uncommitted and report; the controller records it." (a hook blocks git writes).

## Review Focus

- **A loan whose rounded payment cannot amortise smoothly**: 1 000 at 12 % over 360 months rounds the payment 10.2861… up to 10.29, which repays the loan in 359 periods. The schedule must end at exactly 0, never go negative, and say so (`periods_paid: 359` and a `note`) instead of printing a 360th row with a negative payment. (Task 2 `test_rounded_payment_can_repay_early_and_says_so`, Task 4 `test_loan_schedule_ru_differentiated_and_early_payoff`)
- **IRR with several sign changes**: `[-100, 230, -132]` has two IRRs (10 % and 20 %). The answer must be a `math_error` that names both, never one of them picked silently; a repeated root (`[1, -2, 1]`) is one rate; three sign changes with one real rate (`[-1000, 800, -10, 400]`) is answered. (Task 3)
- **Float and locale input for money**: `cashflows: ["-1 000", "500,5", "500,5"]` in `ru` and `future: 1157.625` arriving as an MCP float must give exact results (`"1"`, `"1000"`). (Task 4, `test_parity.py`)
- **Kelvin versus the scale word `k`**: in `calculate-units`, `5 K` is five kelvin while `5 k` is five thousand; `20 °C + 5 K` is refused (offset scales do not do arithmetic) and `300 K - 10 K` to `°C` is 16.85. (Task 5 `test_calculate_units_ru_and_to`, `test_calculate_units_refusals`)
- **A conversion that needs a bridge**: `m3 → t` without a density and `USD → KZT` without a rate are `math_error`s that name the missing factor and show how to pass it; with `{"density": "0.85 t/m3"}` 1 000 bbl is exactly 135.1392006888 t. (Task 5, Task 6)

---

## Decisions

Builder calls the spec leaves open (§ 13), one line of reasoning each:

1. **Timing: payments at the end of each period** (ordinary annuity) for `future-value`, `present-value` and `loan-schedule`; no "due" option — the spec names none, and end-of-period is the common default.
2. **`npv` does not discount period 0** (`CF_0 + CF_1/(1+r) + …`): spec § 6 D2 says "period 0 first", so the first flow is at time 0 (unlike spreadsheet `NPV`).
3. **No sign convention**: `present`, `future` and `payment` are amounts that add up; FV of 1 000 and payments of 100 is 1 472.875, not negative.
4. **Loan rate per period = annual rate / 100 / `per_year`** (nominal rate, the bank convention), exact.
5. **Loan rounding**: the regular payment (annuity) or principal part (differentiated) is rounded once to `places` with the call's rounding mode; each period's interest = balance × rate, rounded; the last row pays the whole remaining balance plus its interest, so the balance ends at exactly 0. If the rounded figures would repay the loan earlier, that row repays the rest and the schedule stops: `periods_paid` < `periods` and a `note` say so (never a negative row).
6. **Loan input is refused, not rounded**: a principal with more decimals than the money places, a negative rate, a zero principal are `invalid_input`.
7. **`loan-schedule` has no top-level `value`**: its headline is `payment` (the regular payment, or the first payment for differentiated), so spec § 12's "last step equals the value" does not apply and the trace can end at the final balance 0.
8. **`simple-interest`'s `value` is the total** and `interest` is a second headline, like `percent-apply` (value + delta): the trace then ends at the value.
9. **Periods**: integer for `future-value`, `present-value`, `loan-schedule` (discrete compounding); any positive number for `cagr` and `simple-interest`.
10. **Rates must be above −100 %** for `npv`, `future-value`, `present-value` (`1 + r` must be positive); −100 % or less is a `math_error`.
11. **IRR method**: Descartes' rule → none (error), one (bracket between powers of two, then refine), or several (exact Vincent–Collins–Akritas isolation over the integers, ≤ 61 flows); refinement is Newton with bisection fallback on a certified decimal sign (120 working digits, a rigorous rounding bound; short polynomials fall back to exact signs), to a bracket of 1e-56 × |r|, at most 400 evaluations; then a rational candidate with denominator ≤ 10¹² is tested exactly so rational IRRs are `exact: true`. Several rates or none → `math_error` naming them; unresolvable closeness → `math_error` "no convergence".
12. **IRR is in % per period** of the flows (no annualisation): the spec says "in %" and the flows' period is the caller's.
13. **`cagr` exactness**: `ratio^(1/periods)` is exact when the root is rational (`(121/100)^(1/2)` = 1.1 → 10 % exact), otherwise computed by `exp(ln(ratio)/periods) − 1` with 90 + (digits lost to cancellation) working digits and flagged inexact.
14. **Units are exact by definition only**: every factor in the table is a legal definition (inch 0.0254 m, pound 0.45359237 kg, US gallon 231 in³, barrel 42 US gal, standard gravity 9.80665, …). Units whose size is convention-dependent are refused with the spellings to use (`cal` → `cal_th`/`cal_IT`, `ton`, `hp`, `oz`, `Btu`, `year`, `month`); `gal` is the US gallon because spec § 6 D3 lists it among oil units.
15. **Currency codes**: three capital Latin letters that are no unit name are a currency (`USD`), each its own dimension; same-currency arithmetic works, any conversion across currencies or dimensions needs a bridge in `factors` (`convert`) or a rate quantity in the expression (`calculate-units`: `100 USD × 510 KZT/USD`). See the ambiguity note below.
16. **Bridges**: the fewest factors, each used once forwards or inverted, whose dimensions turn `from` into `to`; two different fits → `invalid_input`; the result lists `factors_used`.
17. **Temperatures**: °C and °F convert affinely (K = (value + offset) × factor) and stand alone only; in compound units (`°C/h`) and in any `calculate-units` arithmetic they are refused (hint: use K; a difference of 10 °C is 10 K). K is absolute and does arithmetic.
18. **Unit grammar**: a unit is written directly after its number (one optional blank), with no blank inside (`t/m3`, `kW·h`, `m^2`, `м²`); `·` after `/` is ambiguous and refused; unit exponents are whole numbers 1…12 (or their negatives). In `calculate-units`, `K` after a number is kelvin, not the scale word `k` (M1's `calculate` keeps reading `5 K` as 5 000).
19. **`calculate-units` result unit**: `to`; else the first operand's unit when the dimension matches; else a unit among the result's terms of that dimension (`1000 bbl × 0.85 t/m3` → `t`); else the product of the terms (`km/h`, `kW·h`); a pure number has no unit. Terms of one dimension merge into the left one (`2 m × 300 cm` = 6 m2). No functions, no variables, whole-number powers only.
20. **`formatted` carries the unit** for D3 (`"135,1392006888 t"`); `value` stays the bare number and `unit` is its own field.

---

## File structure

| File | Responsibility |
|---|---|
| `src/behemath/kernel/expr/evaluate.py` (modify) | add public `rational_root` next to `_iroot` |
| `src/behemath/kernel/finance.py` | npv, future/present value, cagr, simple interest, loan schedule |
| `src/behemath/kernel/irr.py` | the IRR |
| `src/behemath/kernel/unit_table.py` | the unit table as data |
| `src/behemath/kernel/units.py` | unit strings, convert with bridges, calculate-units |
| `src/behemath/operations/finance.py` | models and handlers of the seven D2 verbs |
| `src/behemath/operations/units.py` | models and handlers of the two D3 verbs |
| modify: `catalogue.py`, `operations/health.py`, `pyproject.toml`, `tests/test_run.py`, `tests/test_cli.py`, `tests/test_health.py`, `tests/test_operations_symbolic.py` | wiring (relative edits) |
| `tests/kernel/test_finance.py`, `tests/kernel/test_loan_schedule.py`, `tests/kernel/test_irr.py`, `tests/kernel/test_units.py`, `tests/test_operations_finance.py`, `tests/test_operations_units.py` | new tests |

`tests/test_parity.py` and `tests/test_mcp.py` iterate the catalogue: the nine new operations are covered by them without edits once their catalogue `example`s are valid.

---

### Task 1: Finance kernel — npv, future value, present value, cagr, simple interest

**Files:**
- Modify: `src/behemath/kernel/expr/evaluate.py` (add `rational_root` directly after the function `_iroot`)
- Create: `src/behemath/kernel/finance.py`
- Test: `tests/kernel/test_finance.py`

**Interfaces:**
- Consumes: `Num`, `Trace`, `Limits`, `InvalidInput`, `MathError`, `LimitExceeded`, `check_size` and `_iroot` (`kernel/expr/evaluate.py`).
- Produces:
  - `behemath.kernel.expr.evaluate.rational_root(value: Fraction, k: int) -> Fraction | None` — the exact k-th root of `value >= 0` when rational.
  - `behemath.kernel.finance`: `guard_power(base: Fraction, n: int, limits: Limits) -> None`; `per_period(rate: Num, trace) -> Num` (rate/100); `growth_factor(rate: Num, trace) -> tuple[Num, Num]` (r, 1 + r; `MathError` when 1 + r ≤ 0); `npv(rate: Num, flows: Sequence[Num], limits, trace) -> Num`; `future_value(present: Num, rate: Num, periods: int, payment: Num | None, limits, trace) -> Num`; `present_value(future: Num, rate: Num, periods: int, payment: Num | None, limits, trace) -> Num`; `cagr(start: Num, end: Num, periods: Num, limits, trace) -> Num` (in %); `simple_interest(principal: Num, rate: Num, periods: Num, trace) -> tuple[Num, Num]` (interest, total). `trace` is `Trace | None` everywhere.

**Formulas (exact unless stated):**
- `r = rate / 100`, `g = 1 + r`, refused when `g ≤ 0`.
- NPV = Σₜ CFₜ / gᵗ, t = 0…n. Computed over the integers: with g = p/q and D the lcm of the flows' denominators, `acc = Σ (CFₜ·D) qᵗ pⁿ⁻ᵗ` by Horner (`acc = acc·p + aₜ·qᵗ`), result `acc / (D·pⁿ)`: 10 001 flows in ~30 ms where summing `Fraction`s takes 4 s. Each flow's present value `aₜqᵗ / (D pᵗ)` is computed for the trace inside the same loop, only while the trace has room.
- FV = PV·gⁿ + PMT·(gⁿ − 1)/r; r = 0: PV + PMT·n.
- PV = FV/gⁿ + PMT·(1 − g⁻ⁿ)/r; r = 0: FV + PMT·n.
- CAGR = (ratio^(1/periods) − 1) × 100 with ratio = end/start; start > 0, end ≥ 0, periods > 0. periods = p/q ⇒ ratio^(q/p) = p-th root of ratio^q: exact via `rational_root` when it exists (guarded by `guard_power`), else `exp(ln(ratio)·q/p) − 1` in `decimal` at `80 + 10 + lost` digits, `lost` = zeros after the point in `ratio − 1` and in the exponent, + 2, inexact.
- Simple interest = principal × r × periods; total = principal + interest; periods ≥ 0.
- `guard_power(base, n)`: `n > max_exponent` → `LimitExceeded("too many periods")`; `max(bits of num, den) × n × 100 > max_digits × 333` → `LimitExceeded("a value has too many digits")` — the evaluator's rule, applied before the power is computed.

**Trace vocabulary (one step per operation, evaluation order):** `divide` (rate/100), `add` (1 + r), `power`, `discount` (per flow: inputs [flow, gᵗ], result its present value), `sum`, `multiply`, `subtract`, `root` (cagr, note "ratio ^ (1 / periods)").

- [ ] **Step 1: Write the failing tests** — `tests/kernel/test_finance.py`:

```python
import decimal
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import rational_root
from behemath.kernel.finance import (
    cagr,
    future_value,
    guard_power,
    npv,
    present_value,
    simple_interest,
)
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, round_places
from behemath.kernel.trace import Trace

L = Limits()


def n(x: int | str) -> Num:
    return Num(F(x))


def test_rational_root() -> None:
    assert rational_root(F(121, 100), 2) == F(11, 10)
    assert rational_root(F(27, 64), 3) == F(3, 4)
    assert rational_root(F(2), 3) is None
    assert rational_root(F(0), 5) == 0


def test_npv_is_exact() -> None:
    # -1000 + 500/1.1 + 400/1.1^2 + 300/1.1^3 = 14000/1331 = 10.5184072126...
    assert npv(n(10), [n(-1000), n(500), n(400), n(300)], L, None) == Num(F(14000, 1331))
    assert npv(n(10), [n(-100), n(110)], L, None) == n(0)
    assert npv(n(0), [n(-100), n(30), n(80)], L, None) == n(10)
    assert npv(n(10), [n(250)], L, None) == n(250)  # period 0 is not discounted


def test_npv_trace_discounts_each_flow_then_sums() -> None:
    trace = Trace()
    npv(n(10), [n(-1000), n(500), n(400), n(300)], L, trace)
    assert [s.op for s in trace.steps] == [
        "divide",
        "add",
        "discount",
        "discount",
        "discount",
        "discount",
        "sum",
    ]
    assert trace.steps[3].result == Num(F(5000, 11))
    assert trace.steps[-1].result == Num(F(14000, 1331))


@pytest.mark.parametrize("rate", ["-100", "-250"])
def test_npv_rate_at_or_below_minus_100(rate: str) -> None:
    with pytest.raises(MathError, match="-100%"):
        npv(n(rate), [n(-1), n(2)], L, None)


def test_npv_limits_and_speed() -> None:
    flows = [n(-1_000_000)] + [n("12345.6")] * 10_000
    started = time.monotonic()
    value = npv(n(12), flows, L, None)
    assert time.monotonic() - started < 2.0
    # the annuity formula agrees exactly: -1e6 + 12345.6 * (1 - 1.12^-10000) / 0.12
    assert value.value == -1_000_000 + F("12345.6") * (1 - F(100, 112) ** 10_000) / F("0.12")
    with pytest.raises(LimitExceeded, match="too many cash flows"):
        npv(n(1), [n(1)] * 10_002, L, None)
    with pytest.raises(LimitExceeded, match="digits"):
        npv(n("12.3456789"), [n(1)] * 10_001, Limits(max_digits=1000), None)


def test_future_value() -> None:
    assert future_value(n(1000), n(5), 3, None, L, None) == Num(F("1157.625"))
    # + 100 * (1.05^3 - 1) / 0.05 = 315.25
    assert future_value(n(1000), n(5), 3, n(100), L, None) == Num(F("1472.875"))
    assert future_value(n(1000), n(0), 3, n(100), L, None) == n(1300)
    assert future_value(n(1000), n(5), 0, n(100), L, None) == n(1000)


def test_present_value() -> None:
    assert present_value(n("1157.625"), n(5), 3, None, L, None) == n(1000)
    # 100 * (1 - 1.05^-3) / 0.05 = 2522000/9261 = 272.3248029...
    assert present_value(n(0), n(5), 3, n(100), L, None) == Num(F(2_522_000, 9261))
    # 1000/1.21 + 50 * (1 - 1/1.21)/0.1 = 110500/121 = 913.2231404...
    assert present_value(n(1000), n(10), 2, n(50), L, None) == Num(F(110_500, 121))
    assert present_value(n(500), n(0), 4, n(25), L, None) == n(600)


def test_fv_and_pv_traces() -> None:
    trace = Trace()
    future_value(n(1000), n(5), 3, n(100), L, trace)
    assert [s.op for s in trace.steps] == [
        "divide",
        "add",
        "power",
        "multiply",
        "subtract",
        "divide",
        "multiply",
        "add",
    ]
    trace = Trace()
    present_value(n(1000), n(10), 2, n(50), L, trace)
    assert [s.op for s in trace.steps] == [
        "divide",
        "add",
        "power",
        "divide",
        "divide",
        "subtract",
        "divide",
        "multiply",
        "add",
    ]


def test_power_guards() -> None:
    with pytest.raises(LimitExceeded, match="too many periods"):
        future_value(n(1), n(5), 10_001, None, L, None)
    with pytest.raises(LimitExceeded, match="digits"):
        guard_power(F("1.12345678901234567"), 10_000, L)
    started = time.monotonic()
    with pytest.raises(LimitExceeded):
        present_value(n(1), n("7.77777777777777777"), 10_000, n(1), L, None)
    assert time.monotonic() - started < 0.5


def test_cagr_exact_roots() -> None:
    assert cagr(n(100), n(121), n(2), L, None) == n(10)
    assert cagr(n(64), n(27), n(3), L, None) == n(-25)
    assert cagr(n(100), n(0), n(3), L, None) == n(-100)
    assert cagr(n(100), n(100), n(7), L, None) == n(0)
    assert cagr(n(100), n(1000), n("0.5"), L, None) == n(9900)  # 10^2 - 1


def test_cagr_inexact_to_50_digits() -> None:
    got = cagr(n(100), n(200), n(3), L, None)  # 2^(1/3) - 1
    assert not got.exact
    assert round_places(got.value, 45, "half_up") == F(
        "25.992104989487316476721060727822835057025146470"
    )
    got = cagr(n(100), n(150), n("2.5"), L, None)  # 1.5^0.4 - 1
    assert round_places(got.value, 45, "half_up") == F(
        "17.607902252467357258497781394178525671402667224"
    )


def test_cagr_near_zero_keeps_its_digits() -> None:
    # (1 + 1e-30)^(1/2) - 1 = 5e-31 - 1.25e-61 + ...: 50 right digits need 80 working digits
    got = cagr(n(1), Num(1 + F(1, 10**30)), n(2), L, None)
    assert abs(got.value - (F(5, 10**31) - F(125, 10**63)) * 100) < F(1, 10**85)


def test_cagr_ignores_a_hostile_decimal_context() -> None:
    with decimal.localcontext() as ctx:
        ctx.prec = 5
        got = cagr(n(100), n(200), n(3), L, None)
    assert round_places(got.value, 20, "half_up") == F("25.99210498948731647672")


def test_cagr_refusals() -> None:
    with pytest.raises(MathError, match="start value above 0"):
        cagr(n(0), n(5), n(2), L, None)
    with pytest.raises(MathError, match="end value of 0 or more"):
        cagr(n(5), n(-5), n(2), L, None)
    with pytest.raises(InvalidInput, match="periods"):
        cagr(n(5), n(6), n(0), L, None)
    with pytest.raises(LimitExceeded):
        cagr(n(1), n(10**10), Num(F(1, 10**6)), L, None)  # (10^10)^(10^6)


def test_cagr_trace() -> None:
    trace = Trace()
    cagr(n(100), n(121), n(2), L, trace)
    assert [s.op for s in trace.steps] == ["divide", "root", "subtract", "multiply"]
    assert trace.steps[-1].result == n(10)


def test_simple_interest() -> None:
    assert simple_interest(n(1000), n(12), n("1.5"), None) == (n(180), n(1180))
    assert simple_interest(n("2500.50"), n("3.5"), n(2), None) == (
        Num(F("175.035")),
        Num(F("2675.535")),
    )
    with pytest.raises(InvalidInput):
        simple_interest(n(1), n(1), n(-1), None)
    trace = Trace()
    simple_interest(n(1000), n(12), n("1.5"), trace)
    assert [s.op for s in trace.steps] == ["divide", "multiply", "multiply", "add"]
```

Expected values were computed independently with mpmath at 60 digits: NPV 10.518407212622088655146506386175807663…, FV 1472.875, PV 272.324802937047835007018680488068243… and 913.223140495867768595041322314049586…, CAGR 25.992104989487316476721060727822835057025146470150798… and 17.607902252467357258497781394178525671402667223698245….

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/kernel/test_finance.py`
Expected: FAIL — `ImportError: cannot import name 'rational_root'` (collection error).

- [ ] **Step 3: Implement**

In `src/behemath/kernel/expr/evaluate.py`, directly after the end of `def _iroot(...)`, add:

```python
def rational_root(value: Fraction, k: int) -> Fraction | None:
    """The exact `k`-th root (k >= 1) of `value >= 0` when it is rational, else None."""
    top = _iroot(value.numerator, k)
    if top is None:
        return None
    bottom = _iroot(value.denominator, k)
    return None if bottom is None else Fraction(top, bottom)
```

`src/behemath/kernel/finance.py` (Task 2 appends the loan schedule to this file):

```python
"""Area D2: the time value of money, exactly (spec 5.1, 6 D2, 7, 9).

Rates arrive in percent per period. Every result here is an exact rational except the compound
growth rate of `cagr` when the root is irrational; that one is computed in `decimal` with enough
working digits for 50 right ones and flagged inexact. Payments fall at the END of each period
(an ordinary annuity). No float is used.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Context, Decimal, DecimalException, Overflow, Underflow
from fractions import Fraction
from math import lcm

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import check_size, rational_root
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace

_ONE = Num(Fraction(1))
_HUNDRED = Num(Fraction(100))
_BITS_PER_100_DIGITS = 333  # 3.33 bits per decimal digit, rounded up (as the evaluator)
_EXP_RATIO = 231  # largest |exp| argument per 100 digits of the digit limit (ln 10 = 2.303)
_WORK_DIGITS = 80  # working digits of the inexact growth rate; 50 are shown

def _step(
    trace: Trace | None,
    op: str,
    inputs: Sequence[Num | str],
    result: Num | str,
    note: str | None = None,
) -> None:
    if trace is not None:
        trace.add(op, inputs, result, note)


def _too_many_digits(limits: Limits) -> LimitExceeded:
    return LimitExceeded(
        "a value has too many digits", hint=f"the limit is {limits.max_digits} digits"
    )


def guard_power(base: Fraction, n: int, limits: Limits) -> None:
    """Refuse base^n (n >= 0) before computing it when n or the digits would pass the limits."""
    if n > limits.max_exponent:
        raise LimitExceeded("too many periods", hint=f"the limit is {limits.max_exponent}")
    bits = max(base.numerator.bit_length(), base.denominator.bit_length())
    if bits * n * 100 > limits.max_digits * _BITS_PER_100_DIGITS:
        raise _too_many_digits(limits)


def per_period(rate: Num, trace: Trace | None) -> Num:
    """A rate in percent as a fraction: 12 -> 0.12."""
    result = Num(rate.value / 100, rate.exact)
    _step(trace, "divide", [rate, _HUNDRED], result)
    return result


def growth_factor(rate: Num, trace: Trace | None) -> tuple[Num, Num]:
    """(r, 1 + r) for a rate in percent; a rate of -100% or less has no discount factor."""
    r = per_period(rate, trace)
    g = Num(1 + r.value, r.exact)
    if g.value <= 0:
        raise MathError(
            "a rate of -100% or less has no growth or discount factor",
            hint="the rate must be above -100",
        )
    _step(trace, "add", [_ONE, r], g)
    return r, g


def _power(g: Num, n: int, limits: Limits, trace: Trace | None) -> Num:
    guard_power(g.value, n, limits)
    result = Num(g.value**n, g.exact)
    _step(trace, "power", [g, Num(Fraction(n))], result)
    return result


# --- npv ---------------------------------------------------------------------------------------


def npv(rate: Num, flows: Sequence[Num], limits: Limits, trace: Trace | None) -> Num:
    """sum CF_t / (1 + r)^t, t = 0 .. n: the flow of period 0 is not discounted."""
    cap = min(limits.max_rows, limits.max_exponent + 1)
    if len(flows) > cap:
        raise LimitExceeded("too many cash flows", hint=f"the limit is {cap}")
    _, g = growth_factor(rate, trace)
    n = len(flows) - 1
    guard_power(g.value, n, limits)
    p, q = g.value.numerator, g.value.denominator
    scale = lcm(*(f.value.denominator for f in flows))
    # sum a_t q^t p^(n-t) over the integers (Horner), divided once by scale * p^n at the end
    acc, q_t, p_t = 0, 1, 1
    present: list[Num] = []
    for flow in flows:
        a = flow.value.numerator * (scale // flow.value.denominator)
        acc = acc * p + a * q_t
        if trace is not None and len(trace.steps) < trace.MAX_STEPS:
            pv = Num(Fraction(a * q_t, scale * p_t), flow.exact and g.exact)
            trace.add("discount", [flow, Num(Fraction(p_t, q_t), g.exact)], pv)
            present.append(pv)
        q_t *= q
        if trace is not None:
            p_t *= p
    value = Fraction(acc, scale * p**n)
    check_size(value, limits)
    result = Num(value, g.exact and all(f.exact for f in flows))
    _step(trace, "sum", present, result)
    return result


# --- future value, present value ----------------------------------------------------------------


def _annuity_count(payment: Num, n: int, trace: Trace | None) -> Num:
    result = Num(payment.value * n, payment.exact)
    _step(trace, "multiply", [payment, Num(Fraction(n))], result)
    return result


def future_value(
    present: Num,
    rate: Num,
    periods: int,
    payment: Num | None,
    limits: Limits,
    trace: Trace | None,
) -> Num:
    """PV (1 + r)^n + PMT ((1 + r)^n - 1) / r; with r = 0: PV + PMT n."""
    r, g = growth_factor(rate, trace)
    big_g = _power(g, periods, limits, trace)
    grown = Num(present.value * big_g.value, present.exact and big_g.exact)
    _step(trace, "multiply", [present, big_g], grown)
    if payment is None:
        return grown
    if r.value == 0:
        paid = _annuity_count(payment, periods, trace)
    else:
        less = Num(big_g.value - 1, big_g.exact)
        _step(trace, "subtract", [big_g, _ONE], less)
        factor = Num(less.value / r.value, less.exact and r.exact)
        _step(trace, "divide", [less, r], factor)
        paid = Num(payment.value * factor.value, payment.exact and factor.exact)
        _step(trace, "multiply", [payment, factor], paid)
    total = Num(grown.value + paid.value, grown.exact and paid.exact)
    _step(trace, "add", [grown, paid], total)
    return total


def present_value(
    future: Num,
    rate: Num,
    periods: int,
    payment: Num | None,
    limits: Limits,
    trace: Trace | None,
) -> Num:
    """FV / (1 + r)^n + PMT (1 - (1 + r)^-n) / r; with r = 0: FV + PMT n."""
    r, g = growth_factor(rate, trace)
    big_g = _power(g, periods, limits, trace)
    discounted = Num(future.value / big_g.value, future.exact and big_g.exact)
    _step(trace, "divide", [future, big_g], discounted)
    if payment is None:
        return discounted
    if r.value == 0:
        paid = _annuity_count(payment, periods, trace)
    else:
        v = Num(1 / big_g.value, big_g.exact)
        _step(trace, "divide", [_ONE, big_g], v)
        less = Num(1 - v.value, v.exact)
        _step(trace, "subtract", [_ONE, v], less)
        factor = Num(less.value / r.value, less.exact and r.exact)
        _step(trace, "divide", [less, r], factor)
        paid = Num(payment.value * factor.value, payment.exact and factor.exact)
        _step(trace, "multiply", [payment, factor], paid)
    total = Num(discounted.value + paid.value, discounted.exact and paid.exact)
    _step(trace, "add", [discounted, paid], total)
    return total


# --- cagr --------------------------------------------------------------------------------------


def _digits_below_one(value: Fraction) -> int:
    """About how many zeros follow the decimal point of |value| < 1 (0 when |value| >= 1)."""
    if value == 0:
        return 0
    gap = value.denominator.bit_length() - abs(value.numerator).bit_length()
    return max(0, gap * 30103 // 100000 + 1)


def _context(digits: int) -> Context:
    ctx = Context(prec=digits, Emax=999_999_999, Emin=-999_999_999)
    for trap in (Overflow, Underflow):
        ctx.traps[trap] = True
    return ctx


def _inexact_growth(ratio: Fraction, exponent: Fraction, limits: Limits) -> Fraction:
    """ratio^exponent - 1 for ratio > 0, right to _WORK_DIGITS significant digits.

    Near ratio = 1 both ln and exp - 1 cancel digits, so the working precision grows by the
    number of zeros after the point in ratio - 1 and in the exponent."""
    lost = _digits_below_one(ratio - 1) + _digits_below_one(exponent) + 2
    ctx = _context(_WORK_DIGITS + 10 + lost)
    try:
        x = ctx.divide(Decimal(ratio.numerator), Decimal(ratio.denominator))
        z = ctx.multiply(
            ctx.ln(x), ctx.divide(Decimal(exponent.numerator), Decimal(exponent.denominator))
        )
        if ctx.multiply(ctx.abs(z), Decimal(100)) > limits.max_digits * _EXP_RATIO:
            raise _too_many_digits(limits)
        return Fraction(ctx.subtract(ctx.exp(z), Decimal(1)))
    except (Overflow, Underflow):
        raise _too_many_digits(limits) from None
    except DecimalException:
        raise MathError("the growth rate is not a finite number", hint="check the values") from None


def cagr(start: Num, end: Num, periods: Num, limits: Limits, trace: Trace | None) -> Num:
    """((end / start)^(1 / periods) - 1) x 100, in percent per period."""
    if periods.value <= 0:
        raise InvalidInput("`periods` must be above 0", hint="the number of periods of growth")
    if start.value <= 0:
        raise MathError(
            "a compound growth rate needs a start value above 0",
            hint="growth from 0 or from a negative value has no compound rate",
        )
    if end.value < 0:
        raise MathError(
            "a compound growth rate needs an end value of 0 or more",
            hint="a change of sign has no compound rate",
        )
    exact = start.exact and end.exact and periods.exact
    ratio = Num(end.value / start.value, exact)
    _step(trace, "divide", [end, start], ratio)
    exponent = 1 / periods.value  # ratio^(q/p) = (ratio^q)^(1/p) with periods = p/q
    root_index, power = exponent.denominator, exponent.numerator
    root: Num | None = None
    if ratio.value == 0:
        root = Num(Fraction(0), exact)
    elif power <= limits.max_exponent:
        guard_power(ratio.value, power, limits)
        found = rational_root(ratio.value**power, root_index)
        if found is not None:
            root = Num(found, exact)
    if root is None:
        root = Num(1 + _inexact_growth(ratio.value, exponent, limits), False)
    _step(trace, "root", [ratio, periods], root, note="ratio ^ (1 / periods)")
    growth = Num(root.value - 1, root.exact)
    _step(trace, "subtract", [root, _ONE], growth)
    result = Num(growth.value * 100, growth.exact)
    _step(trace, "multiply", [growth, _HUNDRED], result)
    return result


# --- simple interest ---------------------------------------------------------------------------


def simple_interest(
    principal: Num, rate: Num, periods: Num, trace: Trace | None
) -> tuple[Num, Num]:
    """(interest, total): interest = principal x rate / 100 x periods, no compounding."""
    if periods.value < 0:
        raise InvalidInput("`periods` must be 0 or more", hint="the number of periods")
    r = per_period(rate, trace)
    once = Num(principal.value * r.value, principal.exact and r.exact)
    _step(trace, "multiply", [principal, r], once)
    interest = Num(once.value * periods.value, once.exact and periods.exact)
    _step(trace, "multiply", [once, periods], interest)
    total = Num(principal.value + interest.value, principal.exact and interest.exact)
    _step(trace, "add", [principal, interest], total)
    return interest, total
```

- [ ] **Step 4: Run the tests and the checks**

Run: `uv run pytest tests/kernel/test_finance.py tests/kernel/test_evaluate.py && uv run ruff check src tests && uv run mypy`
Expected: all pass; ruff and mypy clean.

- [ ] **Step 5:** Leave the work uncommitted and report; the controller records it.

---

### Task 2: Loan schedule

**Files:**
- Modify: `src/behemath/kernel/finance.py` (imports; append the loan section)
- Test: `tests/kernel/test_loan_schedule.py`

**Interfaces:**
- Consumes: Task 1 (`per_period`, `_power`, `_step`, `guard_power`), `round_places`, `canonical`, `Rounding`.
- Produces (in `behemath.kernel.finance`): `LoanKind = Literal["annuity", "differentiated"]`; `@dataclass(frozen=True) LoanRow(period: int, payment: Fraction, interest: Fraction, principal: Fraction, balance: Fraction)`; `@dataclass(frozen=True) LoanSchedule(rate: Num, payment: Num, rows: list[LoanRow], total_payment: Fraction, total_interest: Fraction)` (`rate` is per period as a fraction, 0.01 for 12 %/12); `loan_schedule(principal: Num, rate: Num, periods: int, per_year: int, kind: LoanKind, places: int, rounding: Rounding, limits: Limits, trace: Trace | None) -> LoanSchedule`.

**Algorithm (money unit u = 10^-places):**
1. Refuse: principal ≤ 0, rate < 0, principal not a multiple of u (`invalid_input`); periods > `min(max_rows, max_exponent)` (`limit_exceeded`); `periods × (4·cell + 70) > max_output_chars` where `cell` = length of the canonical text of round(P·(1 + r)) + 2 — no cell can exceed P(1 + r) because every principal part is ≥ 0 (`limit_exceeded`).
2. r = rate / 100 / per_year (exact).
3. Annuity: exact payment A = P·r·gⁿ/(gⁿ − 1) (r = 0: P/n), regular payment Ā = round(A, places, rounding). Differentiated: regular principal part π̄ = round(P/n).
4. For k = 1…n: interestₖ = round(balance × r); principal partₖ = Ā − interestₖ (annuity) or π̄ (differentiated); **if k = n or the part ≥ balance**, part = balance (last row: payment = interest + balance, balance becomes exactly 0, loop stops); else balance −= part. Rounding is monotone and A ≥ P·r, so every part is ≥ 0 and the balance never rises.
5. Headline `payment`: annuity Ā with `exact = (Ā == A)`; differentiated the first payment with `exact` only when neither π̄ nor interest₁ was rounded. Totals: Σ payments, Σ interest (Σ principal parts = P exactly).

Trace: `divide` (rate/100), `divide` (/per_year), then annuity `power`, `multiply`, `multiply`, `subtract`, `divide` (or `divide` P/n), `round` (note "to N places"); per row `interest` (note "period k"), `principal`, `balance`. Long schedules exceed 200 steps and are cut (`steps_truncated`).

- [ ] **Step 1: Write the failing tests** — `tests/kernel/test_loan_schedule.py`:

```python
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.finance import loan_schedule
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace

L = Limits()


def n(x: int | str) -> Num:
    return Num(F(x))


def table(schedule) -> list[tuple[int, str, str, str, str]]:  # type: ignore[no-untyped-def]
    return [
        (r.period, str(F(r.payment)), str(r.interest), str(r.principal), str(r.balance))
        for r in schedule.rows
    ]


def money(rows: list[tuple[int, str, str, str, str]]) -> list[tuple[int, F, F, F, F]]:
    return [(p, F(a), F(b), F(c), F(d)) for p, a, b, c, d in rows]


def test_annuity_last_payment_absorbs_rounding() -> None:
    # exact payment 1000 * 0.01 / (1 - 1.01^-12) = 88.84878867834...; rounded 88.85
    s = loan_schedule(n(1000), n(12), 12, 12, "annuity", 2, "half_up", L, None)
    assert s.payment == Num(F("88.85"), False)
    assert s.rate == Num(F("0.01"))
    got = [(r.period, r.payment, r.interest, r.principal, r.balance) for r in s.rows]
    assert got == money(
        [
            (1, "88.85", "10.00", "78.85", "921.15"),
            (2, "88.85", "9.21", "79.64", "841.51"),
            (3, "88.85", "8.42", "80.43", "761.08"),
            (4, "88.85", "7.61", "81.24", "679.84"),
            (5, "88.85", "6.80", "82.05", "597.79"),
            (6, "88.85", "5.98", "82.87", "514.92"),
            (7, "88.85", "5.15", "83.70", "431.22"),
            (8, "88.85", "4.31", "84.54", "346.68"),
            (9, "88.85", "3.47", "85.38", "261.30"),
            (10, "88.85", "2.61", "86.24", "175.06"),
            (11, "88.85", "1.75", "87.10", "87.96"),
            (12, "88.84", "0.88", "87.96", "0"),
        ]
    )
    assert s.total_payment == F("1066.19") and s.total_interest == F("66.19")


def test_differentiated() -> None:
    s = loan_schedule(n(1200), n(12), 12, 12, "differentiated", 2, "half_up", L, None)
    assert s.payment == n(112)
    assert [(r.payment, r.interest, r.principal) for r in s.rows[:3]] == [
        (F(112), F(12), F(100)),
        (F(111), F(11), F(100)),
        (F(110), F(10), F(100)),
    ]
    assert (s.rows[-1].payment, s.rows[-1].balance) == (F(101), F(0))
    assert s.total_payment == F(1278) and s.total_interest == F(78)


def test_three_periods_and_zero_rate() -> None:
    s = loan_schedule(n(1000), n(12), 3, 12, "annuity", 2, "half_up", L, None)
    assert [(r.payment, r.balance) for r in s.rows] == [
        (F("340.02"), F("669.98")),
        (F("340.02"), F("336.66")),
        (F("340.03"), F(0)),
    ]
    s = loan_schedule(n(100), n(0), 3, 12, "annuity", 2, "half_up", L, None)
    assert [r.payment for r in s.rows] == [F("33.33"), F("33.33"), F("33.34")]
    assert s.total_interest == 0 and s.payment == Num(F("33.33"), False)


def test_rounded_payment_can_repay_early_and_says_so() -> None:
    # 1000 at 12% over 360 months: 10.2861... rounds to 10.29, which repays in 359 periods
    s = loan_schedule(n(1000), n(12), 360, 12, "annuity", 2, "half_up", L, None)
    assert len(s.rows) == 359
    assert (s.rows[-2].payment, s.rows[-2].balance) == (F("10.29"), F("7.05"))
    assert (s.rows[-1].payment, s.rows[-1].interest, s.rows[-1].balance) == (
        F("7.12"),
        F("0.07"),
        F(0),
    )


def test_every_schedule_ends_at_exactly_zero() -> None:
    for kind in ("annuity", "differentiated"):
        for principal, rate, periods in [
            ("999.99", "7.3", 37),
            ("15", "1", 1000),
            ("250000", "19.9", 240),
        ]:
            s = loan_schedule(n(principal), n(rate), periods, 12, kind, 2, "half_up", L, None)  # type: ignore[arg-type]
            assert s.rows[-1].balance == 0
            assert sum(r.principal for r in s.rows) == F(principal)
            assert all(r.principal >= 0 and r.balance >= 0 for r in s.rows)


def test_places_and_rounding_mode() -> None:
    s = loan_schedule(n(1000), n(12), 12, 12, "annuity", 4, "half_up", L, None)
    assert s.payment == Num(F("88.8488"), False)
    s = loan_schedule(n(1000), n(12), 12, 4, "annuity", 0, "half_even", L, None)
    assert s.rate == Num(F("0.03")) and s.payment.value.denominator == 1


def test_refusals() -> None:
    with pytest.raises(InvalidInput, match="more decimals"):
        loan_schedule(n("100.005"), n(5), 2, 12, "annuity", 2, "half_up", L, None)
    with pytest.raises(InvalidInput, match="rate"):
        loan_schedule(n(100), n(-1), 2, 12, "annuity", 2, "half_up", L, None)
    with pytest.raises(InvalidInput, match="principal"):
        loan_schedule(n(0), n(1), 2, 12, "annuity", 2, "half_up", L, None)
    with pytest.raises(LimitExceeded, match="too many periods"):
        loan_schedule(n(100), n(1), 10_001, 12, "annuity", 2, "half_up", L, None)
    with pytest.raises(LimitExceeded, match="too large"):
        loan_schedule(
            n(10), n(1), 100, 12, "annuity", 2, "half_up", Limits(max_output_chars=1000), None
        )


def test_largest_schedule_is_fast() -> None:
    started = time.monotonic()
    s = loan_schedule(n(1_000_000), n(7), 10_000, 12, "annuity", 2, "half_up", L, None)
    assert time.monotonic() - started < 2.0
    assert len(s.rows) == 10_000 and s.rows[-1].balance == 0


def test_trace() -> None:
    trace = Trace()
    loan_schedule(n(1000), n(12), 2, 12, "annuity", 2, "half_up", L, trace)
    assert [s.op for s in trace.steps] == [
        "divide",
        "divide",
        "power",
        "multiply",
        "multiply",
        "subtract",
        "divide",
        "round",
        "interest",
        "principal",
        "balance",
        "interest",
        "principal",
        "balance",
    ]
    assert trace.steps[-1].result == Num(F(0))
```

The 12-row table, the 3-row table and the early payoff at period 359 were cross-checked with an independent `Decimal.quantize(ROUND_HALF_UP)` simulation; the exact annuity payment 88.8487886783417073399878312278865… comes from mpmath.

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/kernel/test_loan_schedule.py`
Expected: FAIL — `ImportError: cannot import name 'loan_schedule'`.

- [ ] **Step 3: Implement**

In `src/behemath/kernel/finance.py`: add `from dataclasses import dataclass` directly after `from collections.abc import Sequence`; add `from typing import Literal` directly after `from math import lcm`; change `from behemath.kernel.numbers import Num` to `from behemath.kernel.numbers import Num, Rounding, canonical, round_places`; directly after the line `_WORK_DIGITS = 80 …` add a blank line and `LoanKind = Literal["annuity", "differentiated"]`. Then append at the end of the file:

```python
# --- loan schedule -----------------------------------------------------------------------------


@dataclass(frozen=True)
class LoanRow:
    period: int
    payment: Fraction
    interest: Fraction
    principal: Fraction
    balance: Fraction


@dataclass(frozen=True)
class LoanSchedule:
    rate: Num  # per period, as a fraction (0.01 for 12% a year paid monthly)
    payment: Num  # the regular payment (annuity) or the first payment (differentiated)
    rows: list[LoanRow]
    total_payment: Fraction
    total_interest: Fraction


def loan_schedule(
    principal: Num,
    rate: Num,
    periods: int,
    per_year: int,
    kind: LoanKind,
    places: int,
    rounding: Rounding,
    limits: Limits,
    trace: Trace | None,
) -> LoanSchedule:
    """A schedule with money rounded to `places`; the last payment takes the rounding residue.

    The rate per period is rate / 100 / per_year. Interest of a period is the balance times
    that rate, rounded. Annuity: a fixed rounded payment; differentiated: a fixed rounded
    principal part plus that period's interest. If the rounded figures would repay the loan
    before the last period, that period repays the rest and the schedule ends there."""
    unit = Fraction(1, 10**places)
    if principal.value <= 0:
        raise InvalidInput("`principal` must be above 0", hint="the amount borrowed")
    if rate.value < 0:
        raise InvalidInput("`rate` must be 0 or more", hint="the annual interest rate in %")
    if principal.value % unit:
        raise InvalidInput(
            f"`principal` has more decimals than the money places ({places})",
            hint=f"round the principal to {places} places or pass a larger places",
        )
    cap = min(limits.max_rows, limits.max_exponent)
    if periods > cap:
        raise LimitExceeded("too many periods", hint=f"the limit is {cap}")
    annual = per_period(rate, trace)
    r = Num(annual.value / per_year, annual.exact)
    _step(trace, "divide", [annual, Num(Fraction(per_year))], r)
    largest = principal.value * (1 + r.value)  # no cell can exceed P (1 + r)
    cell = len(canonical(round_places(largest, places, rounding))) + 2
    if periods * (4 * cell + 70) > limits.max_output_chars:
        raise LimitExceeded(
            "the schedule would be too large", hint="pass fewer periods or fewer places"
        )
    p = principal.value
    if kind == "annuity":
        if r.value == 0:
            exact_payment = Num(p / periods)
            _step(trace, "divide", [principal, Num(Fraction(periods))], exact_payment)
        else:
            big_g = _power(Num(1 + r.value), periods, limits, trace)
            interest_once = Num(p * r.value)
            _step(trace, "multiply", [principal, r], interest_once)
            top = Num(interest_once.value * big_g.value)
            _step(trace, "multiply", [interest_once, big_g], top)
            less = Num(big_g.value - 1)
            _step(trace, "subtract", [big_g, _ONE], less)
            exact_payment = Num(top.value / less.value)
            _step(trace, "divide", [top, less], exact_payment)
        regular = round_places(exact_payment.value, places, rounding)
        _step(trace, "round", [exact_payment], Num(regular), note=f"to {places} places")
    else:
        exact_part = Num(p / periods)
        _step(trace, "divide", [principal, Num(Fraction(periods))], exact_part)
        regular = round_places(exact_part.value, places, rounding)
        _step(trace, "round", [exact_part], Num(regular), note=f"to {places} places")
    rows: list[LoanRow] = []
    balance = p
    for period in range(1, periods + 1):
        interest = round_places(balance * r.value, places, rounding)
        _step(trace, "interest", [Num(balance), r], Num(interest), note=f"period {period}")
        part = regular - interest if kind == "annuity" else regular
        last = period == periods or part >= balance
        if last:
            part = balance
        payment = part + interest
        _step(trace, "principal", [Num(payment), Num(interest)], Num(part))
        balance -= part
        _step(trace, "balance", [Num(balance + part), Num(part)], Num(balance))
        rows.append(LoanRow(period, payment, interest, part, balance))
        if last:
            break
    if kind == "annuity":
        headline = Num(regular, regular == exact_payment.value)
    else:
        exact_first = regular == exact_part.value and rows[0].interest == p * r.value
        headline = Num(rows[0].payment, exact_first)
    total_payment = sum((row.payment for row in rows), Fraction(0))
    total_interest = sum((row.interest for row in rows), Fraction(0))
    return LoanSchedule(r, headline, rows, total_payment, total_interest)
```

- [ ] **Step 4: Run the tests and the checks**

Run: `uv run pytest tests/kernel/test_finance.py tests/kernel/test_loan_schedule.py && uv run ruff check src tests && uv run mypy`
Expected: all pass; ruff and mypy clean.

- [ ] **Step 5:** Leave the work uncommitted and report; the controller records it.

---

### Task 3: The internal rate of return

**Files:**
- Create: `src/behemath/kernel/irr.py`
- Test: `tests/kernel/test_irr.py`

**Interfaces:**
- Consumes: `Num`, `Trace`, `Limits`, `MathError`, `LimitExceeded`, `from_decimal` (evaluate.py: a `Decimal` rounded to 50 significant digits as a `Fraction`), `render`, `canonical`, `is_terminating`, `round_significant`.
- Produces (in `behemath.kernel.irr`): `sign_changes(flows: Sequence[Fraction]) -> int`; `irr(flows: Sequence[Num], limits: Limits, trace: Trace | None) -> Num` — the rate in % per period; constants `WORK_DIGITS = 120`, `REL_WIDTH = Decimal("1e-56")`, `MAX_REFINE = 400`, `MULTI_MAX_FLOWS = 61`, `MAX_NODES = 5000`, `MAX_DEPTH = 200`, `CANDIDATE_DENOMINATOR = 10**12`, `LIST_WIDTH = Decimal("1e-15")`, `LIST_MAX = 10`.

**Method.** With y = 1 + r, NPV(r)·yⁿ = g(y) = Σ CFₜ yⁿ⁻ᵗ, integer coefficients after scaling by the lcm of the denominators; IRRs are the roots y > 0 (r > −100 %). Zero flows at the end are a factor y (root y = 0, not an IRR) and are dropped; zero flows at the start lower the degree.
1. Too many flows (> `min(max_rows, max_exponent + 1)`) → `limit_exceeded`. All flows 0 → `math_error`. V = `sign_changes` = 0 → `math_error` "never change sign" (spec § 8.1).
2. **V = 1** (Descartes: exactly one root): g(1) = Σc exactly; 0 → IRR 0 exact. Else the root lies above 1 when sign g(1) = sign c₀ (g keeps c₀'s sign below the root), else below. Exponential then binary search over k for points 2^(±k) gives a bracket between consecutive powers of two; at most 2·(bits of the largest coefficient + 2) steps (the Cauchy bound).
3. **V ≥ 2**: flows > 61 → `limit_exceeded`. Exact isolation (`_vca`): bound 2^b > 1 + max|cᵢ|/|cₙ| (Cauchy), scale to (0, 1), for each interval count sign variations of (x+1)ⁿP(1/(x+1)) (a reversed Taylor shift): 0 → none, 1 → exactly one simple root, more → halve. A dyadic midpoint that is a root is recorded exactly and divided out (Gauss: integer quotient), and the isolation restarts; a repeated root is recorded once. At most 5 000 intervals (`limit_exceeded`) and 200 halvings (`math_error` "no convergence"). Exactly one root → answer; none → `math_error` "no internal rate of return"; several → `math_error` "not unique: there are N" whose hint lists them (≤ 10, "about" for refined ones, 10–13 significant digits until they differ), each refined only to 1e-15 × |r|.
4. **Refinement** (`_refine`) of a bracket with known end signs: evaluate g, g′ and Σ|cᵢ|yⁱ by Horner in a 120-digit `Context`; the sign is **certified** only when |g| > (4n + 8)·10⁻¹¹⁹·Σ|cᵢ|yⁱ (a doubled bound on Horner's rounding error), else exact for short polynomials (≤ 61 coefficients), else unknown. Newton's step is taken when it stays inside the bracket and at least halves the previous step, else bisect; stop when the step is ≤ 1e-56 × |y − 1| and a bracket y ∓ (1e-56/25)|y − 1| has certified opposite signs (`_certify`); an unknown sign means the noise floor is reached and the same certification is tried; failure → `math_error` "no convergence". At most 400 evaluations.
5. **Exactness**: the bracket midpoint's best rational approximation with denominator ≤ 10¹² is tested with exact integer arithmetic (`_exact_value`); a hit is returned `exact: true` (10 %, 100/7 %). Otherwise the midpoint rate is rounded to 50 significant digits (`from_decimal`) and flagged inexact; the bracket width 1e-56 × |r| guarantees those digits.

Trace: `sign_changes` (result the count, as text), `bracket` (V = 1) or `isolate` (V ≥ 2, result the count), one `newton`/`bisect` step per refinement (inputs the bracket in %, result the candidate in %), final `irr` with the rate.

- [ ] **Step 1: Write the failing tests** — `tests/kernel/test_irr.py`:

```python
import decimal
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import LimitExceeded, MathError
from behemath.kernel.irr import irr, sign_changes
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace

L = Limits()


def flows(*xs: int | str) -> list[Num]:
    return [Num(F(x)) for x in xs]


def poly_flows(roots: list[F]) -> list[Num]:
    """Cash flows whose IRRs are exactly the given y = 1 + r values."""
    coefficients = [F(1)]
    for root in roots:
        nxt = [F(0)] * (len(coefficients) + 1)
        for i, c in enumerate(coefficients):
            nxt[i] += c
            nxt[i + 1] -= c * root
        coefficients = nxt
    return [Num(c) for c in coefficients]


def test_sign_changes() -> None:
    assert sign_changes([F(-1), F(0), F(2), F(3), F(-1)]) == 2
    assert sign_changes([F(5), F(6)]) == 0


@pytest.mark.parametrize(
    ("cash", "rate"),
    [
        (("-100", "110"), F(10)),
        (("100", "-110"), F(10)),
        (("-100", "50"), F(-50)),
        (("-100", "100"), F(0)),
        (("-1", "1000"), F(99_900)),
        (("-700", "0", "800"), None),  # sqrt(8/7) - 1: irrational
        (("-1000", "0", "0", "1331"), F(10)),
        (("-7", "8"), F(100, 7)),  # 14.285714...% exactly
    ],
)
def test_one_sign_change(cash: tuple[str, ...], rate: F | None) -> None:
    got = irr(flows(*cash), L, None)
    if rate is None:
        assert not got.exact
    else:
        assert got == Num(rate)


def test_irrational_irr_has_50_right_digits() -> None:
    got = irr(flows(-1000, 300, 400, 500), L, None)
    assert not got.exact
    # mpmath at 80 digits: 8.896339469334993531776567968686894276082779102759860526...
    assert got.value == F("8.8963394693349935317765679686868942760827791027599")
    got = irr(flows(-100, 0, 0, 121), L, None)
    assert got.value == F("6.5602236766610712398717115279309157475854432245804")


def test_a_hostile_decimal_context_changes_nothing() -> None:
    with decimal.localcontext() as ctx:
        ctx.prec = 5
        got = irr(flows(-1000, 300, 400, 500), L, None)
    assert got.value == F("8.8963394693349935317765679686868942760827791027599")


def test_no_sign_change_is_a_math_error() -> None:
    with pytest.raises(MathError, match="never change sign"):
        irr(flows(5, 6), L, None)
    with pytest.raises(MathError, match="every cash flow is 0"):
        irr(flows(0, 0), L, None)


def test_several_rates_are_named_not_guessed() -> None:
    with pytest.raises(MathError, match="not unique: there are 2") as caught:
        irr(flows(-100, 230, -132), L, None)  # 10% and 20%
    assert caught.value.hint is not None and "10%, 20%" in caught.value.hint
    with pytest.raises(MathError, match="not unique") as caught:
        irr(poly_flows([F(11, 10), F(11, 10) + F(1, 10**30)]), L, None)
    assert caught.value.hint is not None and "about" in caught.value.hint


def test_several_sign_changes_with_one_rate() -> None:
    # three sign changes, one real rate (the other two roots are complex); mpmath at 60 digits:
    # 11.358310738826164886143977670166871437984913165840214886930...
    got = irr(flows(-1000, 800, -10, 400), L, None)
    assert got == Num(F("11.358310738826164886143977670166871437984913165840"), False)
    assert irr(flows(1, -2, 1), L, None) == Num(F(0))  # a repeated root is one rate


def test_several_sign_changes_without_a_rate() -> None:
    with pytest.raises(MathError, match="no internal rate of return"):
        irr([Num(F((-1) ** i * (1000 + 37 * i))) for i in range(61)], L, None)


def test_limits() -> None:
    with pytest.raises(LimitExceeded, match="separating several rates"):
        irr([Num(F((-1) ** i)) for i in range(62)], L, None)
    with pytest.raises(LimitExceeded, match="too many cash flows"):
        irr([Num(F(-1))] + [Num(F(1))] * 10_001, L, None)


def test_worst_cases_are_fast() -> None:
    started = time.monotonic()
    irr([Num(F(-1_000_000))] + [Num(F("12345.6"))] * 10_000, L, None)
    with pytest.raises(MathError):
        irr(poly_flows([F(1000 + k, 1000) for k in range(1, 61)]), L, None)  # 60 close roots
    irr([Num(F(-1))] + [Num(F(0))] * 9_999 + [Num(F(10) ** 2000)], L, None)
    assert time.monotonic() - started < 5.0


def test_trace_ends_with_the_rate() -> None:
    trace = Trace()
    got = irr(flows(-1000, 300, 400, 500), L, trace)
    ops = [s.op for s in trace.steps]
    assert ops[:2] == ["sign_changes", "bracket"] and ops[-1] == "irr"
    assert set(ops[2:-1]) <= {"newton", "bisect"} and len(ops) < 40
    assert trace.steps[-1].result == got
```

The 50-digit expectations come from mpmath `findroot`/`polyroots` at 60–80 digits: 8.89633946933499353177656796868689427608277910275986052…, 6.56022367666107123987171152793091574758544322458042587…, 11.3583107388261648861439776701668714379849131658402148869…, each rounded half-up at the 50th significant digit.

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/kernel/test_irr.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'behemath.kernel.irr'`.

- [ ] **Step 3: Implement** — `src/behemath/kernel/irr.py`:

```python
"""The internal rate of return, honestly (spec 5.1, 6 D2, 8.1).

The IRR is a rate r > -100% at which the net present value of the cash flows is 0. With
y = 1 + r and flows CF_0 ... CF_n, NPV(r) * y^n = g(y) = sum CF_t * y^(n - t): a polynomial
with integer coefficients once the flows are scaled to integers. Its roots y > 0 are the IRRs.

* Descartes' rule of signs: g has at most V roots y > 0, V = the number of sign changes in the
  flows. V = 0: no IRR (math_error). V = 1: exactly one.
* V >= 2: the roots are isolated exactly (Vincent-Collins-Akritas bisection over the integers).
  Exactly one root is the answer; none or several is a math_error that says what was found.
* A root is refined with a certified decimal evaluation (a sign counts only when |g| exceeds a
  rigorous bound on the rounding error), Newton with a bisection fallback, until the bracket is
  narrower than 1e-56 of |r|. Then a small rational candidate is tested exactly, so a rational
  IRR (10%, 100/7 %) comes back exact.

No float is used, the global decimal context is never touched, and every loop has a fixed bound.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Context, Decimal
from fractions import Fraction
from itertools import pairwise
from math import gcd, lcm

from behemath.kernel.errors import LimitExceeded, MathError
from behemath.kernel.expr.evaluate import from_decimal
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, canonical, is_terminating, render, round_significant
from behemath.kernel.trace import Trace

WORK_DIGITS = 120  # working precision of the refinement
REL_WIDTH = Decimal("1e-56")  # final bracket width, relative to |r|
MAX_REFINE = 400  # evaluations per root
MULTI_MAX_FLOWS = 61  # several sign changes: exact isolation up to this many flows
MAX_NODES = 5000  # isolation: intervals examined
MAX_DEPTH = 200  # isolation: halvings of the root bound
CANDIDATE_DENOMINATOR = 10**12  # rational candidates tried after refinement
LIST_WIDTH = Decimal("1e-15")  # refinement of rates that are only named in an error
LIST_MAX = 10  # rates named in an error
_HUNDRED = Fraction(100)


def _context() -> Context:
    return Context(prec=WORK_DIGITS, Emax=999_999_999, Emin=-999_999_999)


def _sign(x: int | Fraction | Decimal) -> int:
    return (x > 0) - (x < 0)


def sign_changes(flows: Sequence[Fraction]) -> int:
    """How often the nonzero flows change sign."""
    signs = [_sign(f) for f in flows if f != 0]
    return sum(1 for a, b in pairwise(signs) if a != b)


def _coefficients(flows: Sequence[Fraction]) -> list[int]:
    """Integer coefficients c_0..c_n of g (index = power of y), with no zero at either end."""
    scale = lcm(*(f.denominator for f in flows))
    ints = [int(f * scale) for f in flows]
    while ints and ints[-1] == 0:  # CF_n = 0 is a root y = 0, never an IRR
        ints.pop()
    while ints and ints[0] == 0:  # CF_0 = 0 only lowers the degree
        ints.pop(0)
    return ints[::-1]  # c_i = CF_(n - i)


def _exact_value(c: Sequence[int], y: Fraction) -> int:
    """q^n * g(p/q) as an integer: zero exactly when y is a root."""
    p, q = y.numerator, y.denominator
    n = len(c) - 1
    acc = c[n]
    qpow = 1
    for i in range(n - 1, -1, -1):
        qpow *= q
        acc = acc * p + c[i] * qpow
    return acc


def _rate(y: Fraction) -> Fraction:
    return (y - 1) * _HUNDRED


def _dyadic(value: Fraction) -> Decimal:
    """A rational whose denominator is a power of two, as an exact Decimal."""
    twos = value.denominator.bit_length() - 1
    assert value.denominator == 1 << twos
    return Decimal(f"{value.numerator * 5**twos}E-{twos}")


class _Poly:
    """g with its coefficients rounded to the working precision, for certified evaluation."""

    def __init__(self, c: Sequence[int]) -> None:
        self.ctx = _context()
        self.exact = list(c)
        self.small = len(c) <= MULTI_MAX_FLOWS
        self.digits = [self.ctx.create_decimal(x) for x in c]
        n = len(c) - 1
        # |computed - true| <= gamma_(2n+2) * sum |c_i| y^i; doubled for the rounding of the bound
        self.factor = self.ctx.multiply(Decimal(4 * n + 8), Decimal(f"1E{1 - WORK_DIGITS}"))

    def evaluate(self, y: Decimal) -> tuple[Decimal, Decimal, int | None]:
        """(g(y), g'(y), the sign of g(y)): the sign is certified from the decimal value when it
        exceeds the rounding bound, else computed exactly for a short polynomial, else None."""
        mul, add = self.ctx.multiply, self.ctx.add
        top = self.digits[-1]
        g, d, s = top, Decimal(0), self.ctx.abs(top)
        for coefficient in reversed(self.digits[:-1]):
            d = add(mul(d, y), g)
            g = add(mul(g, y), coefficient)
            s = add(mul(s, y), self.ctx.abs(coefficient))
        bound = mul(s, self.factor)
        if g > bound:
            return g, d, 1
        if g < self.ctx.minus(bound):
            return g, d, -1
        if self.small:  # a short polynomial is cheap to evaluate exactly
            return g, d, _sign(_exact_value(self.exact, Fraction(y)))
        return g, d, None

    def sign(self, y: Fraction) -> int | None:
        """The certified sign of g at a dyadic point."""
        return self.evaluate(_dyadic(y))[2]


def _no_convergence(near: Fraction) -> MathError:
    shown = render(Num(_rate(near), False), "en", None, "half_up", 6).value
    return MathError(
        "no convergence: the internal rate of return cannot be pinned down to 50 digits",
        hint=f"the cash flows are ill-conditioned near {shown}% (rates very close together "
        "or repeated); evaluate npv at nearby rates instead",
    )


def _refine(
    poly: _Poly,
    lo: Decimal,
    hi: Decimal,
    sign_lo: int,
    trace: Trace | None,
    width: Decimal = REL_WIDTH,
) -> tuple[Decimal, Decimal]:
    """Shrink [lo, hi] (g has the sign `sign_lo` at lo, the opposite at hi, one root inside)
    until hi - lo <= width * |r| for every r = y - 1 in it (1e-56 by default). Newton's step
    is taken when it stays inside and at least halves the step before it, else the bracket is
    bisected."""
    ctx = poly.ctx
    two = Decimal(2)
    x = ctx.divide(ctx.add(lo, hi), two)
    step_before = step = ctx.subtract(hi, lo)
    for _ in range(MAX_REFINE):
        g, d, s = poly.evaluate(x)
        if s == 0:  # x is the root itself
            return x, x
        if s is None:  # x is within the rounding noise of the root
            bracket = _certify(poly, x, lo, hi, sign_lo, width)
            if bracket is None:
                raise _no_convergence(Fraction(x))
            return bracket
        if s == sign_lo:
            lo = x
        else:
            hi = x
        newton = ctx.subtract(x, ctx.divide(g, d)) if d else lo
        halves = ctx.multiply(ctx.abs(ctx.subtract(newton, x)), two) <= ctx.abs(step_before)
        if lo < newton < hi and halves:
            step_before, step = step, ctx.subtract(newton, x)
            candidate, how = newton, "newton"
        else:
            candidate = ctx.divide(ctx.add(lo, hi), two)
            step_before, step = step, ctx.subtract(hi, lo)
            how = "bisect"
        if not lo < candidate < hi:  # the bracket is down to the working precision
            bracket = _certify(poly, candidate, lo, hi, sign_lo, width)
            if bracket is None:
                raise _no_convergence(Fraction(candidate))
            return bracket
        if trace is not None:
            trace.add(
                how,
                [Num(_rate(Fraction(lo)), False), Num(_rate(Fraction(hi)), False)],
                Num(_rate(Fraction(candidate)), False),
            )
        x = candidate
        tolerance = ctx.multiply(ctx.abs(ctx.subtract(x, Decimal(1))), width)
        if ctx.abs(step) <= tolerance:  # converged: certify a bracket around x
            bracket = _certify(poly, x, lo, hi, sign_lo, width)
            if bracket is not None:
                return bracket
    raise _no_convergence(Fraction(x))


def _certify(
    poly: _Poly, x: Decimal, lo: Decimal, hi: Decimal, sign_lo: int, width: Decimal
) -> tuple[Decimal, Decimal] | None:
    """A bracket of x -/+ width/25 * |r| whose ends have certified opposite signs, or None."""
    ctx = poly.ctx
    delta = ctx.multiply(ctx.abs(ctx.subtract(x, Decimal(1))), ctx.divide(width, Decimal(25)))
    left, right = max(lo, ctx.subtract(x, delta)), min(hi, ctx.add(x, delta))
    if not left < right:
        return None
    if _sign(ctx.subtract(left, 1)) * _sign(ctx.subtract(right, 1)) <= 0:
        return None
    for end, wanted in ((left, sign_lo), (right, -sign_lo)):
        if end in (lo, hi):
            continue
        got = poly.evaluate(end)[2]
        if got == 0:  # the end is the root itself
            return end, end
        if got != wanted:
            return None
    return left, right


def _answer(c: Sequence[int], poly: _Poly, lo: Decimal, hi: Decimal) -> Num:
    """The rate in % for a converged bracket: exact when a small rational root is in it."""
    ctx = poly.ctx
    low, high = Fraction(lo), Fraction(hi)
    if low == high:
        return Num(_rate(low), True)
    candidate = ((low + high) / 2).limit_denominator(CANDIDATE_DENOMINATOR)
    if low <= candidate <= high and _exact_value(c, candidate) == 0:
        return Num(_rate(candidate), True)
    middle = ctx.divide(ctx.add(lo, hi), Decimal(2))
    return Num(from_decimal(ctx.multiply(ctx.subtract(middle, 1), Decimal(100))), False)


def _single(c: list[int], trace: Trace | None) -> Num:
    """V = 1: the one root, bracketed between powers of two, then refined."""
    total = sum(c)
    if total == 0:
        return Num(Fraction(0), True)
    poly = _Poly(c)
    s1 = _sign(total)  # sign of g at y = 1
    direction = 1 if s1 == _sign(c[0]) else -1  # g keeps the sign of c_0 below the root
    bits = max(abs(x).bit_length() for x in c) + 2
    k_in, k, k_out = 0, 1, 0
    while not k_out:
        if k > 2 * bits:  # beyond the Cauchy bound: cannot happen for a polynomial
            raise _no_convergence(Fraction(2) ** (direction * k_in))
        s = poly.sign(Fraction(2) ** (direction * k))
        if s == -s1:
            k_out = k
        else:
            if s == s1:
                k_in = k
            k *= 2
    while k_out - k_in > 1:
        middle = (k_in + k_out) // 2
        s = poly.sign(Fraction(2) ** (direction * middle))
        if s is None:
            break
        if s == s1:
            k_in = middle
        else:
            k_out = middle
    inside, outside = Fraction(2) ** (direction * k_in), Fraction(2) ** (direction * k_out)
    lo, hi = min(inside, outside), max(inside, outside)
    sign_lo = s1 if lo == inside else -s1
    if trace is not None:
        trace.add("bracket", [Num(_rate(lo)), Num(_rate(hi))], str(1), note="one rate lies here")
    low, high = _refine(poly, _dyadic(lo), _dyadic(hi), sign_lo, trace)
    return _answer(c, poly, low, high)


def _taylor_shift(p: list[int]) -> list[int]:
    """Coefficients of p(x + 1)."""
    a = list(p)
    n = len(a) - 1
    for i in range(n):
        for k in range(n - 1, i - 1, -1):
            a[k] += a[k + 1]
    return a


def _variations(p: Sequence[int]) -> int:
    return sign_changes([Fraction(x) for x in p])


def _primitive(p: list[int]) -> list[int]:
    content = 0
    for x in p:
        content = gcd(content, x)
    return [x // content for x in p] if content > 1 else p


def _deflate(c: list[int], root: Fraction) -> list[int]:
    """c / (q*y - p) for an exact root y = p/q (Gauss: the quotient has integer coefficients)."""
    p, q = root.numerator, root.denominator
    n = len(c) - 1
    h = [0] * n
    carry = 0
    for i in range(n, 0, -1):
        value, remainder = divmod(c[i] + p * carry, q)
        assert remainder == 0
        h[i - 1] = carry = value
    assert c[0] == -p * h[0]
    return _primitive(h)


def _vca(c: list[int]) -> Fraction | list[tuple[Fraction, Fraction]]:
    """Isolating intervals of the roots y > 0 of g, or an exact dyadic root met on the way."""
    n = len(c) - 1
    if n == 0:
        return []
    bound = (max(abs(x) for x in c[:-1]) // abs(c[-1]) + 1).bit_length()
    scale = Fraction(2) ** bound  # every root y > 0 is below 2^bound
    stack = [(_primitive([x << (bound * i) for i, x in enumerate(c)]), 0, 0)]
    intervals: list[tuple[Fraction, Fraction]] = []
    nodes = 0
    while stack:
        p, k, j = stack.pop()
        nodes += 1
        if nodes > MAX_NODES:
            raise LimitExceeded(
                "the rates of return are too many or too close to separate",
                hint=f"the search stopped after {MAX_NODES} intervals; use npv at given rates",
            )
        v = _variations(_taylor_shift(p[::-1]))
        if v == 0:
            continue
        if v == 1:
            intervals.append((Fraction(j, 1 << k) * scale, Fraction(j + 1, 1 << k) * scale))
            continue
        if k >= MAX_DEPTH:
            raise _no_convergence(Fraction(2 * j + 1, 1 << (k + 1)) * scale)
        m = len(p) - 1
        left = _primitive([x << (m - i) for i, x in enumerate(p)])
        right = _taylor_shift(left)
        if right[0] == 0:
            return Fraction(2 * j + 1, 1 << (k + 1)) * scale
        stack.append((_primitive(right), k + 1, 2 * j + 1))
        stack.append((left, k + 1, 2 * j))
    intervals.sort()
    return intervals


def _several(c: list[int], trace: Trace | None) -> list[Num]:
    """V >= 2: every distinct root y > 0. Exactly one is refined to 50 digits; several are
    refined to 1e-15 of |r| only, enough to name them in the error."""
    exact: list[Fraction] = []
    while True:
        found = Fraction(1) if sum(c) == 0 else _vca(c)
        if not isinstance(found, Fraction):
            break
        if found not in exact:  # a repeated root is one rate
            exact.append(found)
        c = _deflate(c, found)
        if len(c) == 1:
            found = []
            break
    count = len(exact) + len(found)
    if trace is not None:
        trace.add("isolate", [], str(count), note="exact root isolation over the integers")
    roots = [Num(_rate(y), True) for y in exact]
    width = REL_WIDTH if count == 1 else LIST_WIDTH
    poly = _Poly(c) if found else None
    for lo, hi in found:
        assert poly is not None
        sign_lo = poly.sign(lo)
        assert sign_lo in (1, -1)  # a short polynomial is signed exactly; lo is not a root
        low, high = _refine(poly, _dyadic(lo), _dyadic(hi), sign_lo, trace, width)
        roots.append(_answer(c, poly, low, high))
    roots.sort(key=lambda num: num.value)
    return roots


def _listed(roots: Sequence[Num]) -> str:
    """The rates for a message: 10 significant digits, more (up to 13) until they differ."""
    shown = roots[:LIST_MAX]
    for digits in range(10, 14):
        texts = [
            canonical(r.value)
            if r.exact and is_terminating(r.value)
            else "about " + canonical(round_significant(r.value, digits, "half_up"))
            for r in shown
        ]
        if len(set(texts)) == len(texts):
            break
    more = len(roots) - len(shown)
    return ", ".join(t + "%" for t in texts) + (f" and {more} more" if more > 0 else "")


def irr(flows: Sequence[Num], limits: Limits, trace: Trace | None) -> Num:
    """The internal rate of return of `flows` (period 0 first) in percent per period."""
    cap = min(limits.max_rows, limits.max_exponent + 1)
    if len(flows) > cap:
        raise LimitExceeded("too many cash flows", hint=f"the limit is {cap}")
    values = [f.value for f in flows]
    if all(v == 0 for v in values):
        raise MathError(
            "every cash flow is 0, so every rate gives a net present value of 0",
            hint="an IRR needs at least one outflow and one inflow",
        )
    changes = sign_changes(values)
    if trace is not None:
        trace.add("sign_changes", [], str(changes), note="Descartes: at most this many IRRs")
    if changes == 0:
        raise MathError(
            "the cash flows never change sign, so there is no internal rate of return",
            hint="an IRR needs at least one outflow (negative) and one inflow (positive)",
        )
    c = _coefficients(values)
    if changes == 1:
        root = _single(c, trace)
    else:
        if len(flows) > MULTI_MAX_FLOWS:
            raise LimitExceeded(
                f"the cash flows change sign {changes} times; separating several rates is "
                f"limited to {MULTI_MAX_FLOWS} cash flows",
                hint="with one sign change any length up to the cash-flow limit works",
            )
        roots = _several(c, trace)
        if not roots:
            raise MathError(
                "there is no internal rate of return: the net present value is never 0 "
                "at a rate above -100%",
                hint=f"the cash flows change sign {changes} times but no rate balances them",
            )
        if len(roots) > 1:
            raise MathError(
                f"the internal rate of return is not unique: there are {len(roots)}",
                hint=f"the rates are {_listed(roots)}; use npv at your discount rate instead",
            )
        root = roots[0]
    exact = root.exact and all(f.exact for f in flows)
    result = Num(root.value, exact)
    if trace is not None:
        trace.add("irr", [], result)
    return result
```

- [ ] **Step 4: Run the tests and the checks**

Run: `uv run pytest tests/kernel/test_irr.py --durations=3 && uv run ruff check src tests && uv run mypy`
Expected: all pass; `test_worst_cases_are_fast` well under 5 s (about 0.8 s on an M-series Mac); ruff and mypy clean.

- [ ] **Step 5:** Leave the work uncommitted and report; the controller records it.

---

### Task 4: The seven finance verbs on both surfaces

**Files:**
- Create: `src/behemath/operations/finance.py`
- Modify: `src/behemath/catalogue.py`, `src/behemath/operations/health.py`, `pyproject.toml`, `tests/test_run.py`, `tests/test_health.py`, `tests/test_operations_symbolic.py`
- Test: `tests/test_operations_finance.py`

**Interfaces:**
- Consumes: Tasks 1–3; `Call`, `CommonArgs`, `Headline`, `Int`, `Number`, `Result`, `ValueResult` (`operations/common.py`).
- Produces: in `behemath.operations.finance` the models `NpvArgs`, `IrrArgs`, `FutureValueArgs`, `PresentValueArgs`, `CagrArgs`, `SimpleInterestArgs`, `SimpleInterestResult`, `LoanScheduleArgs`, `LoanRowOut`, `LoanTotals`, `LoanScheduleResult` and the handlers `npv_op`, `irr_op`, `future_value_op`, `present_value_op`, `cagr_op`, `simple_interest_op`, `loan_schedule_op`; seven catalogue entries.

| Verb | Input (beyond `CommonArgs`) | Success document (after `ok`) |
|---|---|---|
| `npv` | `rate: Number`, `cashflows: list[Number]` (min 1) | `value`, `exact`, `formatted` |
| `irr` | `cashflows: list[Number]` (min 2) | `value` (%), `exact`, `formatted` |
| `loan-schedule` | `principal`, `rate` (annual %), `periods: Int ≥ 1`, `per_year: Int = 12` (1…366), `kind: "annuity" \| "differentiated" = "annuity"`; money places = `places` or 2 | `payment: {value, exact, formatted}`, `rate_per_period: {…}` (in %), `periods_paid: int`, `note` (only when < periods), `rows: [{period, payment, interest, principal, balance}]`, `totals: {payment, interest, principal}` |
| `future-value` | `present`, `rate`, `periods: Int ≥ 0`, `payment: Number \| None` | `value`, `exact`, `formatted` |
| `present-value` | `future`, `rate`, `periods: Int ≥ 0`, `payment: Number \| None` | `value`, `exact`, `formatted` |
| `cagr` | `start`, `end`, `periods: Number` | `value` (%), `exact`, `formatted` |
| `simple-interest` | `principal`, `rate`, `periods: Number` | `value` (total), `exact`, `formatted`, `interest: {…}` |

- [ ] **Step 1: Write the failing tests** — `tests/test_operations_finance.py`:

```python
from typing import Any

import pytest

from behemath.config import Settings
from behemath.kernel.limits import Limits
from behemath.run import SchemaError, execute

S = Settings()


def ok(name: str, settings: Settings = S, **args: Any) -> dict[str, Any]:
    doc, code = execute(name, args, settings)
    assert code == 0, doc
    return doc


def fail(name: str, settings: Settings = S, **args: Any) -> tuple[str, int, dict[str, Any]]:
    doc, code = execute(name, args, settings)
    assert doc["ok"] is False, doc
    return doc["error"]["code"], code, doc["error"]


def test_npv() -> None:
    assert ok("npv", rate=10, cashflows=[-1000, 500, 400, 300]) == {
        "ok": True,
        "value": "10.518407",
        "exact": False,
        "formatted": "10.518407",
    }
    assert ok("npv", rate="0", cashflows=["-1 000", "500,5", "500,5"], locale="ru") == {
        "ok": True,
        "value": "1",
        "exact": True,
        "formatted": "1",
    }
    assert ok("npv", rate=10, cashflows=[-100, 110])["value"] == "0"


def test_irr() -> None:
    assert ok("irr", cashflows=[-100, 110]) == {
        "ok": True,
        "value": "10",
        "exact": True,
        "formatted": "10",
    }
    doc = ok("irr", cashflows=[-1000, 300, 400, 500], places=10)
    assert (doc["value"], doc["exact"]) == ("8.8963394693", False)
    assert ok("irr", cashflows=["-1 000 000", "1 100 000"], locale="ru")["formatted"] == "10"


def test_future_and_present_value() -> None:
    assert ok("future-value", present=1000, rate=5, periods=3, payment=100)["value"] == "1472.875"
    assert (
        ok("future-value", present="1 000", rate="5", periods=3, locale="ru")["formatted"]
        == "1 157,625"
    )
    doc = ok("present-value", future=0, rate=5, periods=3, payment=100)
    assert (doc["value"], doc["exact"]) == ("272.324803", False)
    assert ok("present-value", future=1157.625, rate=5, periods=3)["value"] == "1000"


def test_cagr() -> None:
    assert ok("cagr", start=100, end=121, periods=2)["value"] == "10"
    doc = ok("cagr", start=100, end=200, periods=3)
    assert (doc["value"], doc["exact"]) == ("25.992105", False)
    assert (
        ok("cagr", start="100", end="150", periods="2,5", locale="ru")["formatted"] == "17,607902"
    )


def test_simple_interest() -> None:
    assert ok("simple-interest", principal=1000, rate=12, periods=1.5) == {
        "ok": True,
        "value": "1180",
        "exact": True,
        "formatted": "1,180",
        "interest": {"value": "180", "exact": True, "formatted": "180"},
    }


def test_loan_schedule_document() -> None:
    doc = ok("loan-schedule", principal=1000, rate=12, periods=3)
    assert doc == {
        "ok": True,
        "payment": {"value": "340.02", "exact": False, "formatted": "340.02"},
        "rate_per_period": {"value": "1", "exact": True, "formatted": "1"},
        "periods_paid": 3,
        "rows": [
            {
                "period": 1,
                "payment": "340.02",
                "interest": "10",
                "principal": "330.02",
                "balance": "669.98",
            },
            {
                "period": 2,
                "payment": "340.02",
                "interest": "6.7",
                "principal": "333.32",
                "balance": "336.66",
            },
            {
                "period": 3,
                "payment": "340.03",
                "interest": "3.37",
                "principal": "336.66",
                "balance": "0",
            },
        ],
        "totals": {"payment": "1020.07", "interest": "20.07", "principal": "1000"},
    }


def test_loan_schedule_ru_differentiated_and_early_payoff() -> None:
    doc = ok(
        "loan-schedule",
        principal="1 200",
        rate="12",
        periods=12,
        kind="differentiated",
        locale="ru",
    )
    assert doc["payment"] == {"value": "112", "exact": True, "formatted": "112"}
    assert doc["totals"] == {"payment": "1278", "interest": "78", "principal": "1200"}
    doc = ok("loan-schedule", principal=1000, rate=12, periods=360)
    assert doc["periods_paid"] == 359 and "359 periods" in doc["note"]
    assert doc["rows"][-1] == {
        "period": 359,
        "payment": "7.12",
        "interest": "0.07",
        "principal": "7.05",
        "balance": "0",
    }


@pytest.mark.parametrize(
    ("name", "args", "code", "exit_code"),
    [
        ("npv", {"rate": -100, "cashflows": [-1, 2]}, "math_error", 12),
        ("npv", {"rate": "ten", "cashflows": [1]}, "invalid_input", 11),
        ("npv", {"rate": 1, "cashflows": [1] * 10_002}, "limit_exceeded", 13),
        ("irr", {"cashflows": [5, 6]}, "math_error", 12),
        ("irr", {"cashflows": [-100, 230, -132]}, "math_error", 12),
        ("irr", {"cashflows": ["-1", "x"]}, "invalid_input", 11),
        ("irr", {"cashflows": [(-1) ** i for i in range(62)]}, "limit_exceeded", 13),
        ("future-value", {"present": 1, "rate": -150, "periods": 1}, "math_error", 12),
        ("future-value", {"present": 1, "rate": 5, "periods": 10_001}, "limit_exceeded", 13),
        ("present-value", {"future": "a", "rate": 5, "periods": 1}, "invalid_input", 11),
        ("cagr", {"start": 0, "end": 5, "periods": 2}, "math_error", 12),
        ("cagr", {"start": 1, "end": 5, "periods": 0}, "invalid_input", 11),
        ("cagr", {"start": 1, "end": 10**10, "periods": 0.000001}, "limit_exceeded", 13),
        ("simple-interest", {"principal": 1, "rate": 1, "periods": -1}, "invalid_input", 11),
        ("loan-schedule", {"principal": "100.005", "rate": 5, "periods": 2}, "invalid_input", 11),
        ("loan-schedule", {"principal": 100, "rate": 5, "periods": 10_001}, "limit_exceeded", 13),
    ],
)
def test_error_codes(name: str, args: dict[str, Any], code: str, exit_code: int) -> None:
    got, exit_got, _ = fail(name, **args)
    assert (got, exit_got) == (code, exit_code)


@pytest.mark.parametrize(
    ("name", "args", "word"),
    [
        ("npv", {"rate": 1, "cashflows": []}, "cashflows"),
        ("irr", {"cashflows": [1]}, "cashflows"),
        ("future-value", {"present": 1, "rate": 1, "periods": -1}, "periods"),
        ("future-value", {"present": 1, "rate": 1, "periods": 1.5}, "periods"),
        ("loan-schedule", {"principal": 1, "rate": 1, "periods": 0}, "periods"),
        ("loan-schedule", {"principal": 1, "rate": 1, "periods": 1, "kind": "balloon"}, "kind"),
        ("loan-schedule", {"principal": 1, "rate": 1, "periods": 1, "per_year": 0}, "per_year"),
    ],
)
def test_schema_problems(name: str, args: dict[str, Any], word: str) -> None:
    with pytest.raises(SchemaError) as caught:
        execute(name, args, S)
    assert word in caught.value.detail


def test_steps_end_at_the_value() -> None:
    doc = ok("npv", rate=10, cashflows=[-1000, 500, 400, 300], steps=True)
    assert [s["op"] for s in doc["steps"]] == [
        "divide",
        "add",
        "discount",
        "discount",
        "discount",
        "discount",
        "sum",
    ]
    assert doc["steps"][-1]["result"] == doc["value"] == "10.518407"
    doc = ok("irr", cashflows=[-1000, 300, 400, 500], steps=True)
    assert doc["steps"][0] == {
        "n": 1,
        "op": "sign_changes",
        "inputs": [],
        "result": "1",
        "note": "Descartes: at most this many IRRs",
    }
    assert doc["steps"][-1]["op"] == "irr" and doc["steps"][-1]["result"] == doc["value"]
    doc = ok("simple-interest", principal=1000, rate=12, periods=1.5, steps=True)
    assert doc["steps"][-1] == {"n": 4, "op": "add", "inputs": ["1000", "180"], "result": "1180"}
    doc = ok("loan-schedule", principal=1000, rate=12, periods=2, steps=True)
    assert doc["steps"][-1]["op"] == "balance" and doc["steps"][-1]["result"] == "0"


def test_loan_rows_respect_the_output_limit() -> None:
    tight = Settings(limits=Limits(max_output_chars=5000))
    code, exit_code, _ = fail("loan-schedule", tight, principal=1000, rate=12, periods=360)
    assert (code, exit_code) == ("limit_exceeded", 13)
```

Then the shared tests (relative edits; M2/M3 may have added names in between):
- `tests/test_run.py`, `test_catalogue_shape`: in the expected `names` list insert directly after `"substitute",` the lines `"npv", "irr", "loan-schedule", "future-value", "present-value", "cagr", "simple-interest",` (one per line).
- `tests/test_health.py`, `test_health`: in the expected `selftest` list insert directly after `{"area": "D1", "case": "x^2 - 5x + 6 = 0", "ok": True},` the line `{"area": "D2", "case": "irr of -100, 110", "ok": True},`.
- `tests/test_operations_symbolic.py`: replace the whole function `test_catalogue` (it assumes the symbolic verbs are the last eight entries) with:

```python
def test_catalogue() -> None:
    names = [op.name for op in OPERATIONS]
    start = names.index("solve")
    symbolic = names[start : start + 7]
    assert symbolic == [
        "solve",
        "simplify",
        "expand",
        "factor",
        "differentiate",
        "integrate",
        "substitute",
    ]
    assert names[-1] == "health"
    assert all(OPERATION[n].needs_worker and not OPERATION[n].pinned for n in symbolic)
    assert OPERATION["calculate"].needs_worker is False
```

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/test_operations_finance.py tests/test_run.py tests/test_health.py`
Expected: FAIL — `KeyError: 'npv'` in `execute`, the catalogue-shape and selftest assertions.

- [ ] **Step 3: Implement**

`src/behemath/operations/finance.py`:

```python
"""Area D2: npv, irr, loan-schedule, future-value, present-value, cagr, simple-interest
(spec 6 D2). Thin layers: parse the arguments, call the kernel, shape the document."""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Literal

from pydantic import BaseModel, Field

from behemath.kernel.finance import (
    cagr,
    future_value,
    loan_schedule,
    npv,
    present_value,
    simple_interest,
)
from behemath.kernel.irr import irr
from behemath.kernel.numbers import Num, canonical
from behemath.operations.common import Call, CommonArgs, Headline, Int, Number, Result, ValueResult

Cashflows = list[Number]


def _flows(call: Call, texts: list[str]) -> list[Num]:
    return [call.number(text, f"cashflows[{i}]") for i, text in enumerate(texts)]


# --- npv, irr ----------------------------------------------------------------------------------


class NpvArgs(CommonArgs):
    rate: Number
    cashflows: Cashflows = Field(min_length=1)


def npv_op(args: NpvArgs, call: Call) -> dict[str, Any]:
    rate = call.number(args.rate, "rate")
    flows = _flows(call, args.cashflows)
    return call.headline(npv(rate, flows, call.settings.limits, call.trace))


class IrrArgs(CommonArgs):
    cashflows: Cashflows = Field(min_length=2)


def irr_op(args: IrrArgs, call: Call) -> dict[str, Any]:
    flows = _flows(call, args.cashflows)
    return call.headline(irr(flows, call.settings.limits, call.trace))


# --- future value, present value ---------------------------------------------------------------


class FutureValueArgs(CommonArgs):
    present: Number
    rate: Number
    periods: Int = Field(ge=0)
    payment: Number | None = None


def future_value_op(args: FutureValueArgs, call: Call) -> dict[str, Any]:
    present = call.number(args.present, "present")
    rate = call.number(args.rate, "rate")
    payment = None if args.payment is None else call.number(args.payment, "payment")
    limits = call.settings.limits
    return call.headline(future_value(present, rate, args.periods, payment, limits, call.trace))


class PresentValueArgs(CommonArgs):
    future: Number
    rate: Number
    periods: Int = Field(ge=0)
    payment: Number | None = None


def present_value_op(args: PresentValueArgs, call: Call) -> dict[str, Any]:
    future = call.number(args.future, "future")
    rate = call.number(args.rate, "rate")
    payment = None if args.payment is None else call.number(args.payment, "payment")
    limits = call.settings.limits
    return call.headline(present_value(future, rate, args.periods, payment, limits, call.trace))


# --- cagr, simple interest ---------------------------------------------------------------------


class CagrArgs(CommonArgs):
    start: Number
    end: Number
    periods: Number


def cagr_op(args: CagrArgs, call: Call) -> dict[str, Any]:
    start = call.number(args.start, "start")
    end = call.number(args.end, "end")
    periods = call.number(args.periods, "periods")
    return call.headline(cagr(start, end, periods, call.settings.limits, call.trace))


class SimpleInterestArgs(CommonArgs):
    principal: Number
    rate: Number
    periods: Number


class SimpleInterestResult(ValueResult):
    interest: Headline | None = None


def simple_interest_op(args: SimpleInterestArgs, call: Call) -> dict[str, Any]:
    principal = call.number(args.principal, "principal")
    rate = call.number(args.rate, "rate")
    periods = call.number(args.periods, "periods")
    interest, total = simple_interest(principal, rate, periods, call.trace)
    return {**call.headline(total), "interest": call.headline(interest)}


# --- loan schedule -----------------------------------------------------------------------------


class LoanScheduleArgs(CommonArgs):
    principal: Number
    rate: Number
    periods: Int = Field(ge=1)
    per_year: Int = Field(12, ge=1, le=366)
    kind: Literal["annuity", "differentiated"] = "annuity"


class LoanRowOut(BaseModel):
    period: int
    payment: str | int | float
    interest: str | int | float
    principal: str | int | float
    balance: str | int | float


class LoanTotals(BaseModel):
    payment: str | int | float
    interest: str | int | float
    principal: str | int | float


class LoanScheduleResult(Result):
    payment: Headline | None = None
    rate_per_period: Headline | None = None
    periods_paid: int | None = None
    note: str | None = None
    rows: list[LoanRowOut] | None = None
    totals: LoanTotals | None = None


def loan_schedule_op(args: LoanScheduleArgs, call: Call) -> dict[str, Any]:
    principal = call.number(args.principal, "principal")
    rate = call.number(args.rate, "rate")
    places = call.places if call.places is not None else 2
    schedule = loan_schedule(
        principal,
        rate,
        args.periods,
        args.per_year,
        args.kind,
        places,
        call.rounding,
        call.settings.limits,
        call.trace,
    )

    def money(value: Fraction) -> str | int | float:
        return call.out(canonical(value))

    rows = [
        {
            "period": row.period,
            "payment": money(row.payment),
            "interest": money(row.interest),
            "principal": money(row.principal),
            "balance": money(row.balance),
        }
        for row in schedule.rows
    ]
    doc: dict[str, Any] = {
        "payment": call.headline(schedule.payment, places),
        "rate_per_period": call.headline(Num(schedule.rate.value * 100, schedule.rate.exact)),
        "periods_paid": len(rows),
    }
    if len(rows) < args.periods:
        doc["note"] = (
            f"the rounded payments repay the loan in {len(rows)} periods, not {args.periods}; "
            "pass more places for a schedule of every period"
        )
    doc["rows"] = rows
    doc["totals"] = {
        "payment": money(schedule.total_payment),
        "interest": money(schedule.total_interest),
        "principal": money(principal.value),
    }
    return doc
```

`src/behemath/catalogue.py`: add `finance` to the `from behemath.operations import …` line (keep the names sorted: `arith, finance, symbolic, tables`, plus whatever M2 added). Insert directly after the `Operation(` entry whose name is `"substitute"` (and before the `"health"` entry):

```python
    Operation(
        "npv",
        "D2",
        "Net present value of cash flows (period 0 first, not discounted) at a rate in % per "
        "period, exactly.",
        finance.NpvArgs,
        ValueResult,
        finance.npv_op,
        {"rate": 10, "cashflows": [-1000, 500, 400, 300]},
    ),
    Operation(
        "irr",
        "D2",
        "Internal rate of return of cash flows in % per period; refuses when there is none "
        "or more than one.",
        finance.IrrArgs,
        ValueResult,
        finance.irr_op,
        {"cashflows": [-1000, 300, 400, 500]},
    ),
    Operation(
        "loan-schedule",
        "D2",
        "Loan repayment schedule (annuity or differentiated): payment, a row per period and "
        "totals; ends at exactly 0.",
        finance.LoanScheduleArgs,
        finance.LoanScheduleResult,
        finance.loan_schedule_op,
        {"principal": 1000, "rate": 12, "periods": 12},
    ),
    Operation(
        "future-value",
        "D2",
        "Future value of a present amount and optional payments at the end of each period.",
        finance.FutureValueArgs,
        ValueResult,
        finance.future_value_op,
        {"present": 1000, "rate": 5, "periods": 3},
    ),
    Operation(
        "present-value",
        "D2",
        "Present value of a future amount and optional payments at the end of each period.",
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
    ),
    Operation(
        "simple-interest",
        "D2",
        "Simple (not compounded) interest and the total: principal x rate % x periods.",
        finance.SimpleInterestArgs,
        finance.SimpleInterestResult,
        finance.simple_interest_op,
        {"principal": 1000, "rate": 12, "periods": 1.5},
    ),
```

`src/behemath/operations/health.py`: add `from fractions import Fraction` directly after `import sys`; add `from behemath.kernel.irr import irr` directly after the `from behemath.kernel.expr.parser import parse_expression` line; change `from behemath.kernel.numbers import canonical` to `from behemath.kernel.numbers import Num, canonical`; directly before the comment `# (area, case, check); later milestones add their areas here.` add

```python
def _finance(call: Call) -> bool:
    flows = [Num(Fraction(-100)), Num(Fraction(110))]
    return irr(flows, call.settings.limits, None) == Num(Fraction(10))


```

and in `SELFTEST` insert directly after the `("D1", "x^2 - 5x + 6 = 0", _symbolic),` line: `("D2", "irr of -100, 110", _finance),`.

`pyproject.toml`: in the import-linter contract named `"sympy only in the worker (spec 10)"`, append to `source_modules` (after its current last entry): `"behemath.kernel.finance", "behemath.kernel.irr",`. The kernel-purity contract covers `behemath.kernel` as a whole already; the layers contract needs nothing.

- [ ] **Step 4: Run everything**

Run: `bash scripts/ci.sh`
Expected: ruff, mypy, lint-imports (3 contracts kept) clean; all tests pass, including `test_parity.py` (CLI `--json` and MCP give the same document for the seven new examples in plain, `steps`+`ru` and `numbers: json`+`places: 2` mode) and `test_run.py::test_every_example_runs_and_fits_its_output_model`; `beheaxi conformance behemath` passes.

Manual check: `uv run behemath loan-schedule --principal 1000 --rate 12 --periods 3 --json` prints the document of `test_loan_schedule_document`; `echo '{"cashflows": [-100, 230, -132]}' | uv run behemath irr --input - --json; echo $?` prints the "not unique" error and `12`.

- [ ] **Step 5:** Leave the work uncommitted and report; the controller records it.

---

### Task 5: Units kernel — table, unit strings, convert, calculate-units

**Files:**
- Create: `src/behemath/kernel/unit_table.py`, `src/behemath/kernel/units.py`
- Test: `tests/kernel/test_units.py`

**Interfaces:**
- Consumes: `scan_number`, `scan_suffix`, `SCALES`, `SPACES`, `Locale`, `Num` (numbers.py), `check_size`, `Trace`, `Limits`, the three errors.
- Produces:
  - `behemath.kernel.unit_table`: `Dims = tuple[tuple[str, int], ...]`; dimension constants `MASS LENGTH AREA VOLUME TIME TEMPERATURE ENERGY POWER PRESSURE NUMBER`; `@dataclass(frozen=True) UnitDef(factor: Fraction, dims: Dims, offset: Fraction = 0, prefixes: str = "")`; `PREFIXES: Mapping[str, Fraction]`; `UNITS: Mapping[str, UnitDef]`; `AMBIGUOUS: Mapping[str, tuple[tuple[str, ...], str]]`.
  - `behemath.kernel.units`: `MAX_UNIT_EXPONENT = 12`; `describe(dims) -> str`; `lookup(name) -> UnitDef`; `Term(name, exponent, factor, dims)`; `Unit(text, terms, scale=1, offset=0)` with properties `factor`, `dims`; `parse_unit(text: str) -> Unit`; `parse_quantity(text, locale, name) -> tuple[Fraction, Unit]`; `Factor(name, value, dims, text)`; `factor_of(name, text, locale) -> Factor`; `Converted(value: Num, used: list[str])`; `convert(value: Num, source: Unit, target: Unit, factors: Sequence[Factor], limits, trace) -> Converted`; `calculate_units(expression: str, target: Unit | None, locale, limits, trace) -> tuple[Num, str]` (value, unit text).

**The unit table (every factor exact by definition; base units kg, m, s, K; derived J, W, Pa, m2, m3):**

| Dimension | Units (aliases) | Factor in SI | Definition |
|---|---|---|---|
| mass | `g` (all prefixes: `kg`, `mg`, …), `г`, `кг`, `мг` | 0.001 kg | SI |
| | `t` (prefixes k M G), `tonne`, `т` | 1000 kg | SI tonne |
| | `ц` | 100 kg | centner |
| | `lb` | 0.45359237 kg | international pound (1959) |
| | `ton_short`, `ton_long` | 907.18474 kg, 1016.0469088 kg | 2000 lb, 2240 lb |
| length | `m` (all prefixes), `м`, `км`, `дм`, `см`, `мм` | 1 m | SI |
| | `in`, `ft`, `yd`, `mi`/`mile` | 0.0254, 0.3048, 0.9144, 1609.344 m | international yard and pound (1959) |
| | `nmi` | 1852 m | international nautical mile |
| area | `ha`, `га`; `acre` | 10 000 m²; 4046.8564224 m² | 43 560 ft² |
| volume | `l`, `L` (prefixes M k h d c m u µ μ), `л`, `мл` | 0.001 m³ | litre (1964) |
| | `gal` | 0.003785411784 m³ | US gallon = 231 in³ |
| | `gal_imp` | 0.00454609 m³ | imperial gallon (1985) |
| | `bbl` | 0.158987294928 m³ | oil barrel = 42 US gal |
| time | `s` (prefixes k m u µ μ n), `с`, `сек`; `min`, `мин`; `h`, `ч`, `сағ`; `d`, `сут`, `тәулік`; `week`, `нед` | 1, 60, 3600, 86 400, 604 800 s | |
| temperature | `K`, `К` (Cyrillic) | 1 K | |
| | `°C`, `°С` (Cyrillic С), `℃`, `degC` | K = value + 273.15 | affine |
| | `°F`, `℉`, `degF` | K = (value + 459.67) × 5/9 | affine |
| energy | `J` (all prefixes), `Дж`, `кДж`, `МДж`, `ГДж` | 1 J | SI |
| | `Wh` (prefixes k M G T) | 3600 J | |
| | `cal_th`, `cal_IT` (prefixes k M G) | 4.184 J, 4.1868 J | thermochemical, International Table |
| power | `W` (all prefixes), `Вт`, `кВт`, `МВт`, `ГВт` | 1 W | SI |
| | `hp_metric`, `hp_mech` | 735.49875 W, 745.69987158227022 W | 75 kgf·m/s; 550 ft·lbf/s with g₀ = 9.80665 |
| pressure | `Pa` (all prefixes), `Па`, `гПа`, `кПа`, `МПа` | 1 Pa | SI |
| | `bar` (prefixes m k), `бар`; `atm`, `атм` | 100 000 Pa; 101 325 Pa | |
| | `psi` | 0.45359237 × 9.80665 / 0.0254² Pa ≈ 6894.757 | lbf/in², exact rational, non-terminating |
| | `mmHg`; `torr`, `Torr` | 133.322387415 Pa; 101325/760 Pa | conventional; 1/760 atm |
| pure number | `тыс`, `мың`, `thousand`, `k`; `млн`, `million`, `mln`; `млрд`, `billion`, `bn` | 10³, 10⁶, 10⁹ | spec § 5.2 count scales |

Prefixes: T 10¹², G 10⁹, M 10⁶, k 10³, h 10², d 10⁻¹, c 10⁻², m 10⁻³, u/µ/μ 10⁻⁶, n 10⁻⁹, only on the units that list them. A name is looked up exactly first (so `min`, `mi`, `nmi`, `ha`, `h`, `d` are never split), then as ambiguous, then as prefix + unit; an ambiguous name with a prefix refuses with the prefixed spellings (`Gcal` → `Gcal_th` or `Gcal_IT`). Refused as ambiguous: `cal`, `кал`, `ккал`, `Мкал`, `Гкал`, `ton`, `hp`, `oz`, `Btu`, `BTU`, `year`, `yr`, `a`, `month`, `mo`. Factors were computed with `Fraction` from the definitions (e.g. `550 × 0.3048 × 0.45359237 × 9.80665 = 745.69987158227022`, `42 × 231 × 0.0254³ = 0.158987294928`).

**convert:** x → (+ offset of `from`) → × factor of `from` (SI) → × or ÷ each bridge factor (SI value) → ÷ factor of `to` → − offset of `to`; steps skipped when the factor is 1 or the offset 0; a `value` step when nothing was applied. Exact rational throughout. Bridge choice: see Decision 16; a missing bridge is a `math_error` naming it ("without a density" + `{"density": "0.85 t/m3"}`; "without an exchange rate" + `{"rate": "<number> KZT/USD"}`; else "without a factor in TO/FROM"). Temperatures convert only to temperatures.

**calculate-units:** recursive descent (`+ -` < `* / × · ÷ x` < unary sign < `^`), evaluating as it parses; operands are numbers (locale-aware, scale words and `%` via `scan_suffix`, except that a following unit name that is not exactly a scale word wins — `5 K` is kelvin) followed by an optional unit run with no blank inside. Values are kept in their written unit; `+`/`−` convert the right operand into the left's unit (a `convert` step) and need equal dimensions (`math_error` otherwise); `×`/`÷` merge terms (same name or same dimension → the left term, a `convert` step for the right operand); `^` takes a whole-number pure exponent, guarded like the evaluator; unit exponents above 12 are refused; division by zero is a `math_error`; nesting beyond `max_depth` and text beyond `max_expression_chars` are `limit_exceeded`. Result unit: Decision 19.

- [ ] **Step 1: Write the failing tests** — `tests/kernel/test_units.py`:

```python
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace
from behemath.kernel.unit_table import AMBIGUOUS, UNITS
from behemath.kernel.units import (
    calculate_units,
    convert,
    factor_of,
    lookup,
    parse_unit,
)

L = Limits()


def cv(
    value: str | int,
    source: str,
    target: str,
    factors: dict[str, str] | None = None,
    trace: Trace | None = None,
) -> Num:
    fs = [factor_of(k, t, "en") for k, t in (factors or {}).items()]
    return convert(Num(F(value)), parse_unit(source), parse_unit(target), fs, L, trace).value


def cu(
    text: str, to: str | None = None, locale: str = "en", trace: Trace | None = None
) -> tuple[F, str]:
    num, unit = calculate_units(text, parse_unit(to) if to else None, locale, L, trace)  # type: ignore[arg-type]
    return num.value, unit


@pytest.mark.parametrize(
    ("name", "factor"),
    [
        ("kg", F(1)),
        ("lb", F("0.45359237")),
        ("t", F(1000)),
        ("ton_short", F("907.18474")),
        ("ton_long", F("1016.0469088")),
        ("in", F("0.0254")),
        ("ft", F("0.3048")),
        ("yd", F("0.9144")),
        ("mi", F("1609.344")),
        ("nmi", F(1852)),
        ("acre", F("4046.8564224")),
        ("ha", F(10_000)),
        ("gal", F("0.003785411784")),
        ("gal_imp", F("0.00454609")),
        ("bbl", F("0.158987294928")),
        ("l", F(1, 1000)),
        ("h", F(3600)),
        ("d", F(86_400)),
        ("kWh", F(3_600_000)),
        ("cal_th", F("4.184")),
        ("cal_IT", F("4.1868")),
        ("hp_metric", F("735.49875")),
        ("hp_mech", F("745.69987158227022")),
        ("bar", F(100_000)),
        ("atm", F(101_325)),
        ("mmHg", F("133.322387415")),
        ("torr", F(101_325, 760)),
        ("psi", F("4.4482216152605") / F("0.00064516")),
        ("GJ", F(10**9)),
        ("hPa", F(100)),
        ("кВт", F(1000)),
        ("мм", F(1, 1000)),
    ],
)
def test_exact_factors_by_definition(name: str, factor: F) -> None:
    assert lookup(name).factor == factor


def test_table_is_consistent() -> None:
    for name, unit in UNITS.items():
        assert unit.factor > 0 and set(unit.prefixes) <= set("TGMkhdcmuµμn"), name
    for name, (options, _) in AMBIGUOUS.items():
        assert name not in UNITS
        for option in options:
            lookup(option)


@pytest.mark.parametrize(
    ("value", "source", "target", "expected"),
    [
        (5, "km", "m", F(5000)),
        (1, "mi", "km", F("1.609344")),
        (1, "in", "cm", F("2.54")),
        (1, "bbl", "l", F("158.987294928")),
        (1, "bbl", "gal", F(42)),
        (1, "t", "lb", F(1000) / F("0.45359237")),
        (1, "kWh", "MJ", F("3.6")),
        (1, "Gcal_IT", "GJ", F("4.1868")),
        (1, "atm", "bar", F("1.01325")),
        (1, "acre", "ha", F("0.40468564224")),
        (36, "km/h", "m/s", F(10)),
        (1, "m3", "л", F(1000)),
        (1, "м³", "л", F(1000)),
        (1, "кВт·ч", "МДж", F("3.6")),
        (5, "млн", "тыс", F(5000)),
        (2, "тыс t", "kg", F(2_000_000)),
        (3, "kg", "kg", F(3)),
    ],
)
def test_convert(value: int, source: str, target: str, expected: F) -> None:
    assert cv(value, source, target) == Num(expected)


@pytest.mark.parametrize(
    ("value", "source", "target", "expected"),
    [
        (100, "°C", "°F", F(212)),
        (-40, "°F", "°C", F(-40)),
        (0, "°C", "K", F("273.15")),
        (0, "K", "°F", F("-459.67")),
        (20, "℃", "degF", F(68)),
    ],
)
def test_temperature_is_affine(value: int, source: str, target: str, expected: F) -> None:
    assert cv(value, source, target) == Num(expected)


def test_bridges() -> None:
    assert cv(1000, "bbl", "t", {"density": "0.85 t/m3"}) == Num(F("135.1392006888"))
    assert cv(100, "USD", "KZT", {"rate": "510 KZT/USD"}) == Num(F(51_000))
    assert cv(51_000, "KZT", "USD", {"rate": "510 KZT/USD"}) == Num(F(100))
    two = {"density": "0.85 t/m3", "price": "75 USD/t", "unused": "3 m/s"}
    fs = [factor_of(k, t, "en") for k, t in two.items()]
    out = convert(Num(F(1000)), parse_unit("bbl"), parse_unit("USD"), fs, L, None)
    assert out.value == Num(F("10135.44005166")) and out.used == ["density", "price"]


@pytest.mark.parametrize(
    ("source", "target", "factors", "word"),
    [
        ("m3", "t", None, "density"),
        ("USD", "KZT", None, "exchange rate"),
        ("bbl", "USD", {"density": "0.85 t/m3"}, "USD/bbl"),
        ("°C", "m", None, "temperature"),
        ("kg", "m", None, "kg"),
    ],
)
def test_missing_bridge_is_a_math_error_naming_it(
    source: str, target: str, factors: dict[str, str] | None, word: str
) -> None:
    with pytest.raises(MathError) as caught:
        cv(1, source, target, factors)
    assert word in caught.value.message + (caught.value.hint or "")


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("Gcal", "Gcal_IT"),
        ("kcal", "kcal_th"),
        ("Гкал", "Gcal_IT"),
        ("ton", "ton_short"),
        ("hp", "hp_metric"),
        ("year", "`d`"),
        ("W/m2·K", "W/m2/K"),
        ("°C/h", "compound"),
        ("xyz", "unknown"),
        ("m^0", "exponent"),
        ("m^13", "exponent"),
        ("t / m3", "blank"),
    ],
)
def test_refused_units(text: str, word: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        parse_unit(text)
    assert word in caught.value.message + (caught.value.hint or "")


def test_ambiguous_bridge_and_bad_factors() -> None:
    with pytest.raises(InvalidInput, match="more than one way"):
        cv(1, "m", "s", {"a": "2 m/s", "b": "4 s/m"})
    for text in ("0 t/m3", "5", "20 °C"):
        with pytest.raises(InvalidInput):
            factor_of("f", text, "en")


def test_convert_trace() -> None:
    trace = Trace()
    cv(100, "°C", "°F", trace=trace)
    assert [(s.op, s.result) for s in trace.steps] == [
        ("add", Num(F("373.15"))),
        ("divide", Num(F("671.67"))),
        ("subtract", Num(F(212))),
    ]
    trace = Trace()
    cv(3, "kg", "kg", trace=trace)
    assert [s.op for s in trace.steps] == ["value"]


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("120 t + 500 kg", F("120.5"), "t"),
        ("500 kg + 120 t", F(120_500), "kg"),
        ("10 km / 2 h", F(5), "km/h"),
        ("2 m × 3 m", F(6), "m2"),
        ("2 m x 3 m", F(6), "m2"),
        ("2 m * 300 cm", F(6), "m2"),
        ("1000 bbl × 0.85 t/m3", F("135.1392006888"), "t"),
        ("100 USD × 510 KZT/USD", F(51_000), "KZT"),
        ("5 kW × 3 h", F(15), "kW·h"),
        ("6 m / 200 cm", F(3), ""),
        ("1 h + 30 min", F("1.5"), "h"),
        ("(2 m)^2", F(4), "m2"),
        ("2 m/s * 10 s", F(20), "m"),
        ("5 тыс t", F(5000), "t"),
        ("300 K - 10 K", F(290), "K"),
        ("20 °C", F(20), "°C"),
        ("-5 kg", F(-5), "kg"),
        ("2 x 3", F(6), ""),
    ],
)
def test_calculate_units(text: str, value: F, unit: str) -> None:
    assert cu(text) == (value, unit)


def test_calculate_units_ru_and_to() -> None:
    assert cu("1,5 т + 500 кг", locale="ru") == (F(2), "т")
    assert cu("2,5 тыс т", "кг", locale="ru") == (F(2_500_000), "кг")
    assert cu("120 t + 500 kg", "kg") == (F(120_500), "kg")
    assert cu("300 K - 10 K", "°C") == (F("16.85"), "°C")
    assert cu("20 °C", "°F") == (F(68), "°F")
    assert cu("5 K") == (F(5), "K")  # kelvin here, not 5 thousand
    assert cu("5 k") == (F(5000), "")


@pytest.mark.parametrize(
    ("text", "error", "word"),
    [
        ("1 t + 1 m", MathError, "cannot add"),
        ("1 kg / 0 m3", MathError, "division by zero"),
        ("20 °C + 5 K", InvalidInput, "K for arithmetic"),
        ("2 ^ 0.5", InvalidInput, "whole number"),
        ("abc + 1", InvalidInput, "stands alone"),
        ("1 Gcal", InvalidInput, "Gcal_IT"),
        ("(1 m", InvalidInput, "never closed"),
        ("", InvalidInput, "missing"),
    ],
)
def test_calculate_units_refusals(text: str, error: type[Exception], word: str) -> None:
    with pytest.raises(error) as caught:
        cu(text)
    assert word in str(caught.value) + (getattr(caught.value, "hint", None) or "")


def test_calculate_units_to_of_another_dimension() -> None:
    with pytest.raises(MathError, match="not length"):
        cu("1 t", "m")


def test_calculate_units_limits() -> None:
    started = time.monotonic()
    for text in ("(2 m)^100000", "1.12345678901234567^9999", "(" * 5000 + "1 m" + ")" * 5000):
        with pytest.raises(LimitExceeded):
            cu(text)
    with pytest.raises(InvalidInput, match="exponent"):
        cu("(1.5 m)^13")
    with pytest.raises(LimitExceeded, match="too long"):
        cu("1 m + " * 400 + "1 m")
    assert time.monotonic() - started < 1.0


def test_calculate_units_trace() -> None:
    trace = Trace()
    cu("120 t + 500 kg", trace=trace)
    assert [(s.op, s.result, s.note) for s in trace.steps] == [
        ("convert", Num(F("0.5")), "kg to t"),
        ("add", Num(F("120.5")), "t"),
    ]
```

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/kernel/test_units.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'behemath.kernel.unit_table'`.

- [ ] **Step 3: Implement**

`src/behemath/kernel/unit_table.py`:

```python
"""The unit table as data (spec 6 D3, 10). Every factor is exact BY DEFINITION; units whose size
is measured or differs between conventions are either left out or listed in AMBIGUOUS, which
refuses them with the spellings to use instead.

A factor is the unit's size in the coherent SI unit of its dimension (kg, m, s, K, J, W, Pa,
m2, m3). `offset` is for the affine temperature scales: kelvin = (value + offset) * factor.
`prefixes` lists the SI prefixes the unit accepts (none for most).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction as F

Dims = tuple[tuple[str, int], ...]  # sorted (base, exponent) pairs; () is a pure number

MASS: Dims = (("mass", 1),)
LENGTH: Dims = (("length", 1),)
AREA: Dims = (("length", 2),)
VOLUME: Dims = (("length", 3),)
TIME: Dims = (("time", 1),)
TEMPERATURE: Dims = (("temperature", 1),)
ENERGY: Dims = (("length", 2), ("mass", 1), ("time", -2))
POWER: Dims = (("length", 2), ("mass", 1), ("time", -3))
PRESSURE: Dims = (("length", -1), ("mass", 1), ("time", -2))
NUMBER: Dims = ()


@dataclass(frozen=True)
class UnitDef:
    factor: F
    dims: Dims
    offset: F = F(0)
    prefixes: str = ""


PREFIXES: Mapping[str, F] = {
    "T": F(10**12),
    "G": F(10**9),
    "M": F(10**6),
    "k": F(10**3),
    "h": F(10**2),
    "d": F(1, 10),
    "c": F(1, 100),
    "m": F(1, 10**3),
    "u": F(1, 10**6),
    "µ": F(1, 10**6),  # U+00B5 micro sign
    "μ": F(1, 10**6),  # U+03BC Greek mu
    "n": F(1, 10**9),
}
_ALL = "TGMkhdcmuµμn"

_LB = F("0.45359237")  # international pound, 1959: exact
_IN = F("0.0254")  # international inch, 1959: exact
_FT = F("0.3048")  # 12 in
_G0 = F("9.80665")  # standard gravity, CGPM 1901: exact
_GAL = 231 * _IN**3  # US gallon = 231 cubic inches = 3.785411784 L

UNITS: Mapping[str, UnitDef] = {
    # mass (kg)
    "g": UnitDef(F(1, 1000), MASS, prefixes=_ALL),
    "г": UnitDef(F(1, 1000), MASS),
    "кг": UnitDef(F(1), MASS),
    "мг": UnitDef(F(1, 10**6), MASS),
    "t": UnitDef(F(1000), MASS, prefixes="kMG"),  # tonne
    "tonne": UnitDef(F(1000), MASS),
    "т": UnitDef(F(1000), MASS),
    "ц": UnitDef(F(100), MASS),  # centner
    "lb": UnitDef(_LB, MASS),
    "ton_short": UnitDef(2000 * _LB, MASS),  # 907.18474 kg
    "ton_long": UnitDef(2240 * _LB, MASS),  # 1016.0469088 kg
    # length (m)
    "m": UnitDef(F(1), LENGTH, prefixes=_ALL),
    "м": UnitDef(F(1), LENGTH),
    "км": UnitDef(F(1000), LENGTH),
    "дм": UnitDef(F(1, 10), LENGTH),
    "см": UnitDef(F(1, 100), LENGTH),
    "мм": UnitDef(F(1, 1000), LENGTH),
    "in": UnitDef(_IN, LENGTH),
    "ft": UnitDef(_FT, LENGTH),
    "yd": UnitDef(3 * _FT, LENGTH),  # 0.9144 m
    "mi": UnitDef(5280 * _FT, LENGTH),  # 1609.344 m
    "mile": UnitDef(5280 * _FT, LENGTH),
    "nmi": UnitDef(F(1852), LENGTH),  # international nautical mile
    # area (m2)
    "ha": UnitDef(F(10_000), AREA),
    "га": UnitDef(F(10_000), AREA),
    "acre": UnitDef(43_560 * _FT**2, AREA),  # 4046.8564224 m2
    # volume (m3)
    "l": UnitDef(F(1, 1000), VOLUME, prefixes="Mkhdcmuµμ"),
    "L": UnitDef(F(1, 1000), VOLUME, prefixes="Mkhdcmuµμ"),
    "л": UnitDef(F(1, 1000), VOLUME),
    "мл": UnitDef(F(1, 10**6), VOLUME),
    "gal": UnitDef(_GAL, VOLUME),  # US gallon, as the oil trade uses
    "gal_imp": UnitDef(F("0.00454609"), VOLUME),  # imperial gallon, 4.54609 L
    "bbl": UnitDef(42 * _GAL, VOLUME),  # oil barrel = 42 US gal = 158.987294928 L
    # time (s)
    "s": UnitDef(F(1), TIME, prefixes="kmuµμn"),
    "с": UnitDef(F(1), TIME),
    "сек": UnitDef(F(1), TIME),
    "min": UnitDef(F(60), TIME),
    "мин": UnitDef(F(60), TIME),
    "h": UnitDef(F(3600), TIME),
    "ч": UnitDef(F(3600), TIME),
    "сағ": UnitDef(F(3600), TIME),
    "d": UnitDef(F(86_400), TIME),
    "сут": UnitDef(F(86_400), TIME),
    "тәулік": UnitDef(F(86_400), TIME),
    "week": UnitDef(F(604_800), TIME),
    "нед": UnitDef(F(604_800), TIME),
    # temperature (K); Celsius and Fahrenheit are affine
    "K": UnitDef(F(1), TEMPERATURE),
    "К": UnitDef(F(1), TEMPERATURE),  # Cyrillic
    "°C": UnitDef(F(1), TEMPERATURE, offset=F("273.15")),
    "°С": UnitDef(F(1), TEMPERATURE, offset=F("273.15")),  # with a Cyrillic С
    "℃": UnitDef(F(1), TEMPERATURE, offset=F("273.15")),
    "degC": UnitDef(F(1), TEMPERATURE, offset=F("273.15")),
    "°F": UnitDef(F(5, 9), TEMPERATURE, offset=F("459.67")),
    "℉": UnitDef(F(5, 9), TEMPERATURE, offset=F("459.67")),
    "degF": UnitDef(F(5, 9), TEMPERATURE, offset=F("459.67")),
    # energy (J)
    "J": UnitDef(F(1), ENERGY, prefixes=_ALL),
    "Дж": UnitDef(F(1), ENERGY),
    "кДж": UnitDef(F(10**3), ENERGY),
    "МДж": UnitDef(F(10**6), ENERGY),
    "ГДж": UnitDef(F(10**9), ENERGY),
    "Wh": UnitDef(F(3600), ENERGY, prefixes="kMGT"),
    "cal_th": UnitDef(F("4.184"), ENERGY, prefixes="kMG"),  # thermochemical calorie
    "cal_IT": UnitDef(F("4.1868"), ENERGY, prefixes="kMG"),  # International Table calorie
    # power (W)
    "W": UnitDef(F(1), POWER, prefixes=_ALL),
    "Вт": UnitDef(F(1), POWER),
    "кВт": UnitDef(F(10**3), POWER),
    "МВт": UnitDef(F(10**6), POWER),
    "ГВт": UnitDef(F(10**9), POWER),
    "hp_metric": UnitDef(75 * _G0, POWER),  # 735.49875 W
    "hp_mech": UnitDef(550 * _FT * _LB * _G0, POWER),  # 745.69987158227022 W
    # pressure (Pa)
    "Pa": UnitDef(F(1), PRESSURE, prefixes=_ALL),
    "Па": UnitDef(F(1), PRESSURE),
    "гПа": UnitDef(F(100), PRESSURE),
    "кПа": UnitDef(F(10**3), PRESSURE),
    "МПа": UnitDef(F(10**6), PRESSURE),
    "bar": UnitDef(F(100_000), PRESSURE, prefixes="mk"),
    "бар": UnitDef(F(100_000), PRESSURE),
    "atm": UnitDef(F(101_325), PRESSURE),
    "атм": UnitDef(F(101_325), PRESSURE),
    "psi": UnitDef(_LB * _G0 / _IN**2, PRESSURE),  # lbf/in2, about 6894.757 Pa
    "mmHg": UnitDef(F("133.322387415"), PRESSURE),  # conventional millimetre of mercury
    "torr": UnitDef(F(101_325, 760), PRESSURE),
    "Torr": UnitDef(F(101_325, 760), PRESSURE),
    # count scales (spec 5.2): pure numbers
    "тыс": UnitDef(F(10**3), NUMBER),
    "мың": UnitDef(F(10**3), NUMBER),
    "thousand": UnitDef(F(10**3), NUMBER),
    "k": UnitDef(F(10**3), NUMBER),
    "млн": UnitDef(F(10**6), NUMBER),
    "million": UnitDef(F(10**6), NUMBER),
    "mln": UnitDef(F(10**6), NUMBER),
    "млрд": UnitDef(F(10**9), NUMBER),
    "billion": UnitDef(F(10**9), NUMBER),
    "bn": UnitDef(F(10**9), NUMBER),
}

# name -> (the spellings to use instead, why); a prefix carries over: Gcal -> Gcal_th, Gcal_IT
AMBIGUOUS: Mapping[str, tuple[tuple[str, ...], str]] = {
    "cal": (("cal_th", "cal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "кал": (("cal_th", "cal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "ккал": (("kcal_th", "kcal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "Мкал": (("Mcal_th", "Mcal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "Гкал": (("Gcal_th", "Gcal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "ton": (("t", "ton_short", "ton_long"), "a ton is 1000 kg, 907.18474 kg or 1016.0469088 kg"),
    "hp": (("hp_metric", "hp_mech"), "a horsepower is 735.49875 W or 745.69987158227022 W"),
    "oz": (("g", "lb"), "an ounce is avoirdupois, troy or fluid; there is no single one"),
    "Btu": (("J", "kWh"), "a Btu has several definitions (IT, thermochemical, 59 °F)"),
    "BTU": (("J", "kWh"), "a Btu has several definitions (IT, thermochemical, 59 °F)"),
    "year": (("d",), "a year is 365, 365.25 or 365.2425 days"),
    "yr": (("d",), "a year is 365, 365.25 or 365.2425 days"),
    "a": (("d",), "a year is 365, 365.25 or 365.2425 days"),
    "month": (("d",), "a month is 28 to 31 days"),
    "mo": (("d",), "a month is 28 to 31 days"),
}
```

`src/behemath/kernel/units.py`:

```python
"""Area D3: units of measure with exact factors (spec 5.2.1, 6 D3, 7, 9).

A unit string is an optional scale word and a blank, then terms joined by `/` or `·`
(`t/m3`, `kW·h`, `тыс t`): each term a unit name with an optional exponent (`m2`, `m^-1`,
`m²`). A `·` after a `/` is refused as ambiguous (`W/m2·K`: write `W/m2/K`). Three capital
letters that are no unit name are a currency (`USD`); converting between currencies, or between
dimensions, needs a bridge factor. Celsius and Fahrenheit are affine and stand alone only.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import check_size
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import (
    SCALES,
    SPACES,
    Locale,
    Num,
    scan_number,
    scan_suffix,
)
from behemath.kernel.trace import Trace
from behemath.kernel.unit_table import (
    AMBIGUOUS,
    AREA,
    ENERGY,
    LENGTH,
    MASS,
    POWER,
    PREFIXES,
    PRESSURE,
    TEMPERATURE,
    TIME,
    UNITS,
    VOLUME,
    Dims,
    UnitDef,
)

MAX_UNIT_EXPONENT = 12
MAX_FACTORS = 8
_CURRENCY = re.compile(r"[A-Z]{3}")
_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
_NAME_EXTRA = "°℃℉_"
_JOINERS = "/·"
_BASE_SYMBOLS = {"mass": "kg", "length": "m", "time": "s", "temperature": "K"}
_DIMENSION_NAMES: Mapping[Dims, str] = {
    (): "a pure number",
    MASS: "mass",
    LENGTH: "length",
    AREA: "area",
    VOLUME: "volume",
    TIME: "time",
    TEMPERATURE: "temperature",
    ENERGY: "energy",
    POWER: "power",
    PRESSURE: "pressure",
    (("length", -3), ("mass", 1)): "density",
    (("length", 1), ("time", -1)): "speed",
}


def _dims(mapping: Mapping[str, int]) -> Dims:
    return tuple(sorted((k, v) for k, v in mapping.items() if v))


def _combine(a: Dims, b: Dims, k: int = 1) -> Dims:
    total = dict(a)
    for base, exponent in b:
        total[base] = total.get(base, 0) + k * exponent
    return _dims(total)


def _scale(a: Dims, k: int) -> Dims:
    return _dims({base: exponent * k for base, exponent in a})


def describe(dims: Dims) -> str:
    """A dimension in words: `mass`, `volume`, `money in KZT`, or its SI unit."""
    if dims in _DIMENSION_NAMES:
        return _DIMENSION_NAMES[dims]
    if len(dims) == 1 and dims[0][0].startswith("¤") and dims[0][1] == 1:
        return f"money in {dims[0][0][1:]}"
    return "a quantity in " + _si_text(dims)


def _si_text(dims: Dims) -> str:
    terms = [(_BASE_SYMBOLS.get(base, base.lstrip("¤")), exponent) for base, exponent in dims]
    return _terms_text(terms)


def _terms_text(terms: Sequence[tuple[str, int]]) -> str:
    def one(name: str, exponent: int) -> str:
        return name if exponent == 1 else f"{name}{exponent}"

    top = [one(n, e) for n, e in terms if e > 0]
    bottom = [one(n, -e) for n, e in terms if e < 0]
    text = "·".join(top) if top else ("1" if bottom else "")
    return text + "".join("/" + b for b in bottom)


# --- unit names --------------------------------------------------------------------------------


def _ambiguous(name: str, options: Sequence[str], why: str) -> InvalidInput:
    return InvalidInput(
        f"ambiguous unit `{name}`: {why}", hint="write " + " or ".join(f"`{o}`" for o in options)
    )


def lookup(name: str) -> UnitDef:
    """A unit name (with an optional SI prefix) as its definition."""
    if name in UNITS:
        return UNITS[name]
    if name in AMBIGUOUS:
        options, why = AMBIGUOUS[name]
        raise _ambiguous(name, options, why)
    for prefix, size in PREFIXES.items():
        rest = name[len(prefix) :]
        if not name.startswith(prefix) or not rest:
            continue
        if rest in UNITS and prefix in UNITS[rest].prefixes:
            base = UNITS[rest]
            return UnitDef(base.factor * size, base.dims)
        if rest in AMBIGUOUS:
            options, why = AMBIGUOUS[rest]
            if all(prefix in UNITS[o].prefixes for o in options):
                raise _ambiguous(name, [prefix + o for o in options], why)
    if _CURRENCY.fullmatch(name):
        return UnitDef(Fraction(1), (("¤" + name, 1),))
    raise InvalidInput(
        f"unknown unit `{name}`",
        hint="units are written like t, kg, m3, bbl, l, kWh, MJ, Pa, °C, h; "
        "a currency is a three-letter code such as USD",
    )


# --- unit strings ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Term:
    name: str
    exponent: int
    factor: Fraction  # of the named unit, exponent 1
    dims: Dims  # of the named unit, exponent 1


@dataclass(frozen=True)
class Unit:
    text: str
    terms: tuple[Term, ...]
    scale: Fraction = Fraction(1)  # a leading scale word: тыс t
    offset: Fraction = Fraction(0)

    @property
    def factor(self) -> Fraction:
        result = self.scale
        for term in self.terms:
            result *= term.factor**term.exponent
        return result

    @property
    def dims(self) -> Dims:
        result: Dims = ()
        for term in self.terms:
            result = _combine(result, term.dims, term.exponent)
        return result


def _is_name_char(ch: str) -> bool:
    return ch.isalpha() or ch in _NAME_EXTRA


def _scan_term(text: str, pos: int) -> tuple[str, int, int]:
    """(name, exponent, end) of the term at `pos`; raises when there is none."""
    end = pos
    while end < len(text) and _is_name_char(text[end]):
        end += 1
    name = text[pos:end]
    if not name:
        raise InvalidInput(
            f"a unit name is missing at `{text[pos : pos + 10]}`", hint="write units like `t/m3`"
        )
    exponent_end = end
    if text[end : end + 1] == "^":
        exponent_end = end + 1
        if text[exponent_end : exponent_end + 1] == "-":
            exponent_end += 1
    digits_start = exponent_end
    while exponent_end < len(text) and (
        text[exponent_end].isdigit() or text[exponent_end] in "⁰¹²³⁴⁵⁶⁷⁸⁹⁻"
    ):
        exponent_end += 1
    raw = text[end:exponent_end].lstrip("^").translate(_SUPERSCRIPTS)
    if exponent_end == digits_start and exponent_end > end:
        raise InvalidInput(f"`{text[pos:exponent_end]}` has no exponent", hint="write `m^2`")
    exponent = 1
    if raw:
        if not re.fullmatch(r"-?[0-9]+", raw):
            raise InvalidInput(f"bad exponent in `{text[pos:exponent_end]}`", hint="write `m^2`")
        exponent = int(raw)
        if exponent == 0 or abs(exponent) > MAX_UNIT_EXPONENT:
            raise InvalidInput(
                f"bad exponent in `{text[pos:exponent_end]}`",
                hint=f"a unit exponent is a whole number from 1 to {MAX_UNIT_EXPONENT}, or minus",
            )
    return name, exponent, exponent_end


def _unit_end(text: str, pos: int) -> int:
    """Where the unit expression that starts at `pos` ends (no blank inside)."""
    end = pos
    while end < len(text):
        _, _, end = _scan_term(text, end)
        if end + 1 < len(text) and text[end] in _JOINERS and _is_name_char(text[end + 1]):
            end += 1
            continue
        break
    return end


def _parse_terms(text: str) -> tuple[Term, ...]:
    terms: list[Term] = []
    pos, sign, divided = 0, 1, False
    while True:
        name, exponent, pos = _scan_term(text, pos)
        unit = lookup(name)
        terms.append(Term(name, sign * exponent, unit.factor, unit.dims))
        if unit.offset and (len(text) != pos or terms[:-1] or exponent != 1):
            raise InvalidInput(
                f"`{name}` cannot be part of a compound unit",
                hint="Celsius and Fahrenheit have an offset; use K in compound units",
            )
        if pos == len(text):
            return tuple(terms)
        joiner = text[pos]
        if joiner not in _JOINERS:
            raise InvalidInput(
                f"unexpected `{joiner}` in the unit `{text}`",
                hint="join units with `/` or `·` and no blanks: `t/m3`, `kW·h`",
            )
        if joiner == "·" and divided:
            raise InvalidInput(
                f"ambiguous unit `{text}`: `·` after `/`",
                hint="write every divisor with its own `/`: `W/m2/K`",
            )
        divided = divided or joiner == "/"
        sign = -1 if joiner == "/" else 1
        pos += 1


def parse_unit(text: str) -> Unit:
    """A unit string from `from`, `to` or a factor."""
    body = text.strip()
    scale = Fraction(1)
    for word in sorted(SCALES, key=len, reverse=True):
        if body.startswith(word) and (len(body) == len(word) or body[len(word)] in SPACES):
            scale = Fraction(SCALES[word])
            body = body[len(word) :].strip()
            break
    if not body:
        if scale == 1:
            raise InvalidInput("empty unit", hint="write a unit such as `t` or `m3`")
        return Unit(text.strip(), (), scale)
    if any(ch in SPACES or ch.isspace() for ch in body):
        raise InvalidInput(
            f"unit `{body}` has a blank inside", hint="write it without blanks: `t/m3`, `kW·h`"
        )
    terms = _parse_terms(body)
    offset = Fraction(0)
    if len(terms) == 1 and terms[0].exponent == 1:
        offset = lookup(terms[0].name).offset
        if offset and scale != 1:
            raise InvalidInput(
                f"`{terms[0].name}` cannot take a scale word", hint="write the temperature alone"
            )
    return Unit(text.strip(), terms, scale, offset)


def parse_quantity(text: str, locale: Locale, name: str) -> tuple[Fraction, Unit]:
    """`0.85 t/m3`: a number with a unit, as given in `factors`."""
    body = text.strip()
    if not body or not body[0].isdigit():
        raise InvalidInput(
            f"`{name}`: not a quantity: {text!r}", hint="write a number and a unit: `0.85 t/m3`"
        )
    value, end = scan_number(body, 0, locale)
    multiplier, end = scan_suffix(body, end)
    rest = body[end:].strip()
    if not rest:
        raise InvalidInput(
            f"`{name}` has no unit",
            hint="a factor needs a unit, as in `0.85 t/m3` or `510 KZT/USD`",
        )
    return value * multiplier, parse_unit(rest)


# --- convert -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Factor:
    name: str
    value: Fraction  # in SI units of its dimension
    dims: Dims
    text: str


def factor_of(name: str, text: str, locale: Locale) -> Factor:
    value, unit = parse_quantity(text, locale, f"factors.{name}")
    if unit.offset:
        raise InvalidInput(f"`factors.{name}` cannot be a temperature", hint="use a ratio")
    if value <= 0:
        raise InvalidInput(f"`factors.{name}` must be above 0", hint="a factor is a positive ratio")
    if not unit.dims:
        raise InvalidInput(
            f"`factors.{name}` bridges nothing", hint="a factor needs a unit such as t/m3"
        )
    return Factor(name, value * unit.factor, unit.dims, text.strip())


def _missing(source: Unit, target: Unit) -> MathError:
    need = _combine(target.dims, source.dims, -1)
    density = (("length", -3), ("mass", 1))
    currencies = [base[1:] for base, _ in need if base.startswith("¤")]
    if need in (density, _scale(density, -1)):
        what, example = "a density", '{"density": "0.85 t/m3"}'
    elif len(need) == 2 and len(currencies) == 2:
        top = next(base[1:] for base, e in need if e > 0)
        bottom = next(base[1:] for base, e in need if e < 0)
        what, example = "an exchange rate", f'{{"rate": "<number> {top}/{bottom}"}}'
    else:
        what = f"a factor in {target.text}/{source.text}"
        example = f'{{"factor": "<number> {target.text}/{source.text}"}}'
    return MathError(
        f"cannot convert {describe(source.dims)} ({source.text}) to {describe(target.dims)} "
        f"({target.text}) without {what}",
        hint=f"pass it in factors, e.g. {example}",
    )


def _bridge(source: Unit, target: Unit, factors: Sequence[Factor]) -> list[tuple[Factor, int]]:
    """The fewest factors, each used once forwards (1) or inverted (-1), that turn the
    source dimension into the target's; refused when two different choices fit."""
    need = _combine(target.dims, source.dims, -1)
    if not need:
        return []
    for size in range(1, len(factors) + 1):
        found: list[list[tuple[Factor, int]]] = []
        for chosen in itertools.combinations(factors, size):
            for signs in itertools.product((1, -1), repeat=size):
                total: Dims = ()
                for factor, k in zip(chosen, signs, strict=True):
                    total = _combine(total, factor.dims, k)
                if total == need:
                    found.append(list(zip(chosen, signs, strict=True)))
        if len(found) == 1:
            return found[0]
        if found:
            names = [" and ".join(f.name for f, _ in way) for way in found]
            raise InvalidInput(
                "the factors bridge the units in more than one way: " + "; ".join(names),
                hint="pass only the factors this conversion needs",
            )
    raise _missing(source, target)


@dataclass
class Converted:
    value: Num
    used: list[str] = field(default_factory=list)


def convert(
    value: Num,
    source: Unit,
    target: Unit,
    factors: Sequence[Factor],
    limits: Limits,
    trace: Trace | None,
) -> Converted:
    """`value` in `source` expressed in `target`, through the bridge factors it needs."""
    if (source.offset or target.offset) and source.dims != target.dims:
        raise MathError(
            f"cannot convert {describe(source.dims)} ({source.text}) to "
            f"{describe(target.dims)} ({target.text})",
            hint="a temperature converts only to another temperature",
        )
    steps = 0

    def step(op: str, inputs: list[Num], result: Num, note: str) -> None:
        nonlocal steps
        steps += 1
        if trace is not None:
            trace.add(op, inputs, result, note)

    exact = value.exact
    x = value.value
    if source.offset:
        shifted = x + source.offset
        step(
            "add",
            [Num(x, exact), Num(source.offset)],
            Num(shifted, exact),
            f"{source.text} to the absolute scale",
        )
        x = shifted
    if source.factor != 1:
        scaled = x * source.factor
        step(
            "multiply",
            [Num(x, exact), Num(source.factor)],
            Num(scaled, exact),
            f"{source.text} in SI units",
        )
        x = scaled
    used = _bridge(source, target, factors)
    for factor, k in used:
        bridged = x * factor.value if k == 1 else x / factor.value
        step(
            "multiply" if k == 1 else "divide",
            [Num(x, exact), Num(factor.value)],
            Num(bridged, exact),
            f"{factor.name} {factor.text}",
        )
        x = bridged
    if target.factor != 1:
        scaled = x / target.factor
        step(
            "divide",
            [Num(x, exact), Num(target.factor)],
            Num(scaled, exact),
            f"SI units in {target.text}",
        )
        x = scaled
    if target.offset:
        shifted = x - target.offset
        step(
            "subtract",
            [Num(x, exact), Num(target.offset)],
            Num(shifted, exact),
            f"the absolute scale in {target.text}",
        )
        x = shifted
    if steps == 0:
        step("value", [Num(x, exact)], Num(x, exact), f"{source.text} is {target.text}")
    check_size(x, limits)
    return Converted(Num(x, exact), [f.name for f, _ in used])


# --- calculate-units ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Quantity:
    value: Fraction  # in the unit `terms` spell
    terms: tuple[Term, ...]
    exact: bool = True
    offset: Fraction = Fraction(0)  # a lone Celsius or Fahrenheit temperature

    @property
    def factor(self) -> Fraction:
        result = Fraction(1)
        for term in self.terms:
            result *= term.factor**term.exponent
        return result

    @property
    def dims(self) -> Dims:
        result: Dims = ()
        for term in self.terms:
            result = _combine(result, term.dims, term.exponent)
        return result

    @property
    def text(self) -> str:
        return _terms_text([(t.name, t.exponent) for t in self.terms])


def _merge(
    left: tuple[Term, ...], right: tuple[Term, ...], k: int
) -> tuple[tuple[Term, ...], Fraction]:
    """left x right^k as terms, and the multiplier that rewrites right's terms into left's:
    the same name adds exponents; a term of the same dimension is converted into left's."""
    terms = list(left)
    multiplier = Fraction(1)
    for term in right:
        exponent = term.exponent * k
        for i, mine in enumerate(terms):
            if mine.name == term.name or mine.dims == term.dims:
                multiplier *= (term.factor / mine.factor) ** exponent
                terms[i] = Term(mine.name, mine.exponent + exponent, mine.factor, mine.dims)
                break
        else:
            terms.append(Term(term.name, exponent, term.factor, term.dims))
    return tuple(t for t in terms if t.exponent), multiplier


def _bounded(terms: tuple[Term, ...]) -> tuple[Term, ...]:
    for term in terms:
        if abs(term.exponent) > MAX_UNIT_EXPONENT:
            raise InvalidInput(
                f"the unit {term.name}^{term.exponent} has too large an exponent",
                hint=f"a unit exponent is at most {MAX_UNIT_EXPONENT}; raise pure numbers instead",
            )
    return terms


class _QuantityParser:
    """Recursive descent over `+ - * / ^ ( )`; operands are numbers with an optional unit
    written directly after them (`120 t`, `0.85 t/m3`). Evaluates as it parses, left to right,
    so the trace is in evaluation order."""

    def __init__(self, text: str, locale: Locale, limits: Limits, trace: Trace | None) -> None:
        self.text = text
        self.locale = locale
        self.limits = limits
        self.trace = trace
        self.pos = 0
        self.first: Quantity | None = None  # the first operand that carries a unit
        self.operands = 0
        self.steps = 0

    # -- scanning ---------------------------------------------------------------------------

    def blank(self) -> None:
        while self.pos < len(self.text) and (
            self.text[self.pos] in SPACES or self.text[self.pos].isspace()
        ):
            self.pos += 1

    def peek(self) -> str:
        self.blank()
        if self.pos >= len(self.text):
            return ""
        if self.text.startswith("**", self.pos):
            return "^"
        ch = self.text[self.pos]
        if ch in "xXхХ" and self.after_operand and not self.letter_follows():
            return "*"
        return {"−": "-", "×": "*", "·": "*", "÷": "/"}.get(ch, ch)

    def letter_follows(self) -> bool:
        nxt = self.text[self.pos + 1 : self.pos + 2]
        return bool(nxt) and _is_name_char(nxt)

    def take(self) -> str:
        op = self.peek()
        self.pos += 2 if self.text.startswith("**", self.pos) else 1
        self.after_operand = False
        return op

    after_operand = False

    def error(self, message: str, hint: str) -> InvalidInput:
        return InvalidInput(f"{message} at position {self.pos + 1}", hint=hint)

    # -- grammar ----------------------------------------------------------------------------

    def parse(self) -> Quantity:
        if len(self.text) > self.limits.max_expression_chars:
            raise LimitExceeded(
                "expression is too long",
                hint=f"{len(self.text)} characters, the limit is "
                f"{self.limits.max_expression_chars}",
            )
        try:
            result = self.expression(0)
        except RecursionError:
            raise self.too_deep() from None
        if self.peek():
            raise self.error(
                f"unexpected `{self.text[self.pos]}`",
                "write numbers with units joined by + - * / ^ and parentheses",
            )
        if self.operands == 0:
            raise InvalidInput(
                "empty expression", hint="write an expression such as `120 t + 500 kg`"
            )
        return result

    def too_deep(self) -> LimitExceeded:
        return LimitExceeded(
            "expression is nested too deeply",
            hint=f"simplify the nesting (the limit is {self.limits.max_depth})",
        )

    def expression(self, depth: int) -> Quantity:
        if depth > self.limits.max_depth:
            raise self.too_deep()
        acc = self.term(depth)
        while self.peek() in ("+", "-"):
            op = self.take()
            acc = self.add(acc, self.term(depth), op)
        return acc

    def term(self, depth: int) -> Quantity:
        acc = self.unary(depth)
        while self.peek() in ("*", "/"):
            op = self.take()
            acc = self.multiply(acc, self.unary(depth), 1 if op == "*" else -1)
        return acc

    def unary(self, depth: int) -> Quantity:
        if self.peek() in ("+", "-"):
            op = self.take()
            operand = self.unary(depth + 1)
            if op == "+":
                return operand
            self.no_offset(operand)
            result = Quantity(-operand.value, operand.terms, operand.exact)
            self.record("negate", [operand], result)
            return result
        base = self.atom(depth)
        if self.peek() == "^":
            self.take()
            base = self.power(base, self.unary(depth + 1))
        return base

    def atom(self, depth: int) -> Quantity:
        ch = self.peek()
        if ch == "(":
            self.take()
            inner = self.expression(depth + 1)
            if self.peek() != ")":
                raise self.error("unbalanced parentheses: `(` is never closed", "add the `)`")
            self.take()
            self.after_operand = True
            return inner
        if ch and ch.isdigit():
            return self.quantity()
        if not ch:
            raise self.error("an operand is missing at the end", "finish the expression")
        if _is_name_char(ch):
            end = self.pos
            while end < len(self.text) and _is_name_char(self.text[end]):
                end += 1
            raise self.error(
                f"`{self.text[self.pos : end]}` stands alone",
                "a unit follows a number directly (`120 t`, `1 h`); "
                "calculate-units has no variables or functions",
            )
        raise self.error(f"unexpected `{self.text[self.pos]}`", "write a number or `(`")

    def quantity(self) -> Quantity:
        value, end = scan_number(self.text, self.pos, self.locale)
        word_start = end + 1 if end < len(self.text) and self.text[end] in SPACES else end
        word_end = word_start
        while word_end < len(self.text) and _is_name_char(self.text[word_end]):
            word_end += 1
        word = self.text[word_start:word_end]
        if not (word in UNITS and word not in SCALES):  # `5 K` is kelvin here, not 5 thousand
            multiplier, end = scan_suffix(self.text, end)
            value *= multiplier
        start = end + 1 if end < len(self.text) and self.text[end] in SPACES else end
        terms: tuple[Term, ...] = ()
        offset = Fraction(0)
        if (
            start < len(self.text)
            and _is_name_char(self.text[start])
            and not (
                self.text[start] in "xXхХ"
                and not _is_name_char(self.text[start + 1 : start + 2] or " ")
            )
        ):
            unit_end = _unit_end(self.text, start)
            unit = parse_unit(self.text[start:unit_end])
            terms, offset, end = unit.terms, unit.offset, unit_end
            value *= unit.scale
        self.pos = end
        self.after_operand = True
        self.operands += 1
        result = Quantity(value, terms, True, offset)
        if terms and self.first is None:
            self.first = result
        return result

    # -- arithmetic -------------------------------------------------------------------------

    def record(self, op: str, inputs: Sequence[Quantity], result: Quantity) -> None:
        self.steps += 1
        check_size(result.value, self.limits)
        if self.trace is not None:
            self.trace.add(
                op,
                [Num(q.value, q.exact) for q in inputs],
                Num(result.value, result.exact),
                note=result.text or None,
            )

    def no_offset(self, *operands: Quantity) -> None:
        for q in operands:
            if q.offset:
                raise InvalidInput(
                    f"a temperature in {q.text} cannot take part in arithmetic",
                    hint="write temperatures in K for arithmetic (a difference of 10 °C is "
                    "10 K), or use convert",
                )

    def convert_into(self, q: Quantity, terms: tuple[Term, ...]) -> Quantity:
        target = Quantity(Fraction(0), terms)
        if q.terms == terms or q.factor == target.factor:
            return Quantity(q.value, terms, q.exact)
        result = Quantity(q.value * q.factor / target.factor, terms, q.exact)
        self.steps += 1
        if self.trace is not None:
            self.trace.add(
                "convert",
                [Num(q.value, q.exact)],
                Num(result.value, result.exact),
                note=f"{q.text} to {result.text}",
            )
        return result

    def add(self, left: Quantity, right: Quantity, op: str) -> Quantity:
        self.no_offset(left, right)
        if left.dims != right.dims:
            raise MathError(
                f"cannot {'add' if op == '+' else 'subtract'} {describe(right.dims)} "
                f"({right.text or 'a number'}) {'to' if op == '+' else 'from'} "
                f"{describe(left.dims)} ({left.text or 'a number'})",
                hint="only quantities of the same dimension add up; check the units",
            )
        terms = left.terms or right.terms
        a, b = self.convert_into(left, terms), self.convert_into(right, terms)
        value = a.value + b.value if op == "+" else a.value - b.value
        result = Quantity(value, terms, a.exact and b.exact)
        self.record("add" if op == "+" else "subtract", [a, b], result)
        return result

    def multiply(self, left: Quantity, right: Quantity, k: int) -> Quantity:
        self.no_offset(left, right)
        if k == -1 and right.value == 0:
            raise MathError("division by zero", hint="the divisor is 0")
        terms, multiplier = _merge(left.terms, right.terms, k)
        terms = _bounded(terms)
        if multiplier != 1:
            moved = right.value * multiplier ** (1 if k == 1 else -1)
            self.steps += 1
            if self.trace is not None:
                self.trace.add(
                    "convert",
                    [Num(right.value, right.exact)],
                    Num(moved, right.exact),
                    note=f"{right.text} into the units of {left.text}",
                )
            right = Quantity(moved, right.terms, right.exact)
        value = left.value * right.value if k == 1 else left.value / right.value
        result = Quantity(value, terms, left.exact and right.exact)
        self.record("multiply" if k == 1 else "divide", [left, right], result)
        return result

    def power(self, base: Quantity, exponent: Quantity) -> Quantity:
        self.no_offset(base, exponent)
        if exponent.terms or exponent.value.denominator != 1:
            raise InvalidInput(
                "a power in calculate-units must be a whole number without a unit",
                hint="use calculate for roots and fractional powers",
            )
        n = exponent.value.numerator
        if abs(n) > self.limits.max_exponent:
            raise LimitExceeded(
                "exponent is too large", hint=f"the limit is {self.limits.max_exponent}"
            )
        bits = max(base.value.numerator.bit_length(), base.value.denominator.bit_length())
        if bits * abs(n) * 100 > self.limits.max_digits * 333:
            raise LimitExceeded(
                "a value has too many digits", hint=f"the limit is {self.limits.max_digits} digits"
            )
        if base.value == 0 and n < 0:
            raise MathError("division by zero", hint="0 cannot be raised to a negative power")
        terms = _bounded(
            tuple(Term(t.name, t.exponent * n, t.factor, t.dims) for t in base.terms if n)
        )
        result = Quantity(base.value**n, terms, base.exact)
        self.record("power", [base, exponent], result)
        return result


def calculate_units(
    expression: str,
    target: Unit | None,
    locale: Locale,
    limits: Limits,
    trace: Trace | None,
) -> tuple[Num, str]:
    """The value of `expression` and the unit it is written in: `target`, else the first
    operand's unit when the dimension matches, else a unit among the result's terms of that
    dimension, else the product of the terms; a pure number has no unit."""
    parser = _QuantityParser(expression, locale, limits, trace)
    result = parser.parse()
    if target is not None:
        source = Unit(result.text, result.terms, Fraction(1), result.offset)
        if source.dims != target.dims:
            raise MathError(
                f"the result is {describe(result.dims)} ({result.text or 'a number'}), "
                f"not {describe(target.dims)} ({target.text})",
                hint="pass a `to` unit of the same dimension",
            )
        converted = convert(Num(result.value, result.exact), source, target, [], limits, None)
        if converted.value.value != result.value or source.text != target.text:
            parser.steps += 1
            if trace is not None:
                trace.add(
                    "convert",
                    [Num(result.value, result.exact)],
                    converted.value,
                    note=f"{result.text} to {target.text}",
                )
        return converted.value, target.text
    if not result.dims:
        if result.terms:
            plain = Quantity(result.value * result.factor, (), result.exact)
            parser.steps += 1
            if trace is not None:
                trace.add(
                    "convert",
                    [Num(result.value, result.exact)],
                    Num(plain.value, plain.exact),
                    note=f"{result.text} is a pure number",
                )
            result = plain
        if parser.steps == 0 and trace is not None:
            trace.add("value", [Num(result.value)], Num(result.value, result.exact))
        return Num(result.value, result.exact), ""
    chosen: tuple[Term, ...] = result.terms
    if parser.first is not None and parser.first.dims == result.dims:
        chosen = parser.first.terms
    else:
        for term in result.terms:
            if term.dims == result.dims:
                chosen = (Term(term.name, 1, term.factor, term.dims),)
                break
    final = parser.convert_into(result, chosen)
    if parser.steps == 0 and trace is not None:
        trace.add("value", [Num(final.value)], Num(final.value, final.exact), note=final.text)
    return Num(final.value, final.exact), (final.text if not result.offset else result.text)
```

- [ ] **Step 4: Run the tests and the checks**

Run: `uv run pytest tests/kernel/test_units.py && uv run ruff check src tests && uv run mypy`
Expected: all 105 cases pass; ruff and mypy clean.

- [ ] **Step 5:** Leave the work uncommitted and report; the controller records it.

---

### Task 6: The two unit verbs on both surfaces

**Files:**
- Create: `src/behemath/operations/units.py`
- Modify: `src/behemath/catalogue.py`, `src/behemath/operations/health.py`, `pyproject.toml`, `tests/test_run.py`, `tests/test_cli.py`, `tests/test_health.py`
- Test: `tests/test_operations_units.py`

**Interfaces:**
- Consumes: Task 5; `Call`, `CommonArgs`, `Number`, `ValueResult`.
- Produces: `behemath.operations.units`: `ConvertArgs(value: Number, from_: str (alias "from"), to: str, factors: dict[str, str] = {} (max 8))`, `ConvertResult(ValueResult)` + `unit: str | None`, `factors_used: list[str] | None`; `CalculateUnitsArgs(expression: str, to: str | None = None)`, `CalculateUnitsResult(ValueResult)` + `unit: str | None`; handlers `convert_op`, `calculate_units_op`. Success documents: `value`, `exact`, `formatted` (with the unit appended after a blank when there is one), `unit`, and for `convert` `factors_used`.

- [ ] **Step 1: Write the failing tests** — `tests/test_operations_units.py`:

```python
from typing import Any

import pytest

from behemath.config import Settings
from behemath.run import SchemaError, execute

S = Settings()


def ok(name: str, **args: Any) -> dict[str, Any]:
    doc, code = execute(name, args, S)
    assert code == 0, doc
    return doc


def fail(name: str, **args: Any) -> tuple[str, int, dict[str, Any]]:
    doc, code = execute(name, args, S)
    assert doc["ok"] is False, doc
    return doc["error"]["code"], code, doc["error"]


def test_convert_document() -> None:
    assert ok("convert", value=1, **{"from": "bbl", "to": "l"}) == {
        "ok": True,
        "value": "158.987294928",
        "exact": True,
        "formatted": "158.987294928 l",
        "unit": "l",
        "factors_used": [],
    }
    doc = ok(
        "convert",
        value="1 000",
        factors={"density": "0,85 t/m3"},
        locale="ru",
        **{"from": "bbl", "to": "t"},
    )
    assert (doc["value"], doc["formatted"], doc["factors_used"]) == (
        "135.1392006888",
        "135,1392006888 t",
        ["density"],
    )


def test_convert_inexact_and_temperature() -> None:
    doc = ok("convert", value=1, **{"from": "psi", "to": "Pa"})
    assert (doc["value"], doc["exact"]) == ("6894.757293", False)
    assert ok("convert", value=100, **{"from": "°C", "to": "°F"})["value"] == "212"
    assert ok("convert", value=-40, **{"from": "°F", "to": "°C"})["formatted"] == "-40 °C"


def test_convert_currency_needs_a_rate() -> None:
    code, exit_code, error = fail("convert", value=100, **{"from": "USD", "to": "KZT"})
    assert (code, exit_code) == ("math_error", 12)
    assert "exchange rate" in error["message"] and "KZT/USD" in error["hint"]
    assert (
        ok("convert", value=100, factors={"rate": "510 KZT/USD"}, **{"from": "USD", "to": "KZT"})[
            "value"
        ]
        == "51000"
    )


def test_calculate_units_document() -> None:
    assert ok("calculate-units", expression="120 t + 500 kg") == {
        "ok": True,
        "value": "120.5",
        "exact": True,
        "formatted": "120.5 t",
        "unit": "t",
    }
    doc = ok("calculate-units", expression="1,5 т + 500 кг", locale="ru", to="кг")
    assert (doc["value"], doc["formatted"], doc["unit"]) == ("2000", "2 000 кг", "кг")
    doc = ok("calculate-units", expression="6 m / 200 cm")
    assert (doc["formatted"], doc["unit"]) == ("3", "")


@pytest.mark.parametrize(
    ("name", "args", "code", "exit_code"),
    [
        ("convert", {"value": 1, "from": "m3", "to": "t"}, "math_error", 12),
        ("convert", {"value": 1, "from": "Gcal", "to": "GJ"}, "invalid_input", 11),
        ("convert", {"value": "lots", "from": "m", "to": "km"}, "invalid_input", 11),
        (
            "convert",
            {"value": 1, "from": "m", "to": "km", "factors": {"f": "5"}},
            "invalid_input",
            11,
        ),
        ("calculate-units", {"expression": "1 t + 1 m"}, "math_error", 12),
        ("calculate-units", {"expression": "1 t", "to": "m"}, "math_error", 12),
        ("calculate-units", {"expression": "1 ton"}, "invalid_input", 11),
        ("calculate-units", {"expression": "(2 m)^100000"}, "limit_exceeded", 13),
    ],
)
def test_error_codes(name: str, args: dict[str, Any], code: str, exit_code: int) -> None:
    got, exit_got, _ = fail(name, **args)
    assert (got, exit_got) == (code, exit_code)


def test_convert_digit_limit() -> None:
    from behemath.kernel.limits import Limits

    tight = Settings(limits=Limits(max_digits=200))
    args = {"value": "1" + "0" * 150, "from": "Tm^12", "to": "nm^12"}  # 10^150 * 10^252
    doc, code = execute("convert", args, tight)
    assert (doc["error"]["code"], code) == ("limit_exceeded", 13)


def test_schema_problems() -> None:
    for args, word in [
        ({"value": 1, "to": "m"}, "from"),
        (
            {"value": 1, "from": "m", "to": "km", "factors": {str(i): "1 m/s" for i in range(9)}},
            "factors",
        ),
        ({"expression": 5}, "expression"),
    ]:
        name = "calculate-units" if "expression" in args else "convert"
        with pytest.raises(SchemaError) as caught:
            execute(name, args, S)
        assert word in caught.value.detail


def test_steps() -> None:
    doc = ok("convert", value=100, steps=True, **{"from": "°C", "to": "°F"})
    assert doc["steps"] == [
        {
            "n": 1,
            "op": "add",
            "inputs": ["100", "273.15"],
            "result": "373.15",
            "note": "°C to the absolute scale",
        },
        {
            "n": 2,
            "op": "divide",
            "inputs": ["373.15", "0.555556"],
            "result": "671.67",
            "note": "SI units in °F",
        },
        {
            "n": 3,
            "op": "subtract",
            "inputs": ["671.67", "459.67"],
            "result": "212",
            "note": "the absolute scale in °F",
        },
    ]
    doc = ok("calculate-units", expression="120 t + 500 kg", steps=True)
    assert doc["steps"] == [
        {"n": 1, "op": "convert", "inputs": ["500"], "result": "0.5", "note": "kg to t"},
        {"n": 2, "op": "add", "inputs": ["120", "0.5"], "result": "120.5", "note": "t"},
    ]
```

Shared tests (relative edits):
- `tests/test_run.py`, `test_catalogue_shape`: insert directly after `"simple-interest",` the lines `"convert",` and `"calculate-units",`; in the pinned assertion insert `"convert",` directly before `"health"`.
- `tests/test_cli.py`, `test_describe_manifest`: in the expected pinned list insert `"convert",` directly before `"health"`.
- `tests/test_health.py`: insert directly after the D2 line of Task 4: `{"area": "D3", "case": "1 bbl in l", "ok": True},`.

- [ ] **Step 2: Run them and see them fail**

Run: `uv run pytest tests/test_operations_units.py tests/test_run.py tests/test_cli.py tests/test_health.py`
Expected: FAIL — `KeyError: 'convert'` and the catalogue, pin and selftest assertions.

- [ ] **Step 3: Implement**

`src/behemath/operations/units.py`:

```python
"""Area D3: convert and calculate-units (spec 6 D3)."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from behemath.kernel.units import calculate_units, convert, factor_of, parse_unit
from behemath.operations.common import Call, CommonArgs, Number, ValueResult


def _with_unit(doc: dict[str, Any], unit: str) -> dict[str, Any]:
    if unit:
        doc["formatted"] = f"{doc['formatted']} {unit}"
    return {**doc, "unit": unit}


class ConvertArgs(CommonArgs):
    value: Number
    from_: str = Field(alias="from")
    to: str
    factors: dict[str, str] = Field(default_factory=dict, max_length=8)


class ConvertResult(ValueResult):
    unit: str | None = None
    factors_used: list[str] | None = None


def convert_op(args: ConvertArgs, call: Call) -> dict[str, Any]:
    value = call.number(args.value, "value")
    source = parse_unit(args.from_)
    target = parse_unit(args.to)
    factors = [factor_of(name, text, call.locale) for name, text in args.factors.items()]
    result = convert(value, source, target, factors, call.settings.limits, call.trace)
    doc = _with_unit(call.headline(result.value), target.text)
    doc["factors_used"] = result.used
    return doc


class CalculateUnitsArgs(CommonArgs):
    expression: str
    to: str | None = None


class CalculateUnitsResult(ValueResult):
    unit: str | None = None


def calculate_units_op(args: CalculateUnitsArgs, call: Call) -> dict[str, Any]:
    target = None if args.to is None else parse_unit(args.to)
    value, unit = calculate_units(
        args.expression, target, call.locale, call.settings.limits, call.trace
    )
    return _with_unit(call.headline(value), unit)
```

`src/behemath/catalogue.py`: add `units` to the `from behemath.operations import …` line; insert directly after the `"simple-interest"` entry added in Task 4:

```python
    Operation(
        "convert",
        "D3",
        "Convert a value between units exactly (bbl, t, m3, kWh, °C, ...); a density or "
        "exchange rate goes in factors.",
        units.ConvertArgs,
        units.ConvertResult,
        units.convert_op,
        {"value": 1000, "from": "bbl", "to": "t", "factors": {"density": "0.85 t/m3"}},
        pinned=True,
    ),
    Operation(
        "calculate-units",
        "D3",
        "Evaluate an expression of numbers with units (`120 t + 500 kg`) exactly; "
        "refuses incompatible dimensions.",
        units.CalculateUnitsArgs,
        units.CalculateUnitsResult,
        units.calculate_units_op,
        {"expression": "120 t + 500 kg"},
    ),
```

`src/behemath/operations/health.py`: add `from behemath.kernel.units import convert, parse_unit` directly after the `from behemath.kernel.tables.summary import aggregate` line (import order is checked by ruff); directly after the `_finance` function add

```python
def _units(call: Call) -> bool:
    one = Num(Fraction(1))
    result = convert(one, parse_unit("bbl"), parse_unit("l"), [], call.settings.limits, None)
    return result.value == Num(Fraction("158.987294928"))


```

and in `SELFTEST` directly after the D2 line: `("D3", "1 bbl in l", _units),`.

`pyproject.toml`: append `"behemath.kernel.units", "behemath.kernel.unit_table",` to `source_modules` of the contract `"sympy only in the worker (spec 10)"`.

- [ ] **Step 4: Run everything**

Run: `bash scripts/ci.sh`
Expected: everything passes, including `test_parity.py` and `test_mcp.py` for `convert` and `calculate-units` and `beheaxi conformance behemath` (the `from` option is `--from`, like `integrate`).

Manual check: `uv run behemath convert --value 100 --from "°C" --to "°F" --json` gives `"value": "212"`; `uv run behemath calculate-units --expression "1,5 т + 500 кг" --locale ru` prints `2 т`; `uv run behemath` lists `convert` starred among the pinned verbs.

- [ ] **Step 5:** Leave the work uncommitted and report; the controller records it.

---

## Ambiguities in the spec (for the owner)

- § 6 D3 "Currency codes are units only when a rate is given" while `calculate-units` takes no `factors`: read here as "a conversion between currencies needs a rate" (Decision 15); a rate inside the expression counts.
- § 6 D3 "the value in `to` (or the first operand's unit)" does not say what happens when the first operand's dimension differs from the result's (`10 km / 2 h`): Decision 19.
- § 6 D2 `loan-schedule` "a row per period … the last payment absorbs rounding" cannot both hold when the rounded payment repays the loan early (1 000 at 12 % over 360 months): Decision 5 ends the schedule early and says so.
- § 6 D2 says nothing about payment timing, the sign convention, or whether `periods` may be fractional: Decisions 1, 3, 9.
- § 6 D2 "irr … no sign change is a math error" is silent on several sign changes: Decision 11 (none or several rates → `math_error` naming them).
- § 5.2 reads `k` (any case) as the scale word 10³, so `5 K` is 5 000 in `calculate`, while § 6 D3 needs `K` for kelvin: Decision 18 makes the unit win in D3 only.
- § 6 lists `gal` with oil units without saying US or imperial: US (Decision 14), with `gal_imp` alongside.

## Self-review

| Requirement | Task | Test |
|---|---|---|
| § 6 D2 rates are % per period; cash flows period 0 first | 1, 4 | `test_npv_is_exact` (period 0 undiscounted), `test_npv` |
| `npv` → net present value | 1, 4 | `test_npv_is_exact`, `test_npv`, `test_npv_limits_and_speed` |
| `irr` → IRR in %; no sign change is a math error | 3, 4 | `test_one_sign_change`, `test_irrational_irr_has_50_right_digits`, `test_no_sign_change_is_a_math_error`, `test_error_codes[irr-…]` |
| `loan-schedule` payment, a row per period, totals, last payment absorbs rounding, balance exactly 0, `per_year` 12, `kind` | 2, 4 | `test_annuity_last_payment_absorbs_rounding`, `test_differentiated`, `test_every_schedule_ends_at_exactly_zero`, `test_loan_schedule_document` |
| money in `loan-schedule` rounded per `places` (default 2) | 2, 4 | `test_places_and_rounding_mode`, `test_loan_schedule_document` |
| `future-value` / `present-value` with optional `payment` | 1, 4 | `test_future_value`, `test_present_value`, `test_future_and_present_value` |
| `cagr` in % | 1, 4 | `test_cagr_exact_roots`, `test_cagr_inexact_to_50_digits`, `test_cagr` |
| `simple-interest` interest and total | 1, 4 | `test_simple_interest` (kernel and operation) |
| § 6 D3 `convert` value/from/to/factors, pinned | 5, 6 | `test_convert`, `test_bridges`, `test_convert_document`, `test_describe_manifest`, `test_catalogue_shape` |
| `calculate-units`, optional `to`, first operand's unit, incompatible dimensions a math error | 5, 6 | `test_calculate_units`, `test_calculate_units_ru_and_to`, `test_calculate_units_refusals`, `test_calculate_units_document` |
| own unit table, exact rational factors, ru/kk/en aliases | 5 | `test_exact_factors_by_definition`, `test_table_is_consistent`, `test_convert` (`м³`, `кВт·ч`, `тыс`) |
| mass, length, area, volume, time, energy, power, pressure, temperature (affine), count scales, oil units bbl t m3 l gal | 5 | `test_exact_factors_by_definition`, `test_temperature_is_affine`, `test_convert` |
| bridge in `factors` (density, rate); currency only with a rate; missing bridge = math error naming it | 5, 6 | `test_bridges`, `test_missing_bridge_is_a_math_error_naming_it`, `test_convert_currency_needs_a_rate` |
| § 5.1 rationals; leaving them (IRR, CAGR) at 50 digits | 1, 3 | `test_cagr_inexact_to_50_digits`, `test_irrational_irr_has_50_right_digits`, hostile-context tests |
| § 5.2 input numbers by locale; floats without error | 4, 6 | `test_npv` (ru), `test_loan_schedule_ru_differentiated_and_early_payoff`, `test_convert_document`, `test_parity.py` |
| § 5.2.1 refuse ambiguity; `x` multiplies in D2/D3; units only after a number | 5 | `test_refused_units`, `test_calculate_units` (`2 m x 3 m`), `test_calculate_units_refusals` (`abc + 1`) |
| § 5.3 canonical strings, `exact`, `formatted`, `places`, `rounding`, `numbers` | 4, 6 | operation tests; `test_parity.py` (`numbers: json`, `places: 2`) |
| § 7 one step per operation in evaluation order; trace from the computing code; last step = value | 1–6 | `test_npv_trace_…`, `test_fv_and_pv_traces`, `test_cagr_trace`, loan `test_trace`, `test_trace_ends_with_the_rate`, `test_convert_trace`, `test_calculate_units_trace`, `test_steps_end_at_the_value`, `test_steps`, `test_run.py::test_every_example_runs_and_fits_its_output_model` |
| § 7 at most 200 steps | 2 | long schedules are cut by `Trace` (`steps_truncated`), unchanged mechanism |
| § 8.1 `invalid_input` 11 / `math_error` 12 / `limit_exceeded` 13; schema errors exit 2 | 4, 6 | `test_error_codes` (both modules), `test_schema_problems` (both modules) |
| § 8.2/8.3 CLI and MCP from the catalogue, `--from` alias | 4, 6 | `test_parity.py`, `test_mcp.py`, conformance in `scripts/ci.sh` |
| § 9 limits: rows, exponent, digits, expression length, depth, output size | 1–6 | `test_npv_limits_and_speed`, `test_power_guards`, loan `test_refusals`/`test_largest_schedule_is_fast`, irr `test_limits`/`test_worst_cases_are_fast`, `test_calculate_units_limits`, `test_convert_digit_limit`, `test_loan_rows_respect_the_output_limit` |
| § 10 kernel pure, no pint, sympy not imported | 4, 6 | `lint-imports` (contracts extended), `test_health.py::test_health_does_not_import_sympy` |
| § 12 every operation: normal case, each error code, trace, ru and en | 4, 6 | `tests/test_operations_finance.py`, `tests/test_operations_units.py` |
| § 12 CLI `--json` = MCP document | 4, 6 | `test_parity.py` (catalogue examples) |
| `health` self-test one case per area | 4, 6 | `tests/test_health.py::test_health` (D2, D3 cases) |

- **Placeholder scan:** no "TBD", "TODO", "handle edge cases", "similar to Task N"; every test is written out; every code block is complete and was run (all six new test modules plus the existing suite, ruff, mypy strict and import-linter passed on a scratch copy of the tree (before the M2/M3 additions) plus these changes).
- **Type consistency:** `npv`/`future_value`/`present_value`/`cagr`/`irr` return `Num`; `simple_interest` returns `(interest, total)`; `loan_schedule` returns `LoanSchedule` whose `payment` is a `Num` and money fields are `Fraction`; `convert` returns `Converted(value: Num, used: list[str])`; `calculate_units` returns `(Num, str)`; handlers return `dict[str, Any]` and every result model accepts `ok: false`. Names used in later tasks (`per_period`, `_power`, `_step`, `guard_power`, `rational_root`, `parse_unit`, `factor_of`) are all defined in earlier tasks.
