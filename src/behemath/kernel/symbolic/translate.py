"""Behemath parse trees to SymPy objects, node by node (spec 5.2.1, 9).

Text never reaches `sympify`, `parse_expr` or `eval`: the parser builds a tree and this module
builds SymPy objects from the tree alone.
"""

from __future__ import annotations

from typing import Any

import sympy

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.parser import parse_equation, parse_expression
from behemath.kernel.expr.tree import Binary, Call, Name, Node, Number, Unary
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale

_BIT_RATIO = 333  # bits per 100 decimal digits, as in the exact evaluator

_ONE_ARGUMENT: dict[str, Any] = {
    "sqrt": sympy.sqrt,
    "abs": sympy.Abs,
    "floor": sympy.floor,
    "ceil": sympy.ceiling,
    "ln": sympy.log,
    "exp": sympy.exp,
    "sin": sympy.sin,
    "cos": sympy.cos,
    "tan": sympy.tan,
    "asin": sympy.asin,
    "acos": sympy.acos,
    "atan": sympy.atan,
    "sinh": sympy.sinh,
    "cosh": sympy.cosh,
    "tanh": sympy.tanh,
}

FUNCTIONS: frozenset[str] = frozenset({*_ONE_ARGUMENT, "min", "max", "log", "log10"})
CONSTANTS: frozenset[str] = frozenset({"pi", "e", "inf"})
# Names SymPy prints for its own objects: as variables they would read like SymPy output.
RESERVED: frozenset[str] = frozenset({"oo", "zoo", "nan", "Lambda"})


class Symbols:
    """One SymPy symbol per name; real unless the complex domain is asked for.

    While translating it also records the domain of the expression as written, before SymPy's
    automatic simplification can erase it (`sqrt(x)*sqrt(x)` becomes `x`): `constraints` holds
    `(op, expr)` pairs meaning `expr op 0` with op one of `!=`, `>=`, `>` (real-domain readings;
    the caller adapts them to the complex domain). `odd_roots_read` is set when an odd root of a
    negative number was read as the real root (real domain only).
    """

    def __init__(self, complex_domain: bool = False) -> None:
        self.complex_domain = complex_domain
        self._symbols: dict[str, sympy.Symbol] = {}
        self.constraints: list[tuple[str, Any]] = []
        self.odd_roots_read = False
        # `b^e` with a symbolic exponent: the bases read as positive (solve notes it), the
        # exponents of `0^e`, and whether a negative number was raised to a symbolic power.
        self.positive_bases: list[Any] = []
        self.zero_power_exponents: list[Any] = []
        self.negative_base_power = False
        # Evaluation of an expression as written at given values (`substitute`): names are
        # replaced while translating, and every sub-expression that turns into a number is
        # checked before SymPy's simplification can hide it (`x/x` at 0, `sqrt(x)^2` at -4).
        self.values: dict[str, Any] | None = None

    def require(self, op: str, expr: Any) -> None:
        """Record `expr op 0` as part of the domain, when it depends on a symbol."""
        if expr.free_symbols and (op, expr) not in self.constraints:
            self.constraints.append((op, expr))

    def get(self, name: str) -> sympy.Symbol:
        if name not in self._symbols:
            if self.complex_domain:
                self._symbols[name] = sympy.Symbol(name)
            else:
                self._symbols[name] = sympy.Symbol(name, real=True)
        return self._symbols[name]

    def names(self) -> list[str]:
        return sorted(self._symbols)


def _function_hint() -> str:
    return "the functions are " + ", ".join(sorted(FUNCTIONS))


def _arity(name: str, args: tuple[Any, ...], low: int, high: int | None) -> None:
    if len(args) < low or (high is not None and len(args) > high):
        if high is None:
            want = f"at least {low}"
        elif low == high:
            want = str(low)
        else:
            want = f"{low} or {high}"
        raise InvalidInput(
            f"`{name}` takes {want} argument(s), got {len(args)}",
            hint=f"write `{name}(...)` with {want} argument(s)",
        )


class Undefined(MathError):
    """A part of the expression as written has no real value at the given values."""


def _negative(value: Any) -> bool:
    """A real number below zero, decided exactly when SymPy can and else at 60 digits."""
    negative = value.is_negative
    if negative is not None:
        return bool(negative)
    approx = sympy.N(value, 60)
    return bool(approx.is_real and approx < 0)


def _zero(value: Any) -> bool:
    zero = value.is_zero
    if zero is not None:
        return bool(zero)
    return bool(abs(sympy.N(value, 60)) < sympy.Float("1e-50"))


def complex_text(value: Any) -> str | None:
    """A non-real number as `a + b*i` with 15-digit decimals, or None when it has no value."""
    try:
        approx = sympy.N(value, 15)
        re, im = (sympy.Float(part, 15) for part in approx.as_real_imag())
    except (TypeError, ValueError, ArithmeticError):
        return None
    if not (re.is_finite and im.is_finite):
        return None

    def digits(x: Any) -> str:
        text = format(float(x), ".15g")
        return "0" if text in ("0", "-0") else text

    if digits(re) == "0":
        return f"{digits(im)}*i"
    sign = "-" if im < 0 else "+"
    return f"{digits(re)} {sign} {digits(abs(im))}*i"


def _not_real(node: Node, detail: str, value: Any = None) -> Undefined:
    hint = f"`{written(node)}` {detail}"
    shown = complex_text(value) if value is not None else None
    if shown is not None:
        hint += f"; its value is about {shown}, with i the imaginary unit"
    return Undefined("the result is not a real number", hint=hint)


def _check_power(base: Any, exponent: Any, node: Node) -> None:
    """`base^exponent` at numbers, as written: 0 to a negative power, or a negative base with
    an even or irrational root, has no real value (odd roots are read as real)."""
    if base.free_symbols or exponent.free_symbols or not exponent.is_real:
        return
    if _zero(base) and _negative(exponent):
        raise Undefined("division by zero", hint=f"`{written(node)}` is 0 to a negative power")
    if not _negative(base) or exponent.is_Integer:
        return
    if exponent.is_Rational and exponent.q % 2 == 1:
        return
    raise _not_real(
        node, f"is a root of the negative number {_shown(base)}", sympy.Pow(base, exponent)
    )


def _shown(value: Any) -> str:
    from behemath.kernel.symbolic.printer import text

    return text(value)


def _power(
    base: Any,
    exponent: Any,
    limits: Limits,
    symbols: Symbols | None = None,
    node: Node | None = None,
) -> Any:
    if symbols is not None:
        _power_domain(base, exponent, symbols)
        if symbols.values is not None and node is not None:
            _check_power(base, exponent, node)
    if exponent.is_Rational:
        magnitude = abs(exponent)
        if magnitude > limits.max_exponent:
            raise LimitExceeded("exponent is too large", hint=f"the limit is {limits.max_exponent}")
        if base.is_Rational and base not in (0, 1, -1):
            steps = -(-int(magnitude.p) // int(magnitude.q))  # the magnitude rounded up
            bits = max(int(base.p).bit_length(), int(base.q).bit_length())
            if bits * steps * 100 > limits.max_digits * _BIT_RATIO:
                raise LimitExceeded(
                    "the result has too many digits",
                    hint=f"the limit is {limits.max_digits} digits",
                )
    if (
        symbols is not None
        and not symbols.complex_domain
        and base.is_number
        and base.is_negative
        and exponent.is_Rational
        and not exponent.is_Integer
        and exponent.q % 2 == 1
    ):
        symbols.odd_roots_read = True  # (-8)^(1/3) is -2, as `solve` reads it
        return sympy.Integer(-1) ** exponent.p * sympy.Pow(-base, exponent)
    return sympy.Pow(base, exponent)


def _power_domain(base: Any, exponent: Any, symbols: Symbols) -> None:
    """Where `base^exponent` is real and defined."""
    if not base.free_symbols:
        if exponent.free_symbols and base.is_number:
            if base.is_zero:
                symbols.zero_power_exponents.append(exponent)
                symbols.require(">=", exponent)  # 0^e: 0 for e > 0, 1 at e = 0
            elif base.is_negative:
                symbols.negative_base_power = True
        return
    if exponent.free_symbols:
        symbols.require(">", base)
        if base not in symbols.positive_bases:
            symbols.positive_bases.append(base)
    elif exponent.is_Rational and not exponent.is_Integer and exponent.q % 2 == 0:
        symbols.require(">" if exponent.is_negative else ">=", base)
    elif exponent.is_Rational:
        if exponent.is_negative:
            symbols.require("!=", base)
    elif exponent.is_number:  # an irrational power such as x^pi
        symbols.require(">" if exponent.is_negative else ">=", base)


def _call_domain(name: str, args: tuple[Any, ...], symbols: Symbols) -> None:
    if name == "sqrt":
        symbols.require(">=", args[0])
    elif name in ("ln", "log10"):
        symbols.require(">", args[0])
    elif name == "log":
        symbols.require(">", args[0])
        if len(args) == 2:
            symbols.require(">", args[1])
            symbols.require("!=", args[1] - 1)
    elif name == "tan":
        symbols.require("!=", sympy.cos(args[0]))
    elif name in ("asin", "acos"):
        symbols.require(">=", 1 - args[0])
        symbols.require(">=", args[0] + 1)


def _check_call(name: str, args: tuple[Any, ...], node: Node) -> None:
    """A function of numbers, as written: sqrt and ln of negative numbers, ln(0), tan at a
    pole, asin/acos outside [-1, 1] have no real value."""
    if not args or any(a.free_symbols for a in args) or not all(a.is_real for a in args):
        return
    value = args[0]
    if name == "sqrt" and _negative(value):
        raise _not_real(
            node, f"is the square root of the negative number {_shown(value)}", sympy.sqrt(value)
        )
    if name in ("ln", "log10", "log"):
        for argument in args:
            if _zero(argument):
                raise Undefined(
                    "the expression is undefined", hint=f"`{written(node)}` is a logarithm of 0"
                )
            if _negative(argument):
                raise _not_real(
                    node,
                    f"is a logarithm of the negative number {_shown(argument)}",
                    sympy.log(argument),
                )
        if len(args) == 2 and _zero(args[1] - 1):
            raise Undefined("the expression is undefined", hint=f"`{written(node)}` has the base 1")
    if name == "tan" and _zero(sympy.cos(value)):
        raise Undefined(
            "the expression is undefined", hint=f"`{written(node)}` is at a pole of tan"
        )
    if name in ("asin", "acos") and (_negative(1 - value) or _negative(value + 1)):
        function = sympy.asin if name == "asin" else sympy.acos
        raise _not_real(node, "has an argument outside [-1, 1]", function(value))


def _call(node: Call, symbols: Symbols, limits: Limits) -> Any:
    name = node.name
    if name == "round":
        raise InvalidInput(
            "round is not available in symbolic expressions",
            hint="round the numeric result with the `round` verb",
        )
    if name not in FUNCTIONS:
        raise InvalidInput(f"unknown function `{name}`", hint=_function_hint())
    args = tuple(_translate(arg, symbols, limits) for arg in node.args)
    _call_domain(name, args, symbols)
    if symbols.values is not None:
        _check_call(name, args, node)
    if name in ("min", "max"):
        _arity(name, args, 1, None)
        return (sympy.Min if name == "min" else sympy.Max)(*args)
    if name == "log":
        _arity(name, args, 1, 2)
        return sympy.log(*args)
    if name == "log10":
        _arity(name, args, 1, 1)
        return sympy.log(args[0], 10)
    _arity(name, args, 1, 1)
    return _ONE_ARGUMENT[name](args[0])


def _name(node: Name, symbols: Symbols) -> Any:
    name = node.name
    if name == "pi":
        return sympy.pi
    if name == "e":
        return sympy.E
    if name == "inf":
        return sympy.oo
    if name == "i" and symbols.complex_domain:
        return sympy.I
    if symbols.values is not None and name in symbols.values:
        return symbols.values[name]
    if name in RESERVED:
        raise InvalidInput(
            f"`{name}` is a reserved name",
            hint="pick another name for a variable, such as `x` or `t_1`; infinity is `inf`",
        )
    if name in FUNCTIONS or name == "round":
        raise InvalidInput(
            f"`{name}` is a function and needs an argument",
            hint=f"write `{name}(...)`, or pick another name for a variable",
        )
    return symbols.get(name)


def _translate(node: Node, symbols: Symbols, limits: Limits) -> Any:
    if isinstance(node, Number):
        return sympy.Rational(node.value.numerator, node.value.denominator)
    if isinstance(node, Name):
        return _name(node, symbols)
    if isinstance(node, Unary):
        operand = _translate(node.operand, symbols, limits)
        return -operand if node.op == "-" else operand
    if isinstance(node, Binary):
        left = _translate(node.left, symbols, limits)
        right = _translate(node.right, symbols, limits)
        if node.op == "+":
            return left + right
        if node.op == "-":
            return left - right
        if node.op == "*":
            return left * right
        if node.op == "/":
            symbols.require("!=", right)
            if symbols.values is not None and not right.free_symbols and _zero(right):
                raise Undefined("division by zero", hint=f"`{written(node.right)}` is 0")
            return left * _power(right, sympy.Integer(-1), limits)
        if node.op == "^":
            return _power(left, right, limits, symbols, node)
        raise InvalidInput(f"unknown operator `{node.op}`")
    return _call(node, symbols, limits)


def written(node: Node) -> str:
    """A sub-expression as the input grammar writes it (for messages): translated on its own,
    with SymPy's evaluation of numbers kept off."""
    with sympy.evaluate(False):
        try:
            expr = _translate(node, Symbols(), Limits())
        except Exception:  # only a message is being built
            return "this part"
    return _shown(expr)


def evaluate(node: Node, symbols: Symbols, limits: Limits, values: dict[str, Any]) -> Any:
    """The expression as written at `values` (name -> SymPy value): every part that turns into
    a number is checked on the way (raises `Undefined` naming the part)."""
    symbols.values = values
    try:
        return to_sympy(node, symbols, limits)
    finally:
        symbols.values = None


def to_sympy(node: Node, symbols: Symbols, limits: Limits) -> Any:
    """Translate a parse tree; raise for unknown functions, huge powers and undefined values."""
    try:
        result = _translate(node, symbols, limits)
    except RecursionError:
        raise LimitExceeded(
            "expression is nested too deeply", hint="simplify the nesting"
        ) from None
    if result.has(sympy.zoo, sympy.nan):
        raise MathError("division by zero", hint="the expression is undefined")
    return result


def expression(text: str, locale: Locale, symbols: Symbols, limits: Limits) -> Any:
    node = parse_expression(text, locale, limits, symbolic=True)
    return to_sympy(node, symbols, limits)


def equation(text: str, locale: Locale, symbols: Symbols, limits: Limits) -> Any:
    """`left - right` of an equation."""
    parsed = parse_equation(text, locale, limits)
    left = to_sympy(parsed.left, symbols, limits)
    right = to_sympy(parsed.right, symbols, limits)
    return left - right
