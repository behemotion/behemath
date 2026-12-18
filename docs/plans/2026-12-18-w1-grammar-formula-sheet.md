# behemath W1 (grammar and formula sheet, v0.1.4) Implementation Plan

> **For agentic workers:** use skill `executing-plans` (subagent mode recommended, or inline mode) to implement this plan task by task — or, when continuing in a fresh session, first use `handoff` with target `self` to write a resume document, then resume with `act` on it. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** one function table for both evaluators, 22 new function names, `n!`, `°`/`deg`, e-notation, and `define` (a formula sheet) on `calculate`, released as `0.1.4`.

**Architecture:** `kernel/expr/functions.py` is the single table of names, arities and whole-number rules; the exact evaluator and the SymPy translator both read it. The tokenizer and parser gain three small pieces (`!`, a degree mark, an exponent on a number literal). Trigonometry is written on `decimal` in a new pure module, so `calculate` still imports neither SymPy nor mpmath. `define` is ordered by dependency and evaluated by one evaluator instance, so definitions pass 80-digit working values to each other and share one trace.

**Tech Stack:** Python ≥ 3.12, `fractions`, `decimal`, `math` (integers only), SymPy 1.14 inside `kernel/symbolic` only, pydantic, pytest. mpmath is used **in tests only**, as the oracle for 50-digit values.

**Spec:** `docs/specs/2026-12-18-behemath-expansion.md` §§ 5.1, 5.2, 13, 15 (extends `docs/specs/2026-12-14-behemath-design.md`). Executors read both.

## Global Constraints

- Functions available everywhere after the change: `sqrt abs min max round floor ceil trunc sign ln log log2 log10 exp root` · `sin cos tan asin acos atan sinh cosh tanh` · `factorial gcd lcm comb perm mod` · `sum mean` (two or more arguments). `round` stays refused in the symbolic verbs, as today.
- `log(x)` is the natural logarithm; `log(x; b)` is base `b`. `root(x; n)` is the real n-th root. `mod(a; b)` has the sign of `b`. There is no `mod` operator.
- `n!` is accepted after a number, a name or a closing parenthesis and means `factorial(n)`. `factorial`, `comb`, `perm` need non-negative whole arguments; `gcd`, `lcm` any whole numbers. `factorial(n)` obeys `max_digits`.
- Trigonometric arguments are radians. A number directly followed by `°` or `deg` is multiplied by π/180.
- In `calculate`, a trigonometric, logarithmic or exponential result is computed at 50 digits and is `exact: false`, except where the evaluator can prove it rational (`sin(0)`, `ln(1)`, `exp(0)`, `log(8; 2)`).
- **Existing calls keep their reading.** A name declared in `vars`, `for`, `by` or `values` wins over a function. `vars` refuses only the ten function names it refuses today (`sqrt abs min max round floor ceil ln log10 exp`) and the constants. In D1 a name that is new to D1 is a function only when `(` follows it.
- **`check` and the text form of `verify` do not change.** They keep today's ten function names and their own readings of `!`, `°` and number literals in free text.
- e-notation is a number literal everywhere a number is read (arguments, `vars`, table cells, expressions), except the free text `check` reads. A declared variable or symbol of that spelling wins. In D1 `1e3` is now 1000 (was `1 * e3`); the CHANGELOG says so.
- `define`: a cycle, a name that is also in `vars`, or a function or constant name is `invalid_input`. At most 200 definitions; each obeys `max_expression_chars`. `verify` and `calculate-units` do not take `define`.
- No `eval`, `exec`, `sympify` or `parse_expr`. Cold `behemath calculate "1+1" --json` imports neither SymPy nor mpmath. No floating point in `kernel/expr`.
- **`decimal` rule:** inside `kernel/expr` never use a `Decimal` operator (`-x`, `a * b`, `2 ** n`, `abs(x)`, `x % y`): they use the thread's 28-digit context. Use the methods of an explicit `Context` (`ctx.multiply`), `copy_negate()`, `copy_abs()`, `int(x)` and comparisons only.
- Version `0.1.4` (patch). All numbers in tests are invented.
- **No git write commands.** A hook blocks `git commit` for the controller and for subagents. Each task ends with the work left uncommitted in the worktree; the controller records it with the omp recipe (memory note `omp-commit-recipe`): `omp -p "$(cat <scratch>/p.txt)" < /dev/null`, prompt starting `/skill:land-clean`, naming the branch, "do NOT merge, push, delete or modify", the files and the message.
- Run tests with `uv run pytest <path> -q`. A task is done when its tests pass and `uv run ruff format --check && uv run ruff check && uv run mypy && uv run lint-imports` pass.

## Decisions this plan makes (the spec leaves them open; reported to the owner)

1. **`deg` as a word is read only by `calculate` and `verify` with `vars`** (non-symbolic mode), where `30 deg` was an error before. In the symbolic verbs only `°` is read, because `30 deg` there is `30 * deg` today and the spec allows one behaviour change in D1 (e-notation), not two.
2. **A signed exponent glued to the number is e-notation in D1 too**: `2e-3` is 0.002 (was `2*e - 3`). With any space (`2e - 3`, `2 e-3`) it stays the old reading. The CHANGELOG names both `1e3` and `2e-3`.
3. An exponent is at most 1000 in magnitude (as `check`'s `MAX_E`); beyond it the literal is `invalid_input`.
4. A non-whole or negative argument of `factorial`, `comb`, `perm`, `gcd`, `lcm` is `math_error`, as `sqrt(-1)` is. An argument that is not exact (`factorial(sqrt(2)^2)`) is refused too: it is not provably whole.
5. `5!!` is refused with a hint (`(5!)!`); it is neither the double factorial nor a silent reading.
6. Trigonometric arguments are at most 10^1000 in magnitude (`limit_exceeded` beyond). `tan` at an inexact argument whose cosine is below 10^-60 is `math_error` ("at a pole of tan").
7. `log(x; b)` is exact when `x^m = b^p` for whole `p`, `m` with `m` ≤ 64 (`log(8; 2)` = 3, `log(2; 8)` = 1/3, `log(8; 4)` = 3/2).
8. Group keys of tables stay text as today (`"1e3"` as a key is the text `1e3`); only numeric cells read e-notation.
9. In `gcd`, `lcm` of the symbolic verbs every argument must be a number (no polynomial GCD under that name).
10. `define` without `expression`: the document has `values` and no `value`. Neither given is a schema error (exit 2), as a missing `expression` is today.

## Review Focus

- `check` on prose that now looks like new grammar (`sum (120 + 30)`, `5! = 120`, `30°`, `1e3`) must give the document it gives on v0.1.3, byte for byte. (Task 1)
- `vars: {"sum": 5, "mean": 2, "log": 3}` with `sum + mean * log` must still compute; `vars: {"e3": 2}` with `1e3` must not be read as 1000. (Tasks 2, 3)
- `sin(10^30)`, `cos(1e-40)`, `asin(1 - 10^-40)`, `sinh(10^-30)`: argument reduction and cancellation must not cost digits; each agrees with mpmath to 50 significant digits. (Task 5)
- `factorial(10^9)`, `comb(10^9; 5*10^8)`, `2^(100000!)`: refused by a size check before any big computation starts, within milliseconds. (Task 4)
- A definition that fails (`1 / (a - a)`) must name the definition in the error; a cycle must name its members; 201 definitions must be `limit_exceeded`, not a crash or a hang. (Task 8)

---

## File structure

| File | Responsibility |
|---|---|
| create `src/behemath/kernel/expr/functions.py` | the one table: name, arity, whole-number rule; `LEGACY`, `CONSTANTS` |
| create `src/behemath/kernel/expr/transcendental.py` | π, sin/cos, atan, sinh/cosh series on `decimal` |
| create `src/behemath/kernel/expr/sheet.py` | dependency order of definitions, cycle detection |
| modify `src/behemath/kernel/numbers.py` | `scan_exponent`; `parse_number` reads e-notation |
| modify `src/behemath/kernel/expr/tokens.py` | `BANG`, `DEG` tokens; exponent on a number |
| modify `src/behemath/kernel/expr/parser.py` | postfix `!`, degree mark; drop the e-notation hint |
| modify `src/behemath/kernel/expr/evaluate.py` | read the table; new functions; `evaluate_sheet` |
| modify `src/behemath/kernel/check.py` | its own frozen ten names |
| modify `src/behemath/kernel/symbolic/translate.py`, `printer.py`, `ops.py` | new names to SymPy and back; `declared` names reach the tokenizer |
| modify `src/behemath/operations/arith.py`, `catalogue.py`, `operations/health.py` | `define`, result model, human lines, summary, self-test |
| modify `README.md`, `CHANGELOG.md`, `AGENTS.md`, `CONTRIBUTING.md`, `pyproject.toml`, `uv.lock`, `tests/test_package.py` | docs and version |
| create `tests/kernel/check_frozen.json`, `tests/kernel/test_check_frozen.py`, `tests/kernel/test_functions.py`, `tests/kernel/test_transcendental.py`, `tests/kernel/test_sheet.py`, `tests/test_define.py`, `tests/test_w1_grammar.py` | new tests |
| create `../beheskills/docs/handoffs/from-behemath/…` | skill handoff (Task 10) |

---

### Task 1: Freeze `check`

Do this task **first, before any other file changes**: its fixture must be produced by v0.1.3 code.

**Files:**
- Create: `tests/kernel/check_frozen.json`, `tests/kernel/test_check_frozen.py`
- Modify: `src/behemath/kernel/check.py:43` (import), `:918-921` (the two uses)

**Interfaces:**
- Produces: `check.py` no longer imports `FUNCTIONS` from the evaluator; it has `_FUNCTIONS: frozenset[str]` of exactly `sqrt abs min max round floor ceil ln log10 exp`.

- [ ] **Step 1: Write the test and the fixture generator**

```python
# tests/kernel/test_check_frozen.py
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


def documents() -> dict[str, object]:
    out: dict[str, object] = {}
    for text in TEXTS:
        doc, code = execute("check", {"text": text, "corrections": True, "locale": "en"}, Settings())
        out[text] = {"code": code, "doc": doc}
    return out


@pytest.mark.parametrize("text", TEXTS)
def test_check_reads_prose_as_on_0_1_3(text: str) -> None:
    frozen = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert documents()[text] == frozen[text]


def test_check_has_its_own_ten_function_names() -> None:
    from behemath.kernel import check

    assert check._FUNCTIONS == frozenset(
        {"sqrt", "abs", "min", "max", "round", "floor", "ceil", "ln", "log10", "exp"}
    )
    assert "FUNCTIONS" not in vars(check)
```

Read `operations/checker.py` first: if `VerifyArgs` has a text form (a claim written as text), add four `verify` text cases to a second list `VERIFY` with the same texts 1, 4, 6, 8 and freeze them the same way under keys prefixed `verify:`.

- [ ] **Step 2: Generate the fixture on untouched code**

Run: `git status --short` — expected: only `docs/` files and the new test are listed (no `src/` change).
Run:
```bash
uv run python -c "
import json, tests.kernel.test_check_frozen as t
t.FIXTURE.write_text(json.dumps(t.documents(), ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')"
```
Expected: `tests/kernel/check_frozen.json` exists with 19 keys.

- [ ] **Step 3: Run the tests**

Run: `uv run pytest tests/kernel/test_check_frozen.py -q`
Expected: 19 pass, `test_check_has_its_own_ten_function_names` FAILS (`check` has no `_FUNCTIONS`).

- [ ] **Step 4: Decouple `check.py`**

Change line 43 to `from behemath.kernel.expr.evaluate import evaluate`. Below the imports add:

```python
# The function names `check` reads in prose. Fixed on purpose: the expression grammar grows
# (expansion spec 5.1) and prose such as "sum (120 + 30)" must keep its reading.
_FUNCTIONS: frozenset[str] = frozenset(
    {"sqrt", "abs", "min", "max", "round", "floor", "ceil", "ln", "log10", "exp"}
)
```

Replace both `FUNCTIONS` uses at lines 918 and 921 with `_FUNCTIONS`.

- [ ] **Step 5: Run**

Run: `uv run pytest tests/kernel/test_check_frozen.py tests/kernel/test_check.py tests/test_operations_checker.py -q`
Expected: all pass. Leave the work uncommitted.

---

### Task 2: The shared function table

**Files:**
- Create: `src/behemath/kernel/expr/functions.py`, `tests/kernel/test_functions.py`
- Modify: `src/behemath/kernel/expr/evaluate.py:24-49, 337-346, 484-497`, `src/behemath/kernel/symbolic/translate.py:39-40, 87-102, 285-308, 328`, `src/behemath/operations/arith.py:15, 45`

**Interfaces:**
- Produces (`behemath.kernel.expr.functions`):
  - `@dataclass(frozen=True) class Function: name: str; low: int; high: int | None; whole: Literal["no", "nonnegative", "any"] = "no"`
  - `TABLE: Mapping[str, Function]` — every name of Global Constraints line 1
  - `NAMES: frozenset[str]` = `frozenset(TABLE)`
  - `LEGACY: frozenset[str]` — the ten names `vars` refuses
  - `CONSTANTS: frozenset[str]` = `{"pi", "e"}`
  - `wanted(fn: Function) -> str` — `"1"`, `"2"`, `"1 or 2"`, `"at least 2"`
  - `fits(fn: Function, count: int) -> bool`
- `evaluate.FUNCTIONS` stays importable and equals `NAMES`; `evaluate.CONSTANTS` equals `functions.CONSTANTS`.
- In this task the 22 new names are *known* to both evaluators but only arity-checked; calling one in `calculate` raises `InvalidInput("`sin` is not available yet")` until Tasks 4 and 5 replace that branch. No release ships between tasks.

- [ ] **Step 1: Write the failing test**

```python
# tests/kernel/test_functions.py
import pytest

from behemath.kernel.expr import evaluate, functions
from behemath.kernel.expr.functions import LEGACY, NAMES, TABLE, fits, wanted

EVERYWHERE = (
    "sqrt abs min max round floor ceil trunc sign ln log log2 log10 exp root "
    "sin cos tan asin acos atan sinh cosh tanh factorial gcd lcm comb perm mod sum mean"
).split()


def test_the_table_holds_every_name_of_the_spec() -> None:
    assert sorted(NAMES) == sorted(EVERYWHERE) and len(NAMES) == 32


def test_legacy_is_the_ten_names_vars_refuses() -> None:
    assert LEGACY == frozenset("sqrt abs min max round floor ceil ln log10 exp".split())
    assert LEGACY < NAMES


@pytest.mark.parametrize(
    ("name", "text", "good", "bad"),
    [
        ("sqrt", "1", [1], [0, 2]),
        ("round", "1 or 2", [1, 2], [0, 3]),
        ("log", "1 or 2", [1, 2], [0, 3]),
        ("min", "at least 1", [1, 5], [0]),
        ("sum", "at least 2", [2, 9], [1]),
        ("mean", "at least 2", [2, 9], [1]),
        ("gcd", "at least 2", [2, 4], [1]),
        ("lcm", "at least 2", [2, 4], [1]),
        ("root", "2", [2], [1, 3]),
        ("mod", "2", [2], [1, 3]),
        ("comb", "2", [2], [1, 3]),
        ("perm", "2", [2], [1, 3]),
        ("factorial", "1", [1], [2]),
        ("sin", "1", [1], [2]),
    ],
)
def test_arity(name: str, text: str, good: list[int], bad: list[int]) -> None:
    fn = TABLE[name]
    assert wanted(fn) == text
    assert all(fits(fn, n) for n in good) and not any(fits(fn, n) for n in bad)


def test_whole_number_rules() -> None:
    assert {n for n, f in TABLE.items() if f.whole == "nonnegative"} == {"factorial", "comb", "perm"}
    assert {n for n, f in TABLE.items() if f.whole == "any"} == {"gcd", "lcm"}


def test_both_evaluators_read_the_table() -> None:
    from behemath.kernel.symbolic import translate

    assert evaluate.FUNCTIONS is functions.NAMES
    assert translate.FUNCTIONS == functions.NAMES - {"round"}
    assert not hasattr(evaluate, "_ARITY")
```

- [ ] **Step 2: Run it** — `uv run pytest tests/kernel/test_functions.py -q` — Expected: FAIL, `No module named behemath.kernel.expr.functions`.

- [ ] **Step 3: Write `functions.py`**

```python
"""The one function table of the expression grammar (expansion spec 5.1).

The exact evaluator (`evaluate.py`) and the SymPy translator (`symbolic/translate.py`) both
read it, so a name works in every verb or in none. `check` does not read it: it keeps its
own fixed list.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal


@dataclass(frozen=True)
class Function:
    name: str
    low: int
    high: int | None  # None: any number of arguments from `low` up
    whole: Literal["no", "nonnegative", "any"] = "no"  # arguments must be whole numbers


def _table() -> dict[str, Function]:
    rows: list[Function] = []
    one = "sqrt abs floor ceil trunc sign ln log2 log10 exp sin cos tan asin acos atan sinh cosh tanh"
    rows += [Function(name, 1, 1) for name in one.split()]
    rows += [Function("round", 1, 2), Function("log", 1, 2)]
    rows += [Function("min", 1, None), Function("max", 1, None)]
    rows += [Function("sum", 2, None), Function("mean", 2, None)]
    rows += [Function("root", 2, 2), Function("mod", 2, 2)]
    rows += [Function("factorial", 1, 1, "nonnegative")]
    rows += [Function("comb", 2, 2, "nonnegative"), Function("perm", 2, 2, "nonnegative")]
    rows += [Function("gcd", 2, None, "any"), Function("lcm", 2, None, "any")]
    return {row.name: row for row in rows}


TABLE: Mapping[str, Function] = MappingProxyType(_table())
NAMES: frozenset[str] = frozenset(TABLE)
# The names that existed before 0.1.4. `vars` refuses only these, so a variable called `sum`
# or `log` keeps working (spec 5.1 "existing calls keep their reading").
LEGACY: frozenset[str] = frozenset(
    {"sqrt", "abs", "min", "max", "round", "floor", "ceil", "ln", "log10", "exp"}
)
CONSTANTS: frozenset[str] = frozenset({"pi", "e"})


def fits(fn: Function, count: int) -> bool:
    return count >= fn.low and (fn.high is None or count <= fn.high)


def wanted(fn: Function) -> str:
    """The argument count in words: `1`, `1 or 2`, `at least 2`."""
    if fn.high is None:
        return f"at least {fn.low}"
    return str(fn.low) if fn.low == fn.high else f"{fn.low} or {fn.high}"
```

- [ ] **Step 4: Make the evaluator read it**

In `evaluate.py`: delete the `FUNCTIONS` literal and `_ARITY`; add `from behemath.kernel.expr.functions import CONSTANTS, NAMES, TABLE, fits, wanted` and `FUNCTIONS = NAMES` (keep `CONSTANTS` re-exported: `__all__` is not used in this module, the plain import is enough for `from evaluate import CONSTANTS`). In `_Evaluator.call` replace the arity block with:

```python
        fn = TABLE[name]
        count = len(node.args)
        if not fits(fn, count):
            raise InvalidInput(
                f"{name} takes {wanted(fn)} argument(s), got {count}",
                hint=f"write `{name}(...)` with {wanted(fn)} argument(s), separated by `;`",
            )
```

At the top of `apply`, before `x = args[0]`:

```python
        if name not in _IMPLEMENTED:
            raise InvalidInput(f"`{name}` is not available yet")
```

with module constant `_IMPLEMENTED = frozenset({"sqrt", "abs", "min", "max", "round", "floor", "ceil", "ln", "log10", "exp"})` (Tasks 4 and 5 grow it, Task 5 deletes it).

- [ ] **Step 5: Make the translator read it**

In `translate.py`: `from behemath.kernel.expr import functions`; replace line 39-40 with

```python
FUNCTIONS: frozenset[str] = functions.NAMES - {"round"}
# The names D1 had before 0.1.4: bare, they are an error as before. A name new to D1 is a
# function only when `(` follows it; bare, it is a free symbol (spec 5.1).
D1_LEGACY: frozenset[str] = frozenset({*_ONE_ARGUMENT, "min", "max", "log", "log10"})
CONSTANTS: frozenset[str] = frozenset({"pi", "e", "inf"})
```

Replace the four `_arity(name, args, low, high)` calls in `_call` with one check right after the `name not in FUNCTIONS` test, keeping the message text of `_arity` (`` `{name}` takes {want} argument(s), got {n}`` — existing tests pin it):

```python
    fn = functions.TABLE[name]
    if not functions.fits(fn, len(node.args)):
        want = functions.wanted(fn)
        raise InvalidInput(
            f"`{name}` takes {want} argument(s), got {len(node.args)}",
            hint=f"write `{name}(...)` with {want} argument(s)",
        )
```

Delete `_arity`. In `_name` change `if name in FUNCTIONS or name == "round":` to `if name in D1_LEGACY or name == "round":`. After the `log10` branch of `_call`, before the `_ONE_ARGUMENT` lookup, add `if name not in _ONE_ARGUMENT: raise InvalidInput(f"`{name}` is not available yet")` (Task 6 replaces it).

- [ ] **Step 6: `vars` refuses only the old ten**

In `arith.py` line 15: `from behemath.kernel.expr.evaluate import evaluate` and `from behemath.kernel.expr.functions import CONSTANTS, LEGACY`; line 45: `name in LEGACY or name in CONSTANTS`. Add to `tests/test_operations_arith.py`:

```python
def test_a_variable_named_like_a_new_function_still_works() -> None:
    doc = ok("calculate", expression="sum + mean * log", vars={"sum": 5, "mean": 2, "log": 3})
    assert doc["value"] == "11"


@pytest.mark.parametrize("name", ["sqrt", "round", "exp", "pi", "e"])
def test_vars_refuses_the_old_function_names_and_constants(name: str) -> None:
    assert fail("calculate", expression="1", vars={name: 1})[0] == "invalid_input"
```

- [ ] **Step 7: Run** — `uv run pytest tests/kernel tests/test_operations_arith.py tests/test_operations_symbolic.py tests/test_operations_checker.py -q` — Expected: all pass, including Task 1's frozen cases. If an existing test pins the hint `use one of: abs, ceil, …` (the list of names in an "unknown name" error), update its expected list to the 32 names plus `e`, `pi`: the hint is generated from `FUNCTIONS | CONSTANTS`.

---

### Task 3: Tokenizer, parser and number arguments (`!`, `°`, `deg`, e-notation)

**Files:**
- Modify: `src/behemath/kernel/numbers.py` (add `scan_exponent`, extend `parse_number`), `src/behemath/kernel/expr/tokens.py`, `src/behemath/kernel/expr/parser.py`, `src/behemath/kernel/symbolic/translate.py:398-408`, `src/behemath/kernel/symbolic/ops.py` (parse call sites at 150, 1381 and every `translate.expression` / `translate.equation` call), `tests/test_cli_repeats.py:184-188`, `tests/kernel/test_tables_cells.py`
- Test: `tests/test_w1_grammar.py`, additions to `tests/kernel/test_tokens.py`, `tests/kernel/test_parser.py`, `tests/kernel/test_numbers.py`

**Interfaces:**
- Produces:
  - `numbers.MAX_E = 1000`
  - `numbers.scan_exponent(text: str, pos: int, declared: Collection[str] = ()) -> tuple[int, int] | None` — `(exponent, end)` for `e3`, `E-4`, `e+2`, `e−2` at `text[pos]`; `None` when it is not e-notation; raises `InvalidInput("exponent is too large", hint="at most 1000")`.
  - `numbers.parse_number(text, locale, *, exponent: bool = True)`.
  - `tokens.Kind.BANG`, `tokens.Kind.DEG`.
  - The parser turns `X!` into `Call("factorial", (X,), X.pos, bang.end)` and `N°` into `Binary("*", Number N, Binary("/", Name("pi"), Number(180)))`, every inner node spanning the degree mark.
  - `translate.expression(text, locale, symbols, limits, declared=())` and `translate.equation(..., declared=())`; `parse_equation` already takes `declared`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_w1_grammar.py
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.expr.tokens import Kind, tokenize
from behemath.kernel.expr.tree import Binary, Call, Name, Number
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, parse_number, scan_exponent

L = Limits()


def kinds(text: str, **kw: object) -> list[Kind]:
    return [t.kind for t in tokenize(text, "en", **kw)][:-1]  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1e3", F(1000)), ("2.5E-4", F(25, 100000)), ("1e+2", F(100)), ("7e0", F(7)),
        ("1.5e−1", F(15, 100)), ("1e3%", F(10)),
    ],
)  # fmt: skip
def test_e_notation_is_one_number_token(text: str, value: F) -> None:
    for symbolic in (False, True):
        if "%" in text and symbolic:
            continue
        tokens = tokenize(text, "en", symbolic=symbolic)
        assert [t.kind for t in tokens] == [Kind.NUM, Kind.END] and tokens[0].value == value


def test_a_declared_name_of_that_spelling_wins() -> None:
    assert kinds("1e3", declared={"e3"}) == [Kind.NUM, Kind.NAME]
    assert kinds("1e3", declared={"e3"}, symbolic=True) == [Kind.NUM, Kind.NAME]
    assert kinds("1e3x", symbolic=True) == [Kind.NUM, Kind.NAME]  # `e3x` is a name
    assert kinds("2e - 3", symbolic=True) == [Kind.NUM, Kind.NAME, Kind.OP, Kind.NUM]
    assert kinds("2e", symbolic=True) == [Kind.NUM, Kind.NAME]


def test_exponent_is_bounded() -> None:
    assert scan_exponent("e1000", 0) == (1000, 5)
    with pytest.raises(InvalidInput, match="exponent is too large"):
        scan_exponent("e1001", 0)
    with pytest.raises(InvalidInput, match="exponent is too large"):
        tokenize("1e99999999", "en")


@pytest.mark.parametrize(
    ("text", "locale", "value"),
    [("1e3", "en", F(1000)), ("-2.5E-4", "en", F(-25, 100000)), ("1,5e2", "ru", F(150)),
     ("1e3 k", "en", F(10**6))],
)  # fmt: skip
def test_parse_number_reads_e_notation(text: str, locale: str, value: F) -> None:
    assert parse_number(text, locale) == Num(value, True)  # type: ignore[arg-type]
    with pytest.raises(InvalidInput):
        parse_number(text, locale, exponent=False)  # type: ignore[arg-type]


@pytest.mark.parametrize("text", ["1e", "e3", "1e3.5", "1 e3", "1e 3"])
def test_parse_number_refuses(text: str) -> None:
    with pytest.raises(InvalidInput):
        parse_number(text, "en")


def test_bang_and_degree_tokens() -> None:
    assert kinds("5!") == [Kind.NUM, Kind.BANG]
    assert kinds("(2+1)!") == [Kind.LPAREN, Kind.NUM, Kind.OP, Kind.NUM, Kind.RPAREN, Kind.BANG]
    assert kinds("30°") == kinds("30 °") == kinds("30deg") == kinds("30 deg") == [Kind.NUM, Kind.DEG]
    assert kinds("30 deg", declared={"deg"}) == [Kind.NUM, Kind.NAME]
    assert kinds("30 degrees") == [Kind.NUM, Kind.NAME]
    assert kinds("30°", symbolic=True) == [Kind.NUM, Kind.DEG]
    assert kinds("30 deg", symbolic=True) == [Kind.NUM, Kind.NAME]  # D1 keeps `30 * deg`


def test_factorial_parses_as_a_call() -> None:
    node = parse_expression("5!", "en", L)
    assert node == Call("factorial", (Number(F(5), 0, 1),), 0, 2)
    node = parse_expression("2^3!", "en", L)
    assert isinstance(node, Binary) and node.op == "^" and isinstance(node.right, Call)
    node = parse_expression("-3!", "en", L)
    assert node.op == "-" and isinstance(node.operand, Call)  # type: ignore[union-attr]
    node = parse_expression("n!", "en", L, declared={"n"})
    assert node == Call("factorial", (Name("n", 0, 1),), 0, 2)
    assert isinstance(parse_expression("(3!)!", "en", L), Call)
    assert isinstance(parse_expression("max(1; 2)!", "en", L), Call)


@pytest.mark.parametrize("text", ["5!!", "5! !", "!5", "5 + !"])
def test_factorial_refusals(text: str) -> None:
    with pytest.raises(InvalidInput):
        parse_expression(text, "en", L)


def test_double_bang_hint() -> None:
    with pytest.raises(InvalidInput) as info:
        parse_expression("5!!", "en", L)
    assert info.value.hint is not None and "(5!)!" in info.value.hint


def test_degrees_parse_as_times_pi_over_180() -> None:
    node = parse_expression("30°", "en", L)
    assert isinstance(node, Binary) and node.op == "*" and (node.pos, node.end) == (0, 3)
    assert node.left == Number(F(30), 0, 2)
    ratio = node.right
    assert isinstance(ratio, Binary) and ratio.op == "/"
    assert ratio.left == Name("pi", 2, 3) and ratio.right == Number(F(180), 2, 3)
    with pytest.raises(InvalidInput):
        parse_expression("(30)°", "en", L)  # only directly after a number
    with pytest.raises(InvalidInput):
        parse_expression("x°", "en", L, declared={"x"})
```

Also: in `tests/test_cli_repeats.py` replace `test_e_notation_hint` with

```python
@pytest.mark.parametrize(("text", "value"), [("1e3", "1000"), ("2.5e-3", "0.0025"), ("1E3", "1000")])
def test_e_notation_is_read(capsys: pytest.CaptureFixture[str], text: str, value: str) -> None:
    code, out, _ = run(capsys, "calculate", "--expression", text, "--json")
    doc = json.loads(out)
    assert code == 0 and (doc["value"], doc["exact"]) == (value, True)
```

Add to `tests/kernel/test_tables_cells.py`:

```python
def test_a_numeric_cell_reads_e_notation() -> None:
    assert read_number("1e3", "en", L) == F(1000)
    assert read_number("2.5E-4", "en", L) == F(25, 100000)
    assert read_number("1e1001", "en", L) == "not a number"
```

`test_key_id_leaves_other_strings_as_text` (which lists `"1e3"`) must pass **unchanged**.

- [ ] **Step 2: Run** — `uv run pytest tests/test_w1_grammar.py -q` — Expected: FAIL at import (`scan_exponent`).

- [ ] **Step 3: `numbers.py`**

```python
MAX_E = 1000  # the largest exponent of a number in e-notation


def scan_exponent(text: str, pos: int, declared: Collection[str] = ()) -> tuple[int, int] | None:
    """`e3`, `E-4`, `e+2` at `text[pos]`, directly after a number: the exponent and the end
    offset, or None when this is not e-notation (a name such as `e3x`, a bare `e`, or a
    declared name of that spelling, which wins)."""
    if text[pos : pos + 1] not in ("e", "E"):
        return None
    start = pos + 1
    negative = False
    if text[start : start + 1] in ("+", "-", "−"):
        negative = text[start] != "+"
        start += 1
    end = start
    while end < len(text) and text[end] in _DIGITS:
        end += 1
    if end == start:
        return None
    if end < len(text) and (text[end].isalpha() or text[end] == "_"):
        return None
    word_end = pos + 1
    while word_end < len(text) and (text[word_end].isalnum() or text[word_end] == "_"):
        word_end += 1
    if text[pos:word_end] in declared:
        return None
    digits = text[start:end].lstrip("0")
    if len(digits) > 4 or int(digits or "0") > MAX_E:
        raise InvalidInput("exponent is too large", hint=f"at most {MAX_E}")
    exponent = int(digits or "0")
    return (-exponent if negative else exponent), end
```

In `parse_number` add the keyword `exponent: bool = True` and, between `scan_number` and `scan_suffix`:

```python
    if exponent:
        try:
            found = scan_exponent(body, end)
        except InvalidInput:
            raise refusal from None
        if found is not None:
            value *= Fraction(10) ** found[0]
            end = found[1]
```

Check `kernel/tables/cells.py`: if `key_id` reads a key through `parse_number`, pass `exponent=False` there; `_check_text` and `_check_cell` stay as they are (a cell of `1e1001` is refused by `parse_number` and skipped as "not a number").

- [ ] **Step 4: `tokens.py`**

Add `BANG = "BANG"` and `DEG = "DEG"` to `Kind`; import `scan_exponent`. In the digit branch:

```python
        if ch in _DIGITS:
            value, end = scan_number(text, pos, locale, in_call=any(calls))
            found = scan_exponent(text, end, declared)
            if found is not None:
                value *= Fraction(10) ** found[0]
                end = found[1]
            if not symbolic:
                multiplier, end = scan_suffix(text, end, declared)
                value *= multiplier
            tokens.append(Token(Kind.NUM, text[pos:end], pos, end, value))
            degree = _degree_end(text, end, declared, symbolic)
            if degree is not None:
                tokens.append(Token(Kind.DEG, text[end:degree], end, degree))
                end = degree
            pos = end
```

and before the final `else` of the chain:

```python
        elif ch == "!":
            tokens.append(Token(Kind.BANG, ch, pos, pos + 1))
            pos += 1
```

with the helper

```python
def _degree_end(text: str, pos: int, declared: Collection[str], symbolic: bool) -> int | None:
    """The end of a degree mark directly after a number (`°`, or the word `deg` outside the
    symbolic verbs), under the scale-word rule: one optional space before it, no letter after
    the word, and a declared name `deg` wins."""
    start = pos + 1 if pos < len(text) and text[pos] in SPACES else pos
    if text[start : start + 1] == "°":
        return start + 1
    if symbolic or "deg" in declared or text[start : start + 3] != "deg":
        return None
    stop = start + 3
    if stop < len(text) and (text[stop].isalpha() or text[stop] in _DIGITS or text[stop] == "_"):
        return None
    return stop
```

Update `_unexpected`'s hint to `"allowed: numbers, names, + - * / ^ ! ( ) and ; between function arguments"` and fix any test that pins the old sentence.

- [ ] **Step 5: `parser.py`**

Delete `_E_NAME`, the `e_notation` method and its use in `unexpected` (the `re` and `canonical` imports go if unused). Add `_OPERAND_ENDS`-style handling:

```python
    def postfix(self, node: Node) -> Node:
        """`!` after an operand; a second `!` in a row is refused (not the double factorial)."""
        seen = False
        while self.current.kind is Kind.BANG:
            bang = self.advance()
            if seen:
                inner = self.text[node.pos : node.end]
                raise _error("`!!` is not read", f"write `({inner})!` for a factorial of a factorial", bang)
            node = Call("factorial", (node,), node.pos, bang.end)
            seen = True
        return node
```

In `atom`: the `NUM` branch becomes

```python
            number: Node = Number(token.value, token.pos, token.end)
            if self.current.kind is Kind.DEG:
                mark = self.advance()
                ratio = Binary("/", Name("pi", mark.pos, mark.end),
                               Number(Fraction(180), mark.pos, mark.end), mark.pos, mark.end)
                number = Binary("*", number, ratio, token.pos, mark.end)
            return self.postfix(number)
```

the `NAME` branch returns `self.postfix(self.call(token, depth))` / `self.postfix(Name(...))`, and the `LPAREN` branch `return self.postfix(inner)`. In `unexpected` add, before the final return: `if token.kind is Kind.BANG: return _error("unexpected `!`", "`!` goes after a number, a name or `)`", token)` and the same wording for `Kind.DEG` ("`°` goes directly after a number"). In `operand_missing` nothing changes (`!5` reports "an operand is missing before `!`").

`is_implicit_multiplication` checks `self.tokens[self.i - 1].kind is Kind.NUM`; leave it: after `30°` or `5!` no implicit multiplication is read.

- [ ] **Step 6: Declared names reach the symbolic tokenizer**

`translate.expression` and `translate.equation` gain `declared: Collection[str] = ()` and pass it to `parse_expression(..., declared=declared, symbolic=True)` / `parse_equation(..., declared=declared)`. In `ops.py`, find every parse (`grep -n "parse_expression\|parse_equation\|translate.expression\|translate.equation" src/behemath/kernel/symbolic/ops.py`) and pass the names the call declares: the context object built per call (the class whose method is at `ops.py:140-160`) gets a field `declared: frozenset[str]`, filled from the raw `for`, `by` and `values` arguments **as written** (split the same way the verb splits them, before any parsing) and used by its `expr`/`name` methods and at line 1381. Test, added to `tests/test_operations_symbolic.py` with that file's helpers:

```python
def test_e_notation_in_the_symbolic_verbs() -> None:
    assert ok("simplify", expression="1e3 + x")["expression"] == "x + 1000"
    assert ok("simplify", expression="2e-3 * x")["expression"] == "x/500"
    assert ok("simplify", expression="2e - 3")["expression"] == "-3 + 2*e"
    assert ok("simplify", expression="1*e3 + 1")["expression"] == "e3 + 1"


def test_a_declared_symbol_wins_over_e_notation() -> None:
    doc = ok("differentiate", expression="1e3", by="e3")
    assert doc["expression"] == "1"
    doc = ok("substitute", expression="1e3", values="e3=5")
    assert doc["expression"] == "5"


def test_degree_sign_in_the_symbolic_verbs() -> None:
    assert ok("simplify", expression="sin(30°)")["expression"] == "1/2"
```

(Adjust the three expected texts of the first test to what the printer writes for those expressions if its term order differs; the values must be those.)

- [ ] **Step 7: Run** — `uv run pytest tests/kernel tests/test_w1_grammar.py tests/test_cli_repeats.py tests/test_operations_symbolic.py tests/test_operations_tables.py -q` — Expected: all pass, Task 1's frozen cases included. Any other test that pinned "1e3 is refused" is updated to the new reading; a test about `check` is never updated.

---

### Task 4: Exact functions in the evaluator

**Files:**
- Modify: `src/behemath/kernel/expr/evaluate.py` (`apply` and new methods)
- Test: `tests/kernel/test_evaluate.py` (additions)

**Interfaces:**
- Consumes: `TABLE` (Task 2), the `factorial` call node (Task 3).
- Produces: `factorial gcd lcm comb perm mod trunc sign sum mean root` work in `evaluate`; `_IMPLEMENTED` grows by them.

- [ ] **Step 1: Write the failing tests** (uses the file's `run`, `L`, `F`)

```python
@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("5!", F(120)), ("0!", F(1)), ("factorial(6)", F(720)), ("(2 + 1)! ^ 2", F(36)),
        ("2 ^ 3!", F(64)), ("-3!", F(-6)), ("sqrt(16)!", F(24)),
        ("gcd(12; 18)", F(6)), ("gcd(12; 18; 8)", F(2)), ("gcd(-12; 18)", F(6)), ("gcd(0; 5)", F(5)),
        ("lcm(4; 6)", F(12)), ("lcm(4; 6; 10)", F(60)), ("lcm(-4; 6)", F(12)), ("lcm(0; 6)", F(0)),
        ("comb(5; 2)", F(10)), ("comb(5; 0)", F(1)), ("comb(3; 5)", F(0)),
        ("perm(5; 2)", F(20)), ("perm(5; 5)", F(120)), ("perm(3; 5)", F(0)),
        ("mod(7; 3)", F(1)), ("mod(-7; 3)", F(2)), ("mod(7; -3)", F(-2)), ("mod(7.5; 2)", F(3, 2)),
        ("mod(6; 3)", F(0)),
        ("trunc(2.7)", F(2)), ("trunc(-2.7)", F(-2)),
        ("sign(-3.5)", F(-1)), ("sign(0)", F(0)), ("sign(1 / 3)", F(1)),
        ("sum(1; 2; 3.5)", F(13, 2)), ("mean(1; 2; 6)", F(3)), ("mean(1; 2)", F(3, 2)),
        ("root(27; 3)", F(3)), ("root(16; 4)", F(2)), ("root(-8; 3)", F(-2)), ("root(1 / 4; 2)", F(1, 2)),
        ("root(8; -3)", F(1, 2)),
    ],
)  # fmt: skip
def test_exact_w1(text: str, value: F) -> None:
    assert run(text) == Num(value, True)


def test_inexact_inputs_stay_inexact() -> None:
    assert run("sum(sqrt(2); 1)").exact is False
    assert run("mean(1 / 3; 1)") == Num(F(2, 3), True)
    assert run("root(2; 2)").exact is False
    assert run("sign(sqrt(2))") == Num(F(1), False)
    assert run("trunc(sqrt(2))") == Num(F(1), False)


@pytest.mark.parametrize(
    "text",
    ["(-1)!", "2.5!", "factorial(1 / 2)", "gcd(1.5; 3)", "lcm(2; 0.5)", "comb(-1; 2)",
     "comb(5; 2.5)", "perm(5; -1)", "sqrt(2)!", "factorial(sqrt(2) ^ 2)", "mod(5; 0)",
     "root(4; 0)", "root(-4; 2)", "root(8; 1.5)"],
)  # fmt: skip
def test_w1_domain_errors(text: str) -> None:
    with pytest.raises(MathError):
        run(text)


@pytest.mark.parametrize(
    "text",
    ["factorial(10 ^ 9)", "100000!", "comb(10 ^ 9; 5 * 10 ^ 8)", "perm(10 ^ 9; 10 ^ 8)", "2 ^ (30!)"],
)
def test_w1_size_limits_are_checked_before_computing(text: str) -> None:
    started = time.monotonic()
    with pytest.raises(LimitExceeded):
        run(text)
    assert time.monotonic() - started < budget(0.5)


def test_small_big_numbers_still_work() -> None:
    assert run("comb(10 ^ 9; 1)") == Num(F(10**9), True)
    assert len(str(run("1000!").value.numerator)) == 2568


def test_w1_trace_names_the_function() -> None:
    trace = Trace()
    run("gcd(12; 18) + 5!", trace=trace)
    assert [s.op for s in trace.steps] == ["gcd", "factorial", "add"]
```

- [ ] **Step 2: Run** — `uv run pytest tests/kernel/test_evaluate.py -q -k "w1 or inexact_inputs or small_big"` — Expected: FAIL (`not available yet`).

- [ ] **Step 3: Implement.** Add to `_IMPLEMENTED` the eleven names. In `apply`, before the `x = args[0]` line, dispatch:

```python
        handler = self._EXACT.get(name)
        if handler is not None:
            return handler(self, name, args)
```

with a class attribute `_EXACT: ClassVar[dict[str, Callable[[_Evaluator, str, list[Num]], Num]]]` filled after the class body, and these methods:

```python
    def whole(self, name: str, arg: Num, nonnegative: bool) -> int:
        """An argument that must be a whole number, provably: exact and with denominator 1."""
        if not arg.exact or arg.value.denominator != 1 or (nonnegative and arg.value < 0):
            kind = "whole numbers that are not negative" if nonnegative else "whole numbers"
            raise MathError(
                f"{name} needs {kind}",
                hint=f"got {_fraction_text(arg.value)}" + ("" if arg.exact else " (not exact)"),
            )
        return arg.value.numerator

    def too_big(self, bits: int) -> None:
        if bits * 100 > self.limits.max_digits * _BIT_RATIO:
            raise _too_many_digits(self.limits)

    def factorial(self, name: str, args: list[Num]) -> Num:
        n = self.whole(name, args[0], True)
        # n! > (n/4)^n >= 2^(n * (bits - 3)): a lower bound, so this refuses only what
        # `finish` would refuse, and before anything large is computed
        self.too_big(n * max(n.bit_length() - 3, 0))
        return self.finish(Fraction(math.factorial(n)), True)

    def comb(self, name: str, args: list[Num]) -> Num:
        n, k = (self.whole(name, a, True) for a in args)
        if k > n:
            return Num(Fraction(0), True)
        if name == "comb":
            k = min(k, n - k)
            # C(n, k) >= (n/k)^k >= 2^k for k <= n/2
            self.too_big(k * max(n.bit_length() - k.bit_length() - 1, 1))
            return self.finish(Fraction(math.comb(n, k)), True)
        # P(n, k) >= (n-k+1)^k, and P(n, k) >= k! >= (k/4)^k
        self.too_big(k * max((n - k + 1).bit_length() - 1, k.bit_length() - 3, 0))
        return self.finish(Fraction(math.perm(n, k)), True)
```

Every `too_big` call here is given a **lower bound** of the result's bit length, so it refuses only what `finish` → `check_size` would refuse anyway (never a value that fits) and does so before the big number is built: `comb(10^9; 1)` passes, `comb(10^9; 5*10^8)` is refused in microseconds.

```python
    def gcd(self, name: str, args: list[Num]) -> Num:
        values = [self.whole(name, a, False) for a in args]
        if name == "gcd":
            return Num(Fraction(math.gcd(*values)), True)
        self.too_big(sum(v.bit_length() for v in values))
        return self.finish(Fraction(math.lcm(*values)), True)

    def mod(self, name: str, args: list[Num]) -> Num:
        a, b = args
        if b.value == 0:
            raise MathError("division by zero", hint="mod needs a divisor that is not 0")
        value = a.value - b.value * math.floor(a.value / b.value)  # has the sign of b
        return self.finish(value, a.exact and b.exact)

    def trunc(self, name: str, args: list[Num]) -> Num:
        return Num(Fraction(math.trunc(args[0].value)), args[0].exact)

    def sign(self, name: str, args: list[Num]) -> Num:
        v = args[0].value
        return Num(Fraction((v > 0) - (v < 0)), args[0].exact)

    def total(self, name: str, args: list[Num]) -> Num:
        value = sum((a.value for a in args), Fraction(0))
        if name == "mean":
            value /= len(args)
        return self.finish(value, all(a.exact for a in args))

    def root(self, name: str, args: list[Num]) -> Num:
        x, n = args
        if not n.exact or n.value.denominator != 1 or n.value == 0:
            raise MathError("root needs a whole degree that is not 0",
                            hint="write `root(x; 3)` for the cube root")
        result, odd_root = self.power(x.value, 1 / n.value, x.exact, True)
        if odd_root:
            self.note(NOTE_ODD_ROOTS)
        return result
```

`_EXACT = {"factorial": factorial, "comb": comb, "perm": comb, "gcd": gcd, "lcm": gcd, "mod": mod, "trunc": trunc, "sign": sign, "sum": total, "mean": total, "root": root}`. `root(-4; 2)` gets its `MathError` from `power` (an even root of a negative number). The existing `floor`/`ceil` return `x.exact` for an inexact input; `trunc` and `sign` follow them.

- [ ] **Step 4: Run** — `uv run pytest tests/kernel/test_evaluate.py tests/test_operations_arith.py -q` — Expected: all pass.

---

### Task 5: 50-digit functions in the evaluator

**Files:**
- Create: `src/behemath/kernel/expr/transcendental.py`, `tests/kernel/test_transcendental.py`
- Modify: `src/behemath/kernel/expr/evaluate.py`
- Test: additions to `tests/kernel/test_evaluate.py`

**Interfaces:**
- Produces (`behemath.kernel.expr.transcendental`, all pure, all `Decimal` in an explicit context, results carry `prec` significant digits):
  - `pi(prec: int) -> Decimal`
  - `sin_cos(x: Decimal, prec: int) -> tuple[Decimal, Decimal]` — `x` must be given with `prec + max(x.adjusted(), 0) + 20` significant digits
  - `atan(x: Decimal, prec: int) -> Decimal`
  - `sinh_cosh(x: Decimal, prec: int) -> tuple[Decimal, Decimal]`
- In `evaluate`: `sin cos tan asin acos atan sinh cosh tanh log log2` work; `_IMPLEMENTED` and its check are deleted.

- [ ] **Step 1: Write the failing tests**

```python
# tests/kernel/test_transcendental.py
"""The decimal series against mpmath (a test-only oracle) to 50 significant digits."""

from decimal import Context, Decimal

import mpmath
import pytest

from behemath.kernel.expr import transcendental as t

PREC = 80
ARGS = ["0.5", "1", "-1", "2", "3.14159", "0.7853981633974483", "1.5707963267948966", "10",
        "-123.456", "1e-10", "1e-40", "12345678901234567890.5", "1e30", "0.001", "6.283185307179586"]  # fmt: skip


def fifty(value: object) -> str:
    return format(Context(prec=50).create_decimal(str(value)), ".49e")


def oracle(fn: str, text: str) -> str:
    with mpmath.workdps(1200):
        return str(mpmath.nstr(getattr(mpmath, fn)(mpmath.mpf(text)), 60))


def arg(text: str) -> Decimal:
    return Decimal(text)  # exact construction; no context rounding


def test_pi() -> None:
    with mpmath.workdps(1100):
        assert str(t.pi(1000)) == mpmath.nstr(mpmath.pi, 1000, strip_zeros=False)
    assert t.pi(50) is t.pi(50)  # cached


@pytest.mark.parametrize("text", ARGS)
def test_sin_cos(text: str) -> None:
    s, c = t.sin_cos(arg(text), PREC)
    assert fifty(s) == fifty(oracle("sin", text))
    assert fifty(c) == fifty(oracle("cos", text))


@pytest.mark.parametrize("text", [*ARGS, "0.05", "0.0499", "1e100", "-1e-100", "0.99", "1.01"])
def test_atan(text: str) -> None:
    assert fifty(t.atan(arg(text), PREC)) == fifty(oracle("atan", text))


@pytest.mark.parametrize("text", ["0.5", "1", "-1", "0.1", "0.0999", "1e-30", "20", "-150.25", "0.001"])
def test_sinh_cosh(text: str) -> None:
    s, c = t.sinh_cosh(arg(text), PREC)
    assert fifty(s) == fifty(oracle("sinh", text))
    assert fifty(c) == fifty(oracle("cosh", text))


def test_zero() -> None:
    assert t.sin_cos(Decimal(0), PREC) == (Decimal(0), Decimal(1))
    assert t.atan(Decimal(0), PREC) == Decimal(0)
    assert t.sinh_cosh(Decimal(0), PREC) == (Decimal(0), Decimal(1))


def test_no_dependence_on_the_thread_context() -> None:
    import decimal

    with decimal.localcontext() as ctx:
        ctx.prec = 5
        s, _ = t.sin_cos(Decimal(1), PREC)
    assert fifty(s) == fifty(oracle("sin", "1"))
```

If `fifty` of the oracle and of the result differ only in the last digit for one argument (a rounding tie in the 50th digit is possible in principle), do not loosen the comparison: raise `_GUARD` in the module and say so in the task report.

Additions to `tests/kernel/test_evaluate.py`:

```python
@pytest.mark.parametrize(
    ("text", "value"),
    [("sin(0)", F(0)), ("cos(0)", F(1)), ("tan(0)", F(0)), ("asin(0)", F(0)), ("acos(1)", F(0)),
     ("atan(0)", F(0)), ("sinh(0)", F(0)), ("cosh(0)", F(1)), ("tanh(0)", F(0)),
     ("log(1)", F(0)), ("log(8; 2)", F(3)), ("log(2; 8)", F(1, 3)), ("log(8; 4)", F(3, 2)),
     ("log(1 / 8; 2)", F(-3)), ("log(0.001; 10)", F(-3)), ("log2(1024)", F(10)), ("log2(1)", F(0)),
     ("log(1; 7)", F(0))],
)  # fmt: skip
def test_provably_rational_cases_are_exact(text: str, value: F) -> None:
    assert run(text) == Num(value, True)


@pytest.mark.parametrize(
    ("text", "fn", "at"),
    [("sin(1)", "sin", "1"), ("cos(2.5)", "cos", "2.5"), ("tan(1)", "tan", "1"),
     ("asin(0.5)", "asin", "0.5"), ("acos(0.5)", "acos", "0.5"), ("acos(-0.999)", "acos", "-0.999"),
     ("atan(3)", "atan", "3"), ("sinh(1)", "sinh", "1"), ("cosh(1)", "cosh", "1"),
     ("tanh(0.5)", "tanh", "0.5"), ("tanh(300)", "tanh", "300"), ("log(10)", "log", "10"),
     ("log2(10)", "log2", "10"), ("sin(10 ^ 30)", "sin", "1e30"), ("cos(10 ^ -40)", "cos", "1e-40"),
     ("sinh(10 ^ -30)", "sinh", "1e-30"), ("asin(1 - 10 ^ -40)", "asin", None)],
)  # fmt: skip
def test_fifty_digits_against_mpmath(text: str, fn: str, at: str | None) -> None:
    import mpmath

    got = run(text)
    assert got.exact is False
    with mpmath.workdps(200):
        x = mpmath.mpf(1) - mpmath.mpf(10) ** -40 if at is None else mpmath.mpf(at)
        want = mpmath.nstr(getattr(mpmath, fn)(x), 60)
    ctx = decimal.Context(prec=50)  # the value already has at most 50 significant digits
    quotient = ctx.divide(decimal.Decimal(got.value.numerator), decimal.Decimal(got.value.denominator))
    assert format(quotient, ".49e") == format(ctx.create_decimal(want), ".49e")


def test_degrees() -> None:
    got = run("sin(30°)")
    assert got == Num(F(1, 2), False)  # 50 digits of 0.5, not provably exact
    assert run("cos(60 deg)") == Num(F(1, 2), False)
    assert run("180° / pi") == Num(F(1), False)


@pytest.mark.parametrize(
    "text", ["asin(2)", "acos(-1.5)", "log(0)", "log(-1; 2)", "log(8; 1)", "log(8; 0)",
             "log(8; -2)", "log2(0)", "tan(pi / 2)", "tan(90°)"],
)  # fmt: skip
def test_w1_real_domain_errors(text: str) -> None:
    with pytest.raises(MathError):
        run(text)


def test_trig_argument_limit() -> None:
    with pytest.raises(LimitExceeded):
        run("sin(10 ^ 1001)")
    assert run("sin(10 ^ 1000)").exact is False


def test_exact_special_values_at_the_ends() -> None:
    assert run("asin(1)").exact is False and run("acos(-1)").exact is False
    assert run("acos(-1) - pi").value == 0


def test_calculate_imports_neither_sympy_nor_mpmath() -> None:
    import subprocess
    import sys

    code = (
        "import sys\n"
        "from behemath.run import execute\nfrom behemath.config import Settings\n"
        "for e in ('1+1', 'sin(30°) + 5! + log(8; 2) + atan(1) + sinh(1)'):\n"
        "    assert execute('calculate', {'expression': e}, Settings())[1] == 0\n"
        "assert 'sympy' not in sys.modules and 'mpmath' not in sys.modules\n"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
```

- [ ] **Step 2: Run** — `uv run pytest tests/kernel/test_transcendental.py -q` — Expected: FAIL at import.

- [ ] **Step 3: Write `transcendental.py`**

```python
"""Trigonometric and hyperbolic functions on `decimal` (expansion spec 5.1).

`decimal` has exp, ln and sqrt only, and `calculate` must import neither SymPy nor mpmath, so
the series and the argument reduction are here. Every operation goes through an explicit
`Context`: Decimal operators would use the thread's context and cut results to 28 digits.
"""

from __future__ import annotations

import decimal
from decimal import ROUND_HALF_EVEN, Context, Decimal
from functools import lru_cache

_GUARD = 15
_ONE = Decimal(1)
_TWO = Decimal(2)


def _ctx(prec: int) -> Context:
    return Context(prec=prec, Emax=999_999_999, Emin=-999_999_999, traps=[
        decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow])  # fmt: skip


@lru_cache(maxsize=16)
def pi(prec: int) -> Decimal:
    """π to `prec` significant digits, by Machin's formula in integer arithmetic."""
    shift = prec + 10
    scale = 10**shift

    def atan_inverse(n: int) -> int:  # atan(1/n) * scale
        term = scale // n
        total, square, k, sign = term, n * n, 1, -1
        while term:
            term //= square
            k += 2
            total += sign * (term // k)
            sign = -sign
        return total

    value = 16 * atan_inverse(5) - 4 * atan_inverse(239)
    wide = _ctx(shift + 5)
    return _ctx(prec).plus(wide.scaleb(Decimal(value), -shift))


def _series(first: Decimal, square: Decimal, start: int, ctx: Context) -> Decimal:
    """first * (1 + s/((n+1)(n+2)) + s^2/((n+1)..(n+4)) + ...), n = start, s = square (signed)."""
    total, term, n = first, first, start
    while term and term.adjusted() >= total.adjusted() - ctx.prec - 2:
        term = ctx.divide(ctx.multiply(term, square), Decimal((n + 1) * (n + 2)))
        total = ctx.add(total, term)
        n += 2
    return total


def sin_cos(x: Decimal, prec: int) -> tuple[Decimal, Decimal]:
    """sin and cos of `x` radians. `x` must carry `prec + max(x.adjusted(), 0) + 20` digits."""
    if not x:
        return Decimal(0), _ONE
    extra = max(x.adjusted(), 0) + 1
    wide = _ctx(prec + extra + _GUARD + 5)
    half_pi = wide.divide(pi(prec + extra + _GUARD + 5), _TWO)
    turns = wide.divide(x, half_pi).to_integral_value(ROUND_HALF_EVEN)
    ctx = _ctx(prec + _GUARD)
    r = ctx.plus(wide.subtract(x, wide.multiply(turns, half_pi)))  # |r| <= π/4
    minus_square = ctx.multiply(r, r).copy_negate()
    s = _series(r, minus_square, 1, ctx) if r else Decimal(0)
    c = _series(_ONE, minus_square, 0, ctx)
    quadrant = int(turns) % 4
    s, c = ((s, c), (c, s.copy_negate()), (s.copy_negate(), c.copy_negate()),
            (c.copy_negate(), s))[quadrant]  # fmt: skip
    out = _ctx(prec)
    return out.plus(s), out.plus(c)


def atan(x: Decimal, prec: int) -> Decimal:
    if not x:
        return Decimal(0)
    ctx = _ctx(prec + _GUARD)
    negative, x = x.is_signed(), ctx.plus(x.copy_abs())
    invert = x > _ONE
    if invert:
        x = ctx.divide(_ONE, x)
    halvings = 0
    small = Decimal("0.05")
    while x > small:  # atan(x) = 2 atan(x / (1 + sqrt(1 + x^2)))
        x = ctx.divide(x, ctx.add(_ONE, ctx.sqrt(ctx.add(_ONE, ctx.multiply(x, x)))))
        halvings += 1
    minus_square = ctx.multiply(x, x).copy_negate()
    total, power, n = x, x, 1
    while power and power.adjusted() >= total.adjusted() - ctx.prec - 2:
        power = ctx.multiply(power, minus_square)
        n += 2
        total = ctx.add(total, ctx.divide(power, Decimal(n)))
    result = ctx.multiply(total, Decimal(2**halvings))
    if invert:
        result = ctx.subtract(ctx.divide(pi(ctx.prec), _TWO), result)
    result = _ctx(prec).plus(result)
    return result.copy_negate() if negative else result


def sinh_cosh(x: Decimal, prec: int) -> tuple[Decimal, Decimal]:
    """sinh and cosh; the caller bounds |x| so that exp cannot overflow."""
    if not x:
        return Decimal(0), _ONE
    ctx = _ctx(prec + _GUARD)
    grow = ctx.exp(x)
    shrink = ctx.divide(_ONE, grow)
    c = ctx.divide(ctx.add(grow, shrink), _TWO)
    if x.adjusted() < -1:  # |x| < 0.1: e^x - e^-x cancels, use the series
        s = _series(ctx.plus(x), ctx.multiply(x, x), 1, ctx)
    else:
        s = ctx.divide(ctx.subtract(grow, shrink), _TWO)
    out = _ctx(prec)
    return out.plus(s), out.plus(c)
```

Check while implementing, with the tests as judge: `_series` for sin is `r - r³/3! + …` (`start=1`, signed square), for cos `1 - r²/2! + …` (`start=0`), for sinh `x + x³/3! + …` (`start=1`, positive square). `Decimal(2**halvings)` and `Decimal((n + 1) * (n + 2))` are exact constructions from `int`, allowed by the decimal rule.

- [ ] **Step 4: Wire into `evaluate.py`**

Add `from behemath.kernel.expr import transcendental` and constants `_TRIG_MAX_DIGITS = 1000`, `_POLE = -60`. Delete `_IMPLEMENTED` and its check. New methods (and entries in the dispatch table, here named `_REAL`, consulted like `_EXACT`):

```python
    def radians(self, name: str, x: Num) -> Decimal:
        """The argument as a Decimal wide enough for the reduction mod π/2."""
        v = x.value
        digits = max((v.numerator.bit_length() - v.denominator.bit_length()) * 30103 // 100000 + 1, 0)
        if digits > _TRIG_MAX_DIGITS:
            raise LimitExceeded(
                f"the argument of {name} is too large",
                hint=f"at most 10^{_TRIG_MAX_DIGITS} in magnitude",
            )
        return _decimal(v, _context(_WORK_PRECISION + digits + 25))

    def trig(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        if x.value == 0:
            return Num(Fraction(1 if name == "cos" else 0), x.exact)
        with _decimal_errors(self.limits):
            s, c = transcendental.sin_cos(self.radians(name, x), _WORK_PRECISION)
            if name == "sin":
                value = s
            elif name == "cos":
                value = c
            else:
                if not c or (not x.exact and c.adjusted() < _POLE):
                    raise MathError("tan is not defined here", hint="the argument is at a pole of tan")
                value = self.ctx.divide(s, c)
        return self.finish(self.inexact(value), False)

    def arc(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        v = x.value
        if name == "atan":
            if v == 0:
                return Num(Fraction(0), x.exact)
            with _decimal_errors(self.limits):
                value = transcendental.atan(_decimal(v, self.ctx), _WORK_PRECISION)
            return self.finish(self.inexact(value), False)
        if abs(v) > 1:
            raise MathError(f"{name} of a number outside [-1; 1]", hint=f"{name} needs a value from -1 to 1")
        if (name == "asin" and v == 0) or (name == "acos" and v == 1):
            return Num(Fraction(0), x.exact)
        ctx = _context(_WORK_PRECISION + 10)
        with _decimal_errors(self.limits):
            half_pi = ctx.divide(transcendental.pi(ctx.prec), Decimal(2))
            if name == "asin":
                if abs(v) == 1:
                    value = half_pi if v > 0 else half_pi.copy_negate()
                else:  # 1 - v^2 is computed in rationals: no cancellation near 1
                    ratio = ctx.divide(_decimal(v, ctx), ctx.sqrt(_decimal(1 - v * v, ctx)))
                    value = transcendental.atan(ratio, ctx.prec)
            elif v == -1:
                value = ctx.multiply(half_pi, Decimal(2))
            else:  # acos(v) = 2 atan(sqrt((1 - v) / (1 + v)))
                ratio = ctx.sqrt(_decimal((1 - v) / (1 + v), ctx))
                value = ctx.multiply(transcendental.atan(ratio, ctx.prec), Decimal(2))
        return self.finish(self.inexact(value), False)

    def hyperbolic(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        if x.value == 0:
            return Num(Fraction(1 if name == "cosh" else 0), x.exact)
        if name == "tanh" and abs(x.value) > 200:  # 1 - tanh < 1e-173: beyond the working digits
            return Num(Fraction(1 if x.value > 0 else -1), False)
        if abs(x.value) * 100 > self.limits.max_digits * _EXP_RATIO:
            raise _too_many_digits(self.limits)
        with _decimal_errors(self.limits):
            s, c = transcendental.sinh_cosh(_decimal(x.value, self.ctx), _WORK_PRECISION)
            value = s if name == "sinh" else c if name == "cosh" else self.ctx.divide(s, c)
        return self.finish(self.inexact(value), False)

    def log(self, name: str, args: list[Num]) -> Num:
        x = args[0]
        if name == "log" and len(args) == 1:
            return self.logarithm("ln", x) if x.value > 0 else self.logarithm("log", x)
        base = Num(Fraction(2), True) if name == "log2" else args[1]
        if x.value <= 0:
            raise MathError(f"{name} of a number that is not positive", hint=f"{name} needs a value above 0")
        if base.value <= 0 or base.value == 1:
            raise MathError("the base of a logarithm must be positive and not 1",
                            hint="write `log(x; 2)` for a base-2 logarithm")
        ctx = _context(_WORK_PRECISION + 10)
        with _decimal_errors(self.limits):
            value = ctx.divide(_ln(x.value, self.limits), _ln(base.value, self.limits))
        exact = self.rational_log(x.value, base.value, value) if x.exact and base.exact else None
        if exact is not None:
            return Num(exact, True)
        return self.finish(self.inexact(value), False)

    def rational_log(self, x: Fraction, base: Fraction, estimate: Decimal) -> Fraction | None:
        """p/m with x^m == base^p exactly (m <= 64), found from the estimate and then proved."""
        if x == 1:
            return Fraction(0)
        guess = Fraction(estimate).limit_denominator(64)
        if abs(Fraction(estimate) - guess) > Fraction(1, 10**40):
            return None
        p, m = guess.numerator, guess.denominator
        if abs(p) > self.limits.max_exponent:
            return None
        bits = max(x.numerator.bit_length(), x.denominator.bit_length()) * m
        bits = max(bits, max(base.numerator.bit_length(), base.denominator.bit_length()) * abs(p))
        if bits * 100 > self.limits.max_digits * _BIT_RATIO:
            return None  # too large to prove: the value stays inexact
        return guess if x**m == base**p else None
```

`_REAL = {"sin": trig, "cos": trig, "tan": trig, "asin": arc, "acos": arc, "atan": arc, "sinh": hyperbolic, "cosh": hyperbolic, "tanh": hyperbolic, "log": log, "log2": log}`. The existing `logarithm("ln"/"log10", …)` stays for `ln` and `log10`; the message for `log(-1)` uses the name `log` (the test only needs `MathError`). `1 - 10^-40` near 1 in `ln`'s divisor: `_ln` already widens near 1.

- [ ] **Step 5: Run** — `uv run pytest tests/kernel/test_transcendental.py tests/kernel/test_evaluate.py -q` — Expected: all pass. Then `uv run lint-imports` — Expected: the contract "sympy only in the worker" still holds for `behemath.kernel.expr` (mpmath is imported by tests only; grep `src/` for `mpmath` outside `kernel/symbolic`: none).

---

### Task 6: The same names in the symbolic verbs

**Files:**
- Modify: `src/behemath/kernel/symbolic/translate.py` (`_call`, `_call_domain`, `_check_call`), `src/behemath/kernel/symbolic/printer.py`
- Test: `tests/kernel/test_symbolic_translate.py`, `tests/test_operations_symbolic.py` (additions)

**Interfaces:**
- Consumes: `translate.FUNCTIONS`, `D1_LEGACY` (Task 2); the `factorial` and degree nodes (Task 3).
- Produces: every table name except `round` translates; `printer.text` writes each back in the input grammar; `outside_grammar` no longer lists `factorial`, `binomial`, `Mod`, `sign`, `FallingFactorial`.

- [ ] **Step 1: Write the failing tests** (in `test_symbolic_translate.py`, with that file's helper for "parse and translate"; shown here with `translate.expression` and `Symbols`)

```python
def tr(text: str) -> Any:
    return translate.expression(text, "en", translate.Symbols(), Limits())


@pytest.mark.parametrize(
    ("text", "want"),
    [("5!", "120"), ("factorial(4)", "24"), ("gcd(12; 18)", "6"), ("lcm(4; 6)", "12"),
     ("comb(5; 2)", "10"), ("perm(5; 2)", "20"), ("mod(-7; 3)", "2"), ("mod(7; -3)", "-2"),
     ("trunc(-5/2)", "-2"), ("trunc(5/2)", "2"), ("sign(-3)", "-1"), ("sum(1; 2; 3)", "6"),
     ("mean(1; 2; 6)", "3"), ("root(27; 3)", "3"), ("root(-8; 3)", "-2"), ("log2(8)", "3"),
     ("log(8; 2)", "3"), ("sin(30°)", "1/2"), ("cos(pi/3)", "1/2")],
)  # fmt: skip
def test_w1_functions_at_numbers(text: str, want: str) -> None:
    assert printer.text(tr(text)) == want


@pytest.mark.parametrize(
    "text",
    ["factorial(n)", "n!", "comb(n, k)", "perm(n, k)", "mod(x, 3)", "sign(x)", "x!/(x - 1)!"],
)
def test_w1_symbolic_forms_print_in_the_input_grammar(text: str) -> None:
    expr = tr(text)
    written = printer.text(expr)
    assert printer.outside_grammar(expr) == []
    assert tr(written) == expr  # the printed text parses back to the same object


def test_sum_and_mean_are_plain_arithmetic() -> None:
    assert printer.text(tr("sum(x; y; 1)")) == "x + y + 1"
    assert printer.text(tr("mean(x; y)")) == "x/2 + y/2"
    assert printer.text(tr("root(x; 3)")) == "x^(1/3)"
    assert printer.text(tr("log2(x)")) == "ln(x)/ln(2)"


def test_a_new_name_is_a_symbol_unless_called() -> None:
    assert printer.text(tr("sum + mean")) == "mean + sum"
    assert printer.text(tr("2*gcd + root")) == "2*gcd + root"
    for old in ("sin", "log", "sqrt", "max"):
        with pytest.raises(InvalidInput, match="is a function"):
            tr(f"{old} + 1")


@pytest.mark.parametrize("text", ["gcd(x; 6)", "lcm(2; y)", "gcd(1/2; 3)", "factorial(-1)", "(-2)!",
                                  "comb(-1; 2)", "mod(5; 0)", "root(x; 0)", "root(x; y)", "round(x)"])  # fmt: skip
def test_w1_symbolic_refusals(text: str) -> None:
    with pytest.raises((InvalidInput, MathError)):
        tr(text)
```

and in `tests/test_operations_symbolic.py`:

```python
def test_w1_names_through_the_verbs() -> None:
    assert ok("simplify", expression="(n + 1)! / n!")["expression"] == "n + 1"
    assert ok("differentiate", expression="root(x; 3)", by="x")["expression"] in {
        "1/(3*x^(2/3))", "x^(-2/3)/3"}
    assert ok("substitute", expression="comb(n; 2)", values="n=5")["expression"] == "10"
    assert ok("solve", equations=["log(x; 2) = 3"])["solutions"][0]["x"]["expression"] == "8"
    assert ok("simplify", expression="sum + mean")["expression"] == "mean + sum"
```

- [ ] **Step 2: Run** — Expected: FAIL (`not available yet`).

- [ ] **Step 3: `translate.py`.** Replace the `not available yet` line of `_call` with a call to `_new(name, args, symbols, limits, node)`, placed before the `_ONE_ARGUMENT` lookup:

```python
def _whole(name: str, args: tuple[Any, ...], nonnegative: bool) -> None:
    """Number arguments must be whole (and not negative); symbols are let through."""
    for arg in args:
        if arg.free_symbols:
            continue
        if not arg.is_integer or (nonnegative and arg.is_negative):
            kind = "whole numbers that are not negative" if nonnegative else "whole numbers"
            raise MathError(f"{name} needs {kind}", hint=f"got {_shown(arg)}")


def _new(name: str, args: tuple[Any, ...], symbols: Symbols, limits: Limits, node: Call) -> Any:
    x = args[0]
    if name == "sum":
        return sympy.Add(*args)
    if name == "mean":
        return sympy.Add(*args) / len(args)
    if name == "log2":
        return sympy.log(x, 2)
    if name == "sign":
        return sympy.sign(x)
    if name == "trunc":
        return sympy.sign(x) * sympy.floor(sympy.Abs(x))
    if name == "root":
        degree = args[1]
        if not degree.is_Integer or degree == 0:
            raise MathError("root needs a whole degree that is not 0",
                            hint="write `root(x; 3)` for the cube root")
        return _power(x, sympy.Rational(1, int(degree)), limits, symbols, node)
    if name == "mod":
        if not args[1].free_symbols and _zero(args[1]):
            raise MathError("division by zero", hint="mod needs a divisor that is not 0")
        symbols.require("!=", args[1])
        return sympy.Mod(x, args[1])
    if name in ("gcd", "lcm"):
        if any(arg.free_symbols for arg in args):
            raise InvalidInput(f"`{name}` needs numbers", hint="its arguments may not hold a symbol")
        _whole(name, args, False)
        return (sympy.igcd if name == "gcd" else sympy.ilcm)(*(int(a) for a in args))
    _whole(name, args, True)
    if name == "factorial":
        if not x.free_symbols and x > limits.max_digits:
            raise LimitExceeded("the result has too many digits",
                                hint=f"the limit is {limits.max_digits} digits")
        return sympy.factorial(x)
    if name == "comb":
        return sympy.binomial(*args)
    return sympy.ff(*args)  # perm(n; k) = n (n-1) ... (n-k+1)
```

`_power(...)`'s `node` parameter is typed `Node | None`: pass the call node. In `_call_domain` add `log2` to the `("ln", "log10")` branch and, for `root` with an even whole degree, `symbols.require(">=", args[0])`. In `_check_call` add `log2` to the logarithm tuple. `sympy.igcd(0, 0)` is 0 and `sympy.ilcm` of a zero is 0: both fine. `sympy.Integer(...)` must wrap the `igcd`/`ilcm` result if it comes back as a Python `int`.

- [ ] **Step 4: `printer.py`.** Add `"factorial", "binomial", "Mod", "sign", "FallingFactorial"` to `_WRITABLE` and the methods:

```python
    def _print_factorial(self, expr: Any) -> str:
        return f"factorial({self._print(expr.args[0])})"

    def _print_binomial(self, expr: Any) -> str:
        return f"comb({self._print(expr.args[0])}, {self._print(expr.args[1])})"

    def _print_FallingFactorial(self, expr: Any) -> str:
        return f"perm({self._print(expr.args[0])}, {self._print(expr.args[1])})"

    def _print_Mod(self, expr: Any) -> str:
        return f"mod({self._print(expr.args[0])}, {self._print(expr.args[1])})"

    def _print_sign(self, expr: Any) -> str:
        return f"sign({self._print(expr.args[0])})"
```

If the numeric paths of `ops.py` (`_FLOAT_FUNCTIONS`, `_MP_FUNCTIONS` near line 3124, used by the numeric root search) meet `factorial`, `binomial`, `Mod` or `FallingFactorial`, they must refuse cleanly as they do today for any class they do not know; add one test (`solve` of `x! = 24`) that the document is either a correct result or an `ok: false` with a behemath error code, never an internal error.

- [ ] **Step 5: Run** — `uv run pytest tests/kernel/test_symbolic_translate.py tests/kernel/test_symbolic_ops.py tests/kernel/test_symbolic_review2.py tests/kernel/test_symbolic_review3.py tests/kernel/test_symbolic_selfcheck.py tests/test_operations_symbolic.py -q` — Expected: all pass.

---

### Task 7: Dependency order of definitions

**Files:**
- Create: `src/behemath/kernel/expr/sheet.py`, `tests/kernel/test_sheet.py`
- Modify: `src/behemath/kernel/expr/evaluate.py` (rename `_names_in` to `names_in`, keeping its one caller; add `evaluate_sheet`)

**Interfaces:**
- Produces:
  - `evaluate.names_in(node: Node) -> list[str]` (public; bare names only, in order of first use)
  - `sheet.order(uses: Mapping[str, Sequence[str]]) -> list[str]` — `uses[name]` are the definition names that `name`'s expression uses; returns every name, dependencies first, ties in the order written; raises `InvalidInput("definitions refer to each other in a circle", hint="a → b → a")`.
  - `evaluate.evaluate_sheet(definitions: Sequence[tuple[str, Node, str]], final: tuple[Node, str] | None, variables: Mapping[str, Num], limits: Limits, rounding: Rounding = "half_up", trace: Trace | None = None, notes: list[str] | None = None) -> tuple[dict[str, Num], Num | None]` — `definitions` are `(name, tree, source)` **already in dependency order**; values are returned rounded for display (`shown`), in that order; inside, each definition sees the others at working precision.

- [ ] **Step 1: Write the failing tests**

```python
# tests/kernel/test_sheet.py
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, MathError
from behemath.kernel.expr.evaluate import evaluate, evaluate_sheet, names_in
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.expr.sheet import order
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace

L = Limits()


def test_order_puts_dependencies_first_and_keeps_written_order() -> None:
    assert order({"c": ["a", "b"], "a": [], "b": ["a"]}) == ["a", "b", "c"]
    assert order({"x": [], "y": [], "z": []}) == ["x", "y", "z"]
    assert order({"tax": ["margin"], "margin_pct": ["margin"], "margin": []}) == [
        "margin", "tax", "margin_pct"]  # fmt: skip


@pytest.mark.parametrize(
    ("uses", "cycle"),
    [({"a": ["a"]}, "a → a"), ({"a": ["b"], "b": ["a"]}, "a → b → a"),
     ({"k": [], "a": ["b"], "b": ["c"], "c": ["a"]}, "a → b → c → a")],
)  # fmt: skip
def test_a_cycle_is_named(uses: dict[str, list[str]], cycle: str) -> None:
    with pytest.raises(InvalidInput) as info:
        order(uses)
    assert info.value.hint == cycle


def test_a_long_chain_does_not_recurse() -> None:
    uses = {f"d{i}": [f"d{i - 1}"] if i else [] for i in range(200)}
    assert order(dict(reversed(uses.items()))) == [f"d{i}" for i in range(200)]


def sheet(defs: dict[str, str], final: str | None = None, variables: dict[str, F] | None = None,
          trace: Trace | None = None) -> tuple[dict[str, Num], Num | None]:  # fmt: skip
    vs = {k: Num(v) for k, v in (variables or {}).items()}
    declared = set(vs) | set(defs)
    trees = {n: parse_expression(t, "en", L, declared=declared) for n, t in defs.items()}
    names = order({n: [u for u in names_in(tree) if u in defs] for n, tree in trees.items()})
    last = None if final is None else (parse_expression(final, "en", L, declared=declared), final)
    return evaluate_sheet([(n, trees[n], defs[n]) for n in names], last, vs, L, "half_up", trace)


def test_the_spec_example() -> None:
    values, headline = sheet(
        {"margin": "revenue - cost", "margin_pct": "margin / revenue * 100", "tax": "margin * 20%"},
        variables={"revenue": F("1250.5"), "cost": F(830)},
    )
    assert headline is None
    assert list(values) == ["margin", "margin_pct", "tax"]
    assert values["margin"] == Num(F("420.5")) and values["tax"] == Num(F("84.1"))
    assert values["margin_pct"] == Num(F("420.5") / F("1250.5") * 100, True)


def test_values_pass_unrounded() -> None:
    values, headline = sheet({"a": "sqrt(2)", "b": "a * a"}, "b - 2")
    direct = evaluate(parse_expression("sqrt(2) * sqrt(2) - 2", "en", L), "", {}, L)
    assert headline == direct  # the same as one expression: nothing was rounded between
    assert values["a"].exact is False
    third, _ = sheet({"t": "1 / 3", "one": "t * 3"})
    assert third["one"] == Num(F(1), True)


def test_one_trace_with_a_note_per_definition() -> None:
    trace = Trace()
    sheet({"b": "a + 1", "a": "2 * 3", "c": "7"}, "b * 2", trace=trace)
    assert [(s.op, s.note) for s in trace.steps] == [
        ("multiply", "= a"), ("add", "= b"), ("value", "= c"), ("multiply", None)]  # fmt: skip


def test_an_error_names_its_definition() -> None:
    with pytest.raises(MathError) as info:
        sheet({"a": "5", "bad": "1 / (a - a)"})
    assert info.value.message.startswith("`bad`: division by zero")
    assert info.value.hint is not None and "a - a" in info.value.hint
```

- [ ] **Step 2: Run** — Expected: FAIL at import.

- [ ] **Step 3: `sheet.py`**

```python
"""Formula sheets: the order in which definitions are computed (expansion spec 5.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from behemath.kernel.errors import InvalidInput


def order(uses: Mapping[str, Sequence[str]]) -> list[str]:
    """Every name, dependencies first; among the ready ones, the order written. Iterative."""
    done: list[str] = []
    placed: set[str] = set()
    remaining = list(uses)
    while remaining:
        ready = [n for n in remaining if all(u in placed for u in uses[n])]
        if not ready:
            raise InvalidInput(
                "definitions refer to each other in a circle", hint=_cycle(uses, remaining)
            )
        done.append(ready[0])
        placed.add(ready[0])
        remaining.remove(ready[0])
    return done


def _cycle(uses: Mapping[str, Sequence[str]], remaining: Sequence[str]) -> str:
    """One cycle among the stuck names, as `a → b → a`, starting at the first written."""
    stuck = set(remaining)
    for start in remaining:
        path = [start]
        while True:
            following = next((u for u in uses[path[-1]] if u in stuck), None)
            if following is None:
                break
            if following in path:
                if following == start:
                    return " → ".join([*path, start])
                break
            path.append(following)
    return " → ".join(remaining)
```

`order` picks one name per pass (quadratic, at most 200 names: 40 000 checks). The spec example orders `tax` before `margin_pct` only if written so; the test pins "ready names in written order", so with `margin` written last the result is `margin, tax, margin_pct` as the test's dict writes them — keep the test's expectation in step with its input order if you change either. Walk `_cycle` by hand for the three parametrized cases before running.

- [ ] **Step 4: `evaluate_sheet`** in `evaluate.py` (add `import dataclasses`; `BehemathError` is the common base in `kernel/errors.py` — use the real base-class name found there):

```python
def evaluate_sheet(
    definitions: Sequence[tuple[str, Node, str]],
    final: tuple[Node, str] | None,
    variables: Mapping[str, Num],
    limits: Limits,
    rounding: Rounding = "half_up",
    trace: Trace | None = None,
    notes: list[str] | None = None,
) -> tuple[dict[str, Num], Num | None]:
    """Definitions in the order given (dependencies first), then the final expression.

    One evaluator runs them all: a definition sees the others at working precision, so the
    result is the one a single expression would give, and there is one trace. The step that
    completes a definition carries the note `= <name>`.
    """
    known = dict(variables)
    runner = _Evaluator("", known, limits, rounding, trace, notes)
    values: dict[str, Num] = {}
    for name, node, source in definitions:
        runner.source = source
        before = runner.steps
        try:
            raw = runner.guarded(node)
        except (InvalidInput, MathError, LimitExceeded) as exc:
            raise type(exc)(f"`{name}`: {exc.message}", hint=exc.hint) from None
        if runner.steps == before:
            runner.record("value", [raw], raw, f"= {name}")
        elif trace is not None and trace.steps and not trace.truncated:
            last = trace.steps[-1]
            mark = f"= {name}" if last.note is None else f"{last.note}; = {name}"
            trace.steps[-1] = dataclasses.replace(last, note=mark)
        known[name] = raw
        values[name] = shown(raw)
    if final is None:
        return values, None
    runner.source = final[1]
    runner.steps = 0
    return values, runner.run(final[0])
```

and in `_Evaluator` split `run` so both share the recursion guard:

```python
    def guarded(self, node: Node) -> Num:
        try:
            return self.eval(node)
        except RecursionError:
            raise LimitExceeded(... the existing message and hint ...) from None

    def run(self, node: Node) -> Num:
        result = self.guarded(node)
        if self.steps == 0:
            self.record("value", [result], result)
        return shown(result)
```

`known` is the same dict object the evaluator holds as `self.variables` (its annotation is `Mapping`; pass the dict). The error classes must accept `(message, hint=...)` and expose `.message` and `.hint`, as `Call.number` in `operations/common.py` already relies on.

- [ ] **Step 5: Run** — `uv run pytest tests/kernel/test_sheet.py tests/kernel/test_evaluate.py tests/kernel/test_trace.py -q` — Expected: all pass.

---

### Task 8: `define` on `calculate`

**Files:**
- Modify: `src/behemath/operations/arith.py:36-61`, `src/behemath/catalogue.py:38-49`
- Test: `tests/test_define.py`; `tests/test_parity.py` (one more case)

**Interfaces:**
- Consumes: `sheet.order`, `evaluate.names_in`, `evaluate.evaluate_sheet` (Task 7); `functions.NAMES`, `CONSTANTS` (Task 2).
- Produces: `CalculateArgs.expression: str | None`, `CalculateArgs.define: dict[str, str]`; `arith.CalculateResult(ValueResult)` with `values: dict[str, Headline] | None`; `arith.calculate_lines(doc) -> list[str]`; `arith.MAX_DEFINITIONS = 200`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_define.py
import json

import pytest

from behemath.cli import app
from behemath.config import Settings
from behemath.run import SchemaError, execute

S = Settings()
EXAMPLE = {
    "define": {"margin": "revenue - cost", "margin_pct": "margin / revenue * 100",
               "tax": "margin * 20%"},
    "vars": {"revenue": 1250.5, "cost": 830},
}  # fmt: skip


def ok(**args: object) -> dict[str, object]:
    doc, code = execute("calculate", args, S)
    assert code == 0, doc
    return doc


def fail(**args: object) -> dict[str, str]:
    doc, code = execute("calculate", args, S)
    assert code != 0 and doc["ok"] is False
    return doc["error"]  # type: ignore[return-value]


def test_the_spec_example_returns_three_values_and_one_trace() -> None:
    doc = ok(**EXAMPLE, steps=True)
    assert "value" not in doc and "formatted" not in doc and "exact" not in doc
    assert list(doc["values"]) == ["margin", "margin_pct", "tax"]  # type: ignore[call-overload]
    assert doc["values"]["margin"] == {"value": "420.5", "exact": True, "formatted": "420.5"}  # type: ignore[index]
    assert doc["values"]["tax"]["value"] == "84.1"  # type: ignore[index]
    assert doc["values"]["margin_pct"] == {  # type: ignore[index]
        "value": "33.626549", "exact": False, "formatted": "33.626549"}  # fmt: skip
    notes = [s["note"] for s in doc["steps"] if s.get("note")]  # type: ignore[union-attr]
    assert notes == ["= margin", "= margin_pct", "= tax"]


def test_with_an_expression_the_headline_is_its_value() -> None:
    doc = ok(**EXAMPLE, expression="margin - tax")
    assert (doc["value"], doc["exact"]) == ("336.4", True)
    assert len(doc["values"]) == 3  # type: ignore[arg-type]


def test_without_define_the_document_is_as_before() -> None:
    assert ok(expression="0.1 + 0.2") == {"ok": True, "value": "0.3", "exact": True, "formatted": "0.3"}


def test_any_order_and_unrounded_passing() -> None:
    doc = ok(define={"one": "t * 3", "t": "1 / 3"})
    assert list(doc["values"]) == ["t", "one"]  # type: ignore[call-overload]
    assert doc["values"]["one"] == {"value": "1", "exact": True, "formatted": "1"}  # type: ignore[index]
    doc = ok(define={"a": "sqrt(2)", "b": "a ^ 2"}, expression="b", places=40)
    assert doc["value"] == "2." + "0" * 40 and doc["exact"] is False


def test_places_locale_and_numbers_apply_to_every_value() -> None:
    doc = ok(define={"a": "10000 / 3"}, places=2, locale="ru", numbers="json")
    assert doc["values"]["a"] == {"value": 3333.33, "exact": False, "formatted": "3 333,33"}  # type: ignore[index]


@pytest.mark.parametrize(
    ("args", "words"),
    [
        ({"define": {"a": "b", "b": "a"}}, "circle"),
        ({"define": {"a": "a + 1"}}, "circle"),
        ({"define": {"revenue": "1"}, "vars": {"revenue": 2}}, "also in vars"),
        ({"define": {"sin": "1"}}, "function"),
        ({"define": {"mean": "1"}}, "function"),
        ({"define": {"sqrt": "1"}}, "function"),
        ({"define": {"pi": "3"}}, "constant"),
        ({"define": {"2x": "1"}}, "bad name"),
        ({"define": {"a": "b + 1"}}, "unknown name `b`"),
        ({"define": {"a": ""}}, "empty expression"),
    ],
)
def test_invalid_input(args: dict[str, object], words: str) -> None:
    error = fail(**args)
    assert error["code"] == "invalid_input" and words in error["message"]


def test_a_failing_definition_is_named() -> None:
    error = fail(define={"a": "5", "bad": "1 / (a - a)"})
    assert error["code"] == "math_error" and error["message"].startswith("`bad`: division by zero")
    error = fail(define={"a": "1 +"})
    assert error["code"] == "invalid_input" and error["message"].startswith("`a`: ")


def test_limits() -> None:
    assert ok(define={f"d{i}": "1" for i in range(200)})["ok"] is True
    error = fail(define={f"d{i}": "1" for i in range(201)})
    assert error["code"] == "limit_exceeded" and "200" in error["hint"]
    error = fail(define={"a": "1 + " * 600 + "1"})
    assert error["code"] == "limit_exceeded" and error["message"].startswith("`a`: ")


def test_neither_expression_nor_define_is_a_schema_error() -> None:
    with pytest.raises(SchemaError):
        execute("calculate", {}, S)
    with pytest.raises(SchemaError):
        execute("calculate", {"define": {}}, S)


def test_verify_and_calculate_units_do_not_take_define() -> None:
    with pytest.raises(SchemaError):
        execute("verify", {"expression": "1", "claimed": "1", "define": {"a": "1"}}, S)
    with pytest.raises(SchemaError):
        execute("calculate-units", {"expression": "1 m", "define": {"a": "1"}}, S)


def test_human_mode(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "args.json"
    path.write_text(json.dumps(EXAMPLE))
    app.main(["calculate", "--input", str(path)])
    assert capsys.readouterr().out.splitlines() == [
        "margin = 420.5", "margin_pct ≈ 33.626549", "tax = 84.1"]  # fmt: skip
    path.write_text(json.dumps({**EXAMPLE, "expression": "margin - tax"}))
    app.main(["calculate", "--input", str(path)])
    assert capsys.readouterr().out.splitlines() == [
        "margin = 420.5", "margin_pct ≈ 33.626549", "tax = 84.1", "336.4"]  # fmt: skip
```

Before changing code, record what human mode prints today for `--expression "1 / 3"` and `--expression "0.1 + 0.2"` (`uv run behemath calculate --expression "1 / 3"`) and add a test that pins both lines; they must not change. If `execute` reports a schema fault differently from raising `SchemaError` (read `run.py`), write the two schema tests in the form the neighbouring tests of `tests/test_run.py` use. If `app.main` exits through `SystemExit`, wrap the calls as `tests/test_cli.py` does. In `tests/test_parity.py` add `EXAMPLE` (with `"steps": true`) to the cases compared between the CLI and MCP, in the way that file adds extra cases per verb.

- [ ] **Step 2: Run** — `uv run pytest tests/test_define.py -q` — Expected: FAIL (`define` is an extra field).

- [ ] **Step 3: Implement in `arith.py`**

```python
MAX_DEFINITIONS = 200


class CalculateArgs(CommonArgs):
    expression: str | None = None
    vars: dict[str, Number] = Field(default_factory=dict)
    define: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _something_to_compute(self) -> CalculateArgs:
        if self.expression is None and not self.define:
            raise ValueError("give `expression`, `define`, or both")
        return self


class CalculateResult(ValueResult):
    values: dict[str, Headline] | None = None


def _definition_names(define: Mapping[str, str], variables: Mapping[str, Num]) -> None:
    if len(define) > MAX_DEFINITIONS:
        raise LimitExceeded("too many definitions", hint=f"the limit is {MAX_DEFINITIONS}")
    for name in define:
        if _NAME.fullmatch(name) is None:
            raise InvalidInput(
                f"bad name {name!r} in define",
                hint="a name is letters, digits and `_`, not starting with a digit",
            )
        if name in variables:
            raise InvalidInput(
                f"`{name}` is defined and also in vars", hint="give each name once"
            )
        if name in NAMES or name in CONSTANTS:
            kind = "function" if name in NAMES else "constant"
            raise InvalidInput(
                f"`{name}` is a {kind} name and cannot be defined", hint="pick another name"
            )


def _named(name: str, exc: InvalidInput | LimitExceeded) -> Exception:
    return type(exc)(f"`{name}`: {exc.message}", hint=exc.hint)


def calculate(args: CalculateArgs, call: Call) -> dict[str, Any]:
    variables = read_vars(args.vars, call)
    limits = call.settings.limits
    notes: list[str] = []
    if not args.define:
        assert args.expression is not None
        tree = parse_expression(args.expression, call.locale, limits, declared=set(variables))
        value = evaluate(tree, args.expression, variables, limits, call.rounding, call.trace, notes)
        return with_notes(call.headline(value), notes)
    _definition_names(args.define, variables)
    declared = set(variables) | set(args.define)
    trees: dict[str, Node] = {}
    for name, text in args.define.items():
        try:
            trees[name] = parse_expression(text, call.locale, limits, declared=declared)
        except (InvalidInput, LimitExceeded) as exc:
            raise _named(name, exc) from None
    names = order({n: [u for u in names_in(t) if u in trees] for n, t in trees.items()})
    final = None
    if args.expression is not None:
        final = (
            parse_expression(args.expression, call.locale, limits, declared=declared),
            args.expression,
        )
    values, headline = evaluate_sheet(
        [(n, trees[n], args.define[n]) for n in names],
        final, variables, limits, call.rounding, call.trace, notes,
    )
    doc: dict[str, Any] = {} if headline is None else call.headline(headline)
    doc["values"] = {name: call.headline(num) for name, num in values.items()}
    return with_notes(doc, notes)


def calculate_lines(doc: Mapping[str, Any]) -> list[str]:
    """`name = value` (or `name ≈ value`) per definition, then the headline when there is one."""
    lines = [
        f"{name} {'=' if cell['exact'] else INEXACT} {cell['formatted']}"
        for name, cell in (doc.get("values") or {}).items()
    ]
    if "formatted" in doc:
        lines.append(<the line the CLI prints today for a document with `formatted`>)
    return lines
```

The empty-text case (`{"a": ""}`) gets its "`a`: empty expression" from `parse_expression`'s own error through `_named`; the test's `words` (`"empty expression"`) is a substring of it. `names_in` returns names used as **bare names**; a definition called as a function (`a(2)`) is refused by the evaluator ("`a` is a variable, not a function") because definitions are in `variables` when it runs. For the last line of `calculate_lines`, read `cli._show` (`cli.py:232-260`) and write exactly what its `"formatted" in doc` branch prints, so the two pinned lines of today stay. Imports: `model_validator` from pydantic; `Node` from `kernel.expr.tree`; `evaluate_sheet`, `names_in` from `kernel.expr.evaluate`; `order` from `kernel.expr.sheet`; `NAMES` from `kernel.expr.functions`; `INEXACT`, `Headline` from `operations.common`.

- [ ] **Step 4: Catalogue.** In `catalogue.py` the `calculate` entry becomes:

```python
    Operation(
        "calculate",
        "A",
        "Evaluate an arithmetic expression exactly (+ - * / ^, n!, sqrt, ln, log(x; b), sin, "
        "gcd, ... ; 30° is degrees, 1e3 is 1000); use it instead of computing yourself. "
        "`define` takes several named formulas that may use each other and returns every "
        "value in one call. Odd roots of negative numbers are real ((-8)^(1/3) = -2, with a "
        "note).",
        arith.CalculateArgs,
        arith.CalculateResult,
        arith.calculate,
        {"expression": "620 × 24 × 30"},
        pinned=True,
        human=arith.calculate_lines,
    ),
```

The CLI generates options from the model: `expression` is now optional there. Check `behemath calculate --help` still lists `--expression` and that `behemath calculate` with no arguments exits 2 with a usage error. `define` holds expressions that contain `;`, so if the CLI's shorthand for mappings splits on `;` (see `_has_pairs` in `cli.py`), `define` must come through `--input` only: exclude it from the shorthand and say so in `--help` text.

- [ ] **Step 5: Run** — `uv run pytest tests/test_define.py tests/test_operations_arith.py tests/test_cli.py tests/test_cli_repeats.py tests/test_mcp.py tests/test_parity.py tests/test_gateway_contract.py -q` — Expected: all pass (`test_gateway_contract` may fail on README until Task 9 if it compares summaries; if so, note it and go on).

---

### Task 9: Surfaces, docs, version

**Files:**
- Modify: `src/behemath/operations/health.py` (one more self-test case), `README.md`, `CHANGELOG.md`, `AGENTS.md` (status line), `CONTRIBUTING.md:77` (only if the example must move), `pyproject.toml:3`, `uv.lock`, `tests/test_package.py:11`, `tests/test_health.py`, `tests/test_parity.py`

**Interfaces:**
- Consumes: everything above.
- Produces: version `0.1.4`; `SELFTEST` has a seventh row `("A", "5! + log(8; 2) + sin(0)", _functions)`.

- [ ] **Step 1: Failing tests.** In `tests/test_package.py` change the expected version to `"0.1.4"`. In `tests/test_health.py` add (and raise any pinned count of self-test cases from 6 to 7):

```python
def test_selftest_covers_the_w1_grammar() -> None:
    from behemath.operations.health import SELFTEST

    assert ("A", "5! + log(8; 2) + sin(0)") in [(area, case) for area, case, _ in SELFTEST]
```

In `tests/test_parity.py` add CLI = MCP cases for `calculate` with `{"expression": "sin(30°) + 5!"}`, `{"expression": "1e3"}`, `{"expression": "log(8; 2)", "steps": true}` and a failing `{"expression": "(-1)!"}`.

- [ ] **Step 2: Implement.** `health.py`:

```python
def _functions(call: Call) -> bool:
    text = "5! + log(8; 2) + sin(0)"
    limits = call.settings.limits
    value = evaluate(parse_expression(text, "en", limits), text, {}, limits)
    return value == Num(Fraction(123), True)
```

`pyproject.toml`: `version = "0.1.4"`; then `uv lock` (so `uv sync --locked` in `scripts/ci.sh` passes).

- [ ] **Step 3: README.** Update, keeping the file's own voice and tables: the version in the first paragraph and the status line (0.1.4, 2026-12-18); the install URL (`v0.1.4`, `behemath-0.1.4-py3-none-any.whl`); the `calculate` row of the operations table (regenerate it the way the README says its tables are made from the catalogue); a new short section "Expression grammar" listing the 32 functions grouped as in Global Constraints, `n!`, `°` and `deg`, e-notation, and which results are exact; a "Formula sheet" paragraph with the spec § 5.2 example and its result; and in "Known limits": `log(x; b)` is exact only up to a denominator of 64; `cos(pi/2)` prints `≈ 0` because `pi` is a 50-digit value (`simplify` gives the exact 0); trigonometric arguments up to 10^1000; `check` does not read the new functions; `deg` as a word is not read by the symbolic verbs; `gcd`/`lcm` take numbers only.

- [ ] **Step 4: CHANGELOG.** New section at the top:

```markdown
## 0.1.4 — 2026-12-18

Wave 1 of the expansion (`docs/specs/2026-12-18-behemath-expansion.md`): one function table,
more functions, and a formula sheet. Install as for 0.1.0 with `v0.1.4` and
`behemath-0.1.4-py3-none-any.whl`.

- Every verb that reads an expression now knows the same functions: `trunc`, `sign`, `log`
  (natural, or `log(x; b)` for base `b`), `log2`, `root(x; n)`, `sin`, `cos`, `tan`, `asin`,
  `acos`, `atan`, `sinh`, `cosh`, `tanh`, `factorial`, `gcd`, `lcm`, `comb`, `perm`, `mod`,
  `sum`, `mean`, next to the ten `calculate` had. `sin` and the others used to work in
  `simplify` and not in `calculate`.
- `n!` is the factorial. `30°` (and `30 deg` in `calculate`) is 30 degrees in radians.
- e-notation is a number: `1e3`, `2.5E-4`, in expressions, number arguments, `vars` and table
  cells.
- In `calculate`, trigonometric, logarithmic and exponential results carry 50 digits and are
  marked `exact: false`, except where the value is provably rational (`sin(0)`, `log(8; 2)`).
- `calculate` takes `define`: named formulas that may use each other, in any order. The
  result has `values` (one per name) and one trace; values pass between formulas unrounded.
- **Changed reading in the symbolic verbs:** `1e3` is now 1000 and `2e-3` is 0.002. Until now
  they read as `1*e3` and `2*e - 3`; write those with `*` or a space (`2e - 3`). A symbol
  declared in `for`, `by` or `values` with that spelling still wins.
- Calls that were refused for an unknown function now succeed. `check` and the text form of
  `verify` read prose exactly as before.
```

- [ ] **Step 5: AGENTS.md.** Prepend to the Status paragraph: `v0.1.4 (2026-12-18: wave 1 of the expansion spec `docs/specs/2026-12-18-behemath-expansion.md`: one function table, 22 more functions, `n!`, `°`, e-notation, `define` on `calculate`; 34 operations still; waves W2 to W9 follow, one plan and one patch release each) on ` and add the two new spec/plan files to the "Repo docs" table row for `docs/specs/` and `docs/plans/`.

- [ ] **Step 6: Whole-suite check.**

Run: `bash scripts/ci.sh` — Expected: exit 0.
Run the handoff's acceptance lines and read each document:

```bash
for e in 'sin(30°)' '5!' 'log(8; 2)' 'gcd(12; 18)' '1e3'; do uv run behemath calculate --expression "$e" --json; done
```

Expected: five `"ok": true` documents; `exact` is `false` for the first and `true` for the other four; values `0.5`, `120`, `3`, `6`, `1000`.

```bash
uv run python -X importtime -c "from behemath.cli import app; app.main(['calculate','--expression','1+1','--json'])" 2>&1 | grep -c -E "sympy|mpmath"
```

Expected: `0` (wrap in whatever keeps `SystemExit` from hiding the output, as `tests/test_cli.py` does).

Run: `bash scripts/beherouter_smoke.sh` — Expected: exit 0 (or 77 without network; say which).

---

### Task 10: Skill handoff to `beheskills`

**Files:**
- Create: the handoff file that skill `handoff` with target `beheskills` writes under `../beheskills/docs/handoffs/` (the registry in `HANDOFF.md` gives the slug and path)

**Interfaces:**
- Consumes: the README sections of Task 9.

- [ ] **Step 1:** Use skill `handoff` with target `beheskills`. The handoff asks for an update of `tools/behemath/SKILL.md` to behemath 0.1.4 and gives, verbatim from the README: the function list; `n!`, `°`/`deg`, e-notation; which `calculate` results are exact; `define` with the § 5.2 example and its result document; the changed reading of `1e3` and `2e-3` in the symbolic verbs; that `check` is unchanged. It names plan phase "item 20" and this repo's `HARNESS-DIVERGENCES.md`, and says that skills are edited only in beheskills and tested per `writing-skills`.
- [ ] **Step 2:** Run `bash ../scripts/snapshot-operator-docs.sh --commit` from the umbrella only if the controller asks: it is the umbrella's own backup commit and the one exception to the omp rule.

---

## Self-review (done while writing)

- **Spec coverage.** § 5.1 list of functions → Tasks 2, 4, 5, 6. `log`/`root`/`mod` meanings → Tasks 4, 5. `n!` and whole-number rules, `max_digits` → Tasks 3, 4. Radians and `°`/`deg` → Tasks 3, 5. 50 digits, exact cases → Task 5. Existing calls keep their reading (`vars`, declared names, D1 bare names) → Tasks 2, 3, 6. `check` unchanged → Task 1. e-notation everywhere and the D1 change → Task 3, CHANGELOG in Task 9. § 5.2 `define`: `values`, optional `expression`, unrounded passing, one trace with notes, 200 limit, `max_expression_chars`, not on `verify`/`calculate-units` → Tasks 7, 8. § 13 `health` self-test → Task 9. § 15 acceptance lines 2, 3 and "imports neither" → Tasks 5, 8, 9. § 14 README, registry (no pin change in W1), CHANGELOG, skill handoff → Tasks 9, 10.
- **Types.** `names_in`, `order`, `evaluate_sheet`, `scan_exponent`, `Kind.BANG`/`Kind.DEG`, `TABLE`/`NAMES`/`LEGACY`/`fits`/`wanted`, `sin_cos`/`atan`/`sinh_cosh`/`pi`, `CalculateResult`, `calculate_lines` are each defined once and used under that name.
- **Not fully written out, on purpose:** the lines of `ops.py` that pass `declared` (Task 3 step 6) and the exact last line of `calculate_lines` (Task 8) depend on code the implementer must read (`ops.py` is 4 500 lines); each has a test that decides it.
