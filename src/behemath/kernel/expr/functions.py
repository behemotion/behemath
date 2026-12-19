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
    one = (
        "sqrt abs floor ceil trunc sign ln log2 log10 exp sin cos tan asin acos atan sinh cosh tanh"
    )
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
# The names that existed before 0.2.0. `vars` refuses only these, so a variable called `sum`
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
