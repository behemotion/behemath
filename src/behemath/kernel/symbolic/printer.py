"""SymPy results back to behemath's input grammar, LaTeX and numeric carriers (spec 6 D1)."""

from __future__ import annotations

import decimal
from typing import Any

import sympy
from sympy.printing.str import StrPrinter

_PRECISION = 50
_DIGIT_BITS = 3322  # 2^3322 is about 10^1000: larger or smaller values carry no decimal

# SymPy classes the input grammar can write (everything else is "outside the grammar").
_WRITABLE = frozenset(
    {
        "Add", "Mul", "Pow", "Integer", "Rational", "Half", "One", "Zero", "NegativeOne", "Two",
        "Symbol", "Pi", "Exp1", "ImaginaryUnit", "Infinity", "NegativeInfinity",
        "Abs", "Min", "Max", "floor", "ceiling", "log", "exp",
        "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh",
        "factorial", "binomial", "Mod", "sign", "FallingFactorial",
    }
)  # fmt: skip


_ALIASES = {"ComplexRootOf": "CRootOf"}  # the name SymPy users write


class _Printer(StrPrinter):  # type: ignore[misc]
    def _print_Pow(self, expr: Any, rational: bool = False) -> str:
        return str(super()._print_Pow(expr, rational)).replace("**", "^")

    def _print_Exp1(self, expr: Any) -> str:
        return "e"

    def _print_ImaginaryUnit(self, expr: Any) -> str:
        return "i"

    def _print_Infinity(self, expr: Any) -> str:
        return "inf"

    def _print_NegativeInfinity(self, expr: Any) -> str:
        return "-inf"

    def _print_log(self, expr: Any) -> str:
        return f"ln({self._print(expr.args[0])})"

    def _print_Abs(self, expr: Any) -> str:
        return f"abs({self._print(expr.args[0])})"

    def _print_Min(self, expr: Any) -> str:
        return "min(" + ", ".join(self._print(arg) for arg in expr.args) + ")"

    def _print_Max(self, expr: Any) -> str:
        return "max(" + ", ".join(self._print(arg) for arg in expr.args) + ")"

    def _print_ceiling(self, expr: Any) -> str:
        return f"ceil({self._print(expr.args[0])})"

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


def text(expr: Any) -> str:
    return str(_Printer().doprint(expr))


def latex(expr: Any) -> str:
    return str(sympy.latex(expr))


def outside_grammar(expr: Any) -> list[str]:
    """Sorted names of SymPy constructs the input grammar cannot write."""
    names = {type(node).__name__ for node in sympy.preorder_traversal(expr)}
    return sorted(_ALIASES.get(name, name) for name in names - _WRITABLE)


def _plain_decimal(value: Any) -> str:
    context = decimal.Context(prec=_PRECISION)
    number = context.create_decimal(str(value))
    digits = format(number, "f")
    if "." in digits:
        digits = digits.rstrip("0").rstrip(".")
    return digits or "0"


def number(expr: Any) -> dict[str, str] | None:
    """A real finite closed-form value as a rational or a 50-digit plain decimal."""
    if expr.free_symbols:
        return None
    if expr.is_Rational:
        return {"num": str(expr.p), "den": str(expr.q)}
    if expr.is_real is False:
        return None
    try:
        value = expr.evalf(_PRECISION)
    except (ArithmeticError, ValueError, OverflowError):
        return None
    if not value.is_Float:
        return None
    mantissa, exponent, bits = value._mpf_[1:]
    if not mantissa:  # underflowed to zero, or really zero
        return {"approx": "0"} if expr.is_zero is True else None
    if not -_DIGIT_BITS < exponent + bits <= _DIGIT_BITS:
        return None
    return {"approx": _plain_decimal(value)}
