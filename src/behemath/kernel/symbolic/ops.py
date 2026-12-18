"""The seven symbolic operations (spec 6 D1, 7): parse, translate, run SymPy, print.

Every value returned here is JSON-safe; no SymPy object leaves this module. Time limits are the
worker's job, not this module's.

`solve` never trusts SymPy's answer as it comes. Completeness needs proof:

1. the domain of the equation as written (denominators, even-root radicands, ln arguments, tan
   poles) is captured while translating, before SymPy's automatic simplification erases it;
2. candidates come from methods whose completeness is known (polynomial roots, case splits of
   odd roots and factors, SymPy's `solve`/`solveset`);
3. every candidate passes one gate: domain membership, a zero residual (exact, or below 1e-40 at
   60 digits), and for parametric rows a residual of zero at sampled parameter values;
4. `none`, `all` and a list without `complete: false` are returned only when the method proves
   them; otherwise the result says less (conditions, `complete: false`) or the call is refused.
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, NamedTuple

import mpmath  # type: ignore[import-untyped]
import sympy

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import NOTE_ODD_ROOTS
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.expr.tree import Name
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale
from behemath.kernel.symbolic import printer, translate
from behemath.kernel.symbolic.translate import Symbols

OPS: frozenset[str] = frozenset(
    {"solve", "simplify", "expand", "factor", "differentiate", "integrate", "substitute"}
)

_PRECISION = 50  # digits returned
_WORK = 60  # digits computed
_TINY = sympy.Float("1e-40", _WORK)
_NAME_HINT = "a name is letters, digits and `_`, starting with a letter, such as `x` or `t_1`"
_PARAMETER_NAMES = ("n", "k", "m", "j")
_FACTOR_DIGITS = 40
_MAX_TUPLES = 4096
_MAX_CASES = 64  # factor and odd-root case splits
_MAX_SAMPLED_ROWS = 16  # parametric rows checked at sample points; more are not returned
_SAMPLES = 24  # most parameter points a parametric row is checked at (at least _MIN_SAMPLES)
_MIN_SAMPLES = 8
_SAMPLE_TRIES = 400
_SEED = 20261214  # sampling is deterministic: the same input gives the same output

_NOTE_CONSTANT = "the constant of integration is omitted"
_NOTE_LN = "valid where the arguments of ln are positive; elsewhere replace ln(u) by ln(abs(u))"
_NOTE_I = "the result is not real; `i` is the imaginary unit"
_NOTE_GENERIC = "generic solution; parameter values that break the conditions are not analysed"
_NOTE_GENERIC_NONE = (
    "no solution for generic parameter values; "
    "parameter values that break the conditions are not analysed"
)
_NOTE_ODD_ROOTS = NOTE_ODD_ROOTS
_NOTE_UNVERIFIED = "a conditional solution could not be verified and was omitted"
_NOTE_INCOMPLETE = "other solutions may exist"
_NOTE_COMPONENTS = "other solution components may exist"
_NOTE_NUMERIC = "found numerically on [-1000, 1000]; other solutions may exist"
_NOTE_POLES = "roots close to poles may be missed"
_MAX_NUMERIC_ROOTS = 40
_NOTE_NUMERIC_NEAREST = (
    f"found numerically on [-1000, 1000]; showing the {_MAX_NUMERIC_ROOTS} solutions nearest "
    "to 0; other solutions exist"
)
_INEQUALITY = frozenset("<>≤≥≠")


class _Choices:
    """A fixed pseudo-random sequence (a linear congruential generator): sampling is
    reproducible, and the kernel imports no `random`."""

    def __init__(self, seed: int) -> None:
        self.state = seed

    def choice(self, items: Sequence[Any]) -> Any:
        self.state = (6364136223846793005 * self.state + 1442695040888963407) % 2**64
        return items[(self.state >> 33) % len(items)]


class _NoClosedForm(MathError):
    """The exact route failed; one real equation may still be searched numerically."""

    def __init__(self) -> None:
        super().__init__(
            "no closed-form solution found",
            hint="behemath solves symbolically; try a simpler equation or isolate a term",
        )


def _no_simple_description() -> MathError:
    return MathError(
        "the solution set has no simple description",
        hint="give the parameters values, or solve a simpler equation",
    )


def _general_parameters() -> MathError:
    return MathError(
        "cannot solve this equation for general parameter values",
        hint="give the parameters values, or solve for a parameter instead",
    )


class _Trace:
    """The step list; empty and never built when steps were not asked for."""

    def __init__(self, on: bool) -> None:
        self.on = on
        self.steps: list[dict[str, Any]] = []

    def add(self, op: str, inputs: list[str], result: str, note: str | None = None) -> None:
        step: dict[str, Any] = {"op": op, "inputs": inputs, "result": result}
        if note is not None:
            step["note"] = note
        self.steps.append(step)


class _Context:
    def __init__(
        self,
        locale: Locale,
        limits: Limits,
        trace: _Trace,
        complex_domain: bool = False,
        declared: Collection[str] = (),
    ) -> None:
        self.locale = locale
        self.limits = limits
        self.trace = trace
        self.symbols = Symbols(complex_domain)
        # the names the call declares in `for`, `by` and `values`: they win over e-notation
        self.declared = frozenset(declared)

    def expression(self, text: str, record: bool = True) -> Any:
        """Parse and translate; the operation's own input is recorded as the `parse` step."""
        expr = translate.expression(text, self.locale, self.symbols, self.limits, self.declared)
        if record and self.trace.on:
            self.trace.add("parse", [text], printer.text(expr))
        return expr

    def name(self, text: str, field: str) -> Any:
        """A single variable name, as its SymPy symbol."""
        refused = InvalidInput(f"`{text}` in `{field}` is not a variable name", hint=_NAME_HINT)
        try:
            node = parse_expression(
                text, self.locale, self.limits, declared=self.declared, symbolic=True
            )
        except InvalidInput:
            raise refused from None
        if not isinstance(node, Name) or node.name in translate.CONSTANTS:
            raise refused
        symbol = translate.to_sympy(node, self.symbols, self.limits)
        if not isinstance(symbol, sympy.Symbol):
            raise refused
        return symbol


# --- numbers -------------------------------------------------------------------------------


def _clean(carrier: dict[str, str]) -> dict[str, str]:
    """No carrier reads `-0`."""
    approx = carrier.get("approx")
    if approx is not None and approx.startswith("-") and not approx.strip("-0."):
        return {"approx": "0"}
    return carrier


def _is_real_number(value: Any) -> bool | None:
    """Whether a numeric SymPy value is real; decided at 60 digits when SymPy cannot tell."""
    real = value.is_real
    if real is not None:
        return bool(real)
    approx = sympy.N(value, _WORK)
    if not approx.is_number or approx.has(sympy.nan):
        return None
    re, im = approx.as_real_imag()
    return bool(abs(im) <= _TINY * (1 + abs(re)))


# --- domains -------------------------------------------------------------------------------
#
# A constraint is `(op, expr)`: `expr op 0`, op one of "!=", ">=", ">".


def _odd_root(node: Any, wanted: set[Any] | None = None) -> bool:
    """`b^(p/q)` with q odd and b not a number (or containing one of `wanted`)."""
    return bool(
        node.is_Pow
        and node.exp.is_Rational
        and not node.exp.is_Integer
        and node.exp.q % 2 == 1
        and node.base.free_symbols
        and (wanted is None or node.base.free_symbols & wanted)
    )


def _real_root(node: Any) -> Any:
    return sympy.sign(node.base) ** node.exp.p * sympy.Abs(node.base) ** node.exp


def _real_reading(expr: Any, unknowns: Sequence[Any] | None = None) -> Any:
    """`b^(p/q)` with q odd as the real root: sign(b)^p * abs(b)^(p/q)."""
    wanted = None if unknowns is None else set(unknowns)
    return expr.replace(lambda n: _odd_root(n, wanted), _real_root)


def _adapt(constraints: Iterable[tuple[str, Any]], complex_domain: bool) -> list[tuple[str, Any]]:
    """Constraints as written, for the domain: the complex domain keeps only `!= 0`."""
    out: list[tuple[str, Any]] = []
    for op, expr in constraints:
        if complex_domain:
            if op == ">=":
                continue
            op = "!="
        if (op, expr) not in out:
            out.append((op, expr))
    return out


def _expr_constraints(expr: Any) -> list[tuple[str, Any]]:
    """The same constraints read off a SymPy expression (after any simplification)."""
    found: list[tuple[str, Any]] = []
    for node in sympy.preorder_traversal(expr):
        if node.is_Pow and node.base.free_symbols:
            exponent = node.exp
            if exponent.free_symbols:
                found.append((">", node.base))
            elif exponent.is_Rational and not exponent.is_Integer and exponent.q % 2 == 0:
                found.append((">" if exponent.is_negative else ">=", node.base))
            elif exponent.is_negative:
                found.append(("!=", node.base))
        elif isinstance(node, sympy.log) and node.args[0].free_symbols:
            found.append((">", node.args[0]))
        elif isinstance(node, sympy.tan) and node.args[0].free_symbols:
            found.append(("!=", sympy.cos(node.args[0])))
    return found


def _numeric_ok(op: str, value: Any, complex_domain: bool = False) -> bool:
    """`value op 0` for a number, decided exactly when SymPy can and else at 60 digits."""
    if value.has(sympy.zoo, sympy.nan, sympy.oo, -sympy.oo):
        return False
    if op == "!=":
        zero = value.is_zero
        if zero is not None:
            return not zero
    elif op == ">=":
        if value.is_nonnegative is not None:
            return bool(value.is_nonnegative)
    elif value.is_positive is not None:
        return bool(value.is_positive)
    approx = sympy.N(value, _WORK)
    if not approx.is_number or approx.has(sympy.nan):
        return False
    re, im = approx.as_real_imag()
    if op == "!=":
        return bool(abs(approx) > _TINY)
    if abs(im) > _TINY * (1 + abs(re)):
        return False
    return bool(re >= -_TINY) if op == ">=" else bool(re > _TINY)


# --- relations (conditions on parameters) --------------------------------------------------

_RELATION_TEXT = {"==": "=", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}


def _position(relation: Any) -> Any:
    """Where a one-symbol relation starts on the real line (Or parts read left to right)."""
    symbols = relation.free_symbols
    if len(symbols) == 1:
        try:
            found = relation.as_set()
            start = found.inf
            if start.is_number:
                return (0, float(start) if start.is_finite else -math.inf, "")
        except (NotImplementedError, ValueError, TypeError, AttributeError):
            pass
    return (1, 0.0, str(relation))


def _relation_text(rel: Any) -> str:
    if isinstance(rel, sympy.Or):
        parts = []
        for arg in sorted(rel.args, key=_position):
            text = _relation_text(arg)
            parts.append(f"({text})" if isinstance(arg, sympy.And) else text)
        return " or ".join(parts)
    if isinstance(rel, sympy.And):
        return " and ".join(_relation_text(arg) for arg in rel.args)
    if not isinstance(rel, sympy.core.relational.Relational):
        raise _no_simple_description()
    op = _RELATION_TEXT[rel.rel_op]
    return f"{printer.text(rel.lhs)} {op} {printer.text(rel.rhs)}"


def _split(condition: Any) -> list[Any]:
    """A SymPy condition as a list of relations that must all hold."""
    if condition is sympy.true:
        return []
    parts = list(condition.args) if isinstance(condition, sympy.And) else [condition]
    for part in parts:
        _relation_text(part)  # refuses what has no plain description
    return parts


# A strict relation implies these weaker ones on the same expression.
_IMPLIED = {">": (">=", "!="), "<": ("<=", "!=")}


def _reduced(relations: Sequence[Any]) -> list[Any]:
    """Exact duplicates removed, and any relation implied by a stricter one on the same sides."""
    unique: list[Any] = []
    texts: list[str] = []
    for relation in relations:
        text = _relation_text(relation)
        if text not in texts:
            texts.append(text)
            unique.append(relation)

    def sides(relation: Any) -> tuple[Any, Any] | None:
        if not isinstance(relation, sympy.core.relational.Relational):
            return None
        return relation.lhs, relation.rhs

    def implied(relation: Any) -> bool:
        here = sides(relation)
        if here is None:
            return False
        return any(
            other is not relation
            and sides(other) == here
            and relation.rel_op in _IMPLIED.get(other.rel_op, ())
            for other in unique
        )

    return [r for r in unique if not implied(r)]


def _relation(op: str, expr: Any) -> Any | None:
    """`expr op 0` simplified; None when it always holds, `false` when it never does."""
    if expr.has(sympy.zoo, sympy.nan):
        return sympy.false
    if (
        op in (">=", ">")
        and expr.is_Pow
        and expr.exp.is_Rational
        and not expr.exp.is_Integer
        and expr.exp.is_positive
    ):
        expr = expr.base  # a principal root is real and >= 0 exactly where its base is >= 0
    expr = sympy.together(expr)
    if op == "!=":
        expr = sympy.fraction(expr)[0]
        zero = expr.is_zero
        if zero is not None:
            return sympy.false if zero else None
        return sympy.Ne(expr, 0)
    if op == ">=":
        if expr.is_nonnegative:
            return None
        # `e >= 0` with e <= 0 everywhere holds only where e = 0: special values only.
        return sympy.false if expr.is_negative or expr.is_nonpositive else sympy.Ge(expr, 0)
    if expr.is_positive:
        return None
    return sympy.false if expr.is_nonpositive else sympy.Gt(expr, 0)


def _condition(op: str, expr: Any) -> list[Any]:
    """`_relation` as a list: empty when it always holds."""
    relation = _relation(op, expr)
    return [] if relation is None else [relation]


def _interval_relations(p: Any, piece: Any) -> list[Any]:
    out = []
    low, high, left_open, right_open = piece.args
    if low.is_finite and high.is_finite:
        out.append((sympy.Lt if left_open else sympy.Le)(low, p, evaluate=False))
        out.append((sympy.Lt if right_open else sympy.Le)(p, high, evaluate=False))
    elif low.is_finite:
        out.append((sympy.Gt if left_open else sympy.Ge)(p, low, evaluate=False))
    elif high.is_finite:
        out.append((sympy.Lt if right_open else sympy.Le)(p, high, evaluate=False))
    return out


def _set_relations(p: Any, found: Any) -> list[Any] | None:
    """A set of real values of one symbol as relations; None when it has no plain form.

    `[sympy.false]` for the empty set or a set of isolated points (special values only).
    """
    if found == sympy.S.Reals:
        return []
    if found == sympy.S.EmptySet or isinstance(found, sympy.FiniteSet):
        return [sympy.false]
    if isinstance(found, sympy.Complement) and isinstance(found.args[1], sympy.FiniteSet):
        head = _set_relations(p, found.args[0])
        if head is None:
            return None
        return head + [sympy.Ne(p, v) for v in found.args[1]]
    pieces = list(found.args) if isinstance(found, sympy.Union) else [found]
    if not all(isinstance(piece, sympy.Interval) for piece in pieces):
        return None
    pieces.sort(key=lambda piece: sympy.N(piece.start) if piece.start.is_finite else -math.inf)
    # Runs of intervals that only miss single points between them.
    runs: list[list[Any]] = [[pieces[0]]]
    for piece in pieces[1:]:
        last = runs[-1][-1]
        if last.end == piece.start and last.right_open and piece.left_open:
            runs[-1].append(piece)
        else:
            runs.append([piece])
    blocks = []
    for run in runs:
        span = sympy.Interval(run[0].start, run[-1].end, run[0].left_open, run[-1].right_open)
        block = _interval_relations(p, span) + [sympy.Ne(p, piece.end) for piece in run[:-1]]
        blocks.append(block)
    if len(blocks) == 1:
        return blocks[0]
    return [sympy.Or(*(sympy.And(*block) if len(block) > 1 else block[0] for block in blocks))]


_MAX_SET_OPS = 40  # larger relations are not given to SymPy's (slow) inequality solver


def _univariate_set(relation: Any, p: Any) -> Any | None:
    if _has_periodic(relation) or relation.count_ops() > _MAX_SET_OPS:
        return None
    if isinstance(relation, (sympy.And, sympy.Or)):
        parts = [_univariate_set(arg, p) for arg in relation.args]
        if any(part is None for part in parts):
            return None
        if isinstance(relation, sympy.And):
            return sympy.Intersection(*parts)
        return sympy.Union(*parts)
    if any(
        n.is_Pow and n.exp.is_Rational and not n.exp.is_Integer and n.exp.q != 2
        for n in sympy.preorder_traversal(relation)
    ):
        return None  # cube roots and beyond: SymPy's inequality solver takes seconds
    try:
        found = sympy.solveset(relation, p, sympy.S.Reals)
    except (NotImplementedError, ValueError, TypeError):
        return None
    if isinstance(found, (sympy.ConditionSet, sympy.ImageSet)) or found.has(sympy.ImageSet):
        return None
    return found


def _has_periodic(expr: Any) -> bool:
    return bool(expr.atoms(sympy.functions.elementary.trigonometric.TrigonometricFunction))


def _normalized(relations: Sequence[Any]) -> list[Any]:
    """Conditions in plain form: one symbol's relations become bounds and excluded points
    (`-a >= 0` → `a <= 0`, `1/a >= 0, a != 0` → `a > 0`); relations that always hold go.

    Holds `sympy.false` when the relations cannot all hold. SymPy's set solver is not trusted:
    every row is checked at sample points afterwards.
    """
    sets: dict[Any, Any] = {}
    kept: dict[Any, list[Any]] = {}
    others: list[Any] = []
    for relation in relations:
        if relation is sympy.true or relation is None:
            continue
        if relation is sympy.false:
            return [sympy.false]
        symbols = relation.free_symbols
        if len(symbols) == 1:
            (p,) = symbols
            found = _univariate_set(relation, p)
            if found is not None:
                sets[p] = sets.get(p, sympy.S.Reals).intersect(found)
                kept.setdefault(p, []).append(relation)
                continue
        others.append(relation)
    out: list[Any] = []
    for p in sorted(sets, key=str):
        relations_p = _set_relations(p, sets[p])
        if relations_p is None:
            out.extend(kept[p])
        else:
            out.extend(relations_p)
    if any(r is sympy.false for r in out):
        return [sympy.false]
    for relation in others:
        if (
            isinstance(relation, sympy.core.relational.Relational)
            and relation.rhs == 0
            and relation.lhs.is_Mul
            and relation.lhs.args[0].is_negative
        ):
            relation = relation.reversed.func(-relation.lhs, 0)
        out.append(relation)
    return _reduced(out)


def _satisfied(relation: Any, assign: dict[Any, Any]) -> bool:
    try:
        value = relation.subs(assign)
    except TypeError:  # an undefined side (`zoo >= 0`) satisfies nothing
        return False
    if value is sympy.true or value is sympy.false:
        return value is sympy.true
    if isinstance(value, sympy.core.relational.Relational):
        difference = value.lhs - value.rhs
        if difference.free_symbols or difference.has(sympy.zoo, sympy.nan):
            return False
        op = {">=": ">=", ">": ">", "!=": "!="}.get(value.rel_op)
        if op is not None:
            return _numeric_ok(op, difference)
        flipped = {"<=": ">=", "<": ">"}.get(value.rel_op)
        if flipped is not None:
            return _numeric_ok(flipped, -difference)
    return False


# --- expression results --------------------------------------------------------------------


def _defined(expr: Any) -> Any:
    if expr.has(sympy.zoo, sympy.nan):
        raise MathError(
            "the result is undefined",
            hint="a value makes a denominator zero or leaves the domain of a function",
        )
    return expr


def _expression_result(
    expr: Any, ctx: _Context, notes: Sequence[str] = (), must_be_real: bool = False
) -> dict[str, Any]:
    text = printer.text(expr)
    if must_be_real and not expr.free_symbols and _is_real_number(expr) is False:
        raise MathError("the result is not a real number", hint=_complex_hint(expr))
    out: dict[str, Any] = {"expression": text, "latex": printer.latex(expr)}
    carrier = printer.number(expr)
    if carrier is not None:
        out["number"] = _clean(carrier)
    outside = printer.outside_grammar(expr)
    all_notes = list(notes)
    if expr.has(sympy.I):
        outside = sorted({*outside, "i"})
        all_notes.append(_NOTE_I)
    if outside:
        out["outside_grammar"] = outside
    if all_notes:
        out["note"] = "; ".join(dict.fromkeys(all_notes))
    if carrier is not None and ctx.trace.on:
        ctx.trace.add("evaluate", [text], text)
    return out


def _complex_hint(expr: Any) -> str:
    """`a + b*i` exactly when that is short and plain, else with decimals; never `re(`."""
    exact = sympy.expand_complex(expr)
    text = printer.text(exact)
    plain = not exact.has(sympy.re, sympy.im, sympy.arg, sympy.exp_polar)
    if plain and len(text) <= 60:
        return f"the value is not a real number: it equals {text}, with i the imaginary unit"
    approx = translate.complex_text(expr)
    if approx is None:
        return "the value is not a real number"
    return f"the value is not a real number: it is about {approx}, with i the imaginary unit"


def _variable(expr: Any, args: Mapping[str, Any], ctx: _Context) -> Any:
    """`by`, or the expression's only free symbol."""
    by = args.get("by")
    if by is not None:
        return ctx.name(str(by), "by")
    free = sorted(expr.free_symbols, key=str)
    if len(free) != 1:
        found = ", ".join(str(s) for s in free) or "none"
        raise InvalidInput("name the variable in `by`", hint=f"the free symbols are: {found}")
    return free[0]


# --- rewrites ------------------------------------------------------------------------------


def _simplified(expr: Any) -> Any:
    """`simplify`, or `simplify` after cancelling common factors when that is shorter."""
    plain = sympy.simplify(expr)
    cancelled = sympy.simplify(sympy.cancel(expr))
    return cancelled if cancelled.count_ops() <= plain.count_ops() else plain


_REWRITES: dict[str, Callable[[Any], Any]] = {
    "simplify": _simplified,
    "expand": sympy.expand,
    "factor": sympy.factor,
}


def _factor_integer(value: Any, ctx: _Context) -> dict[str, Any]:
    """An integer's prime factorisation, e.g. `2^3*3^2*5`."""
    n = int(value)
    if len(str(abs(n))) > _FACTOR_DIGITS:
        raise LimitExceeded(
            "the integer is too large to factor",
            hint=f"behemath factors integers of up to {_FACTOR_DIGITS} digits",
        )
    primes = sorted(sympy.factorint(abs(n)).items())
    sign = "-" if n < 0 else ""
    text = sign + "*".join(f"{p}^{e}" if e > 1 else str(p) for p, e in primes)
    latex = sign + r" \cdot ".join(f"{p}^{{{e}}}" if e > 1 else str(p) for p, e in primes)
    if ctx.trace.on:
        ctx.trace.add("factor", [str(n)], text)
        ctx.trace.add("evaluate", [text], text)
    return {"expression": text, "latex": latex, "number": {"num": str(n), "den": "1"}}


_MAX_EXACT_TERMS = 20_000  # multinomial terms whose coefficient sizes are summed one by one


def _linear_terms(base: Any) -> bool:
    """A sum of distinct symbols times numbers and at most one number: its powers have one
    term per multinomial (no two products give the same monomial)."""
    seen: set[Any] = set()
    numbers = 0
    for term in base.args:
        if term.is_number:
            numbers += 1
            continue
        _, rest = term.as_coeff_Mul()
        if not rest.is_Symbol or rest in seen:
            return False
        seen.add(rest)
    return numbers <= 1


def _positive_terms(base: Any) -> bool:
    return all(term.as_coeff_Mul()[0] > 0 for term in base.args)


def _expansion_size(expr: Any) -> int:
    """A lower estimate of the characters `expand` prints (text and LaTeX), for a power of a
    sum and for a product of such powers; 0 when there is nothing to estimate.

    Only sums of distinct symbols (and one number) are estimated, and a product only when
    every term is positive, so no two terms can cancel (`(x+y)^n*(x-y)^n` is
    `(x^2-y^2)^n`)."""
    factors = expr.args if expr.is_Mul else (expr,)
    powers = [
        f
        for f in factors
        if f.is_Pow and f.base.is_Add and f.exp.is_Integer and f.exp > 1 and _linear_terms(f.base)
    ]
    if not powers:
        return 0
    largest = max(_power_size(f) for f in powers)
    return max(largest, _product_size(factors))


def _power_size(expr: Any) -> int:
    """`(x + y + z)^n`: one term per multinomial; with few terms each term's text and LaTeX
    are measured (coefficient digits from log-gamma, exponents, separators), else a rough
    lower bound."""
    n, k = int(expr.exp), len(expr.base.args)
    terms = math.comb(n + k - 1, k - 1)
    names = [len(printer.text(a)) for a in expr.base.args]
    if terms > _MAX_EXACT_TERMS:
        digits = 0.5 * n * math.log10(k)
        return int(terms * (digits + 4 * (k - 1) + 2) * 2)
    total = 0.0
    for parts in _compositions(n, k):
        coefficient = math.lgamma(n + 1) - sum(math.lgamma(p + 1) for p in parts)
        digits = math.floor(coefficient / math.log(10) + 1e-9) + 1
        text = latex = 3 + digits  # " + " and the coefficient
        for size, power in zip(names, parts, strict=True):
            if power:
                exponent = len(str(power)) if power > 1 else 0
                text += size + 1 + (1 + exponent if exponent else 0)
                latex += size + 1 + (3 + exponent if exponent else 0)
        total += text + latex
    return int(total)


def _compositions(n: int, k: int) -> Iterator[tuple[int, ...]]:
    if k == 1:
        yield (n,)
        return
    for first in range(n + 1):
        for rest in _compositions(n - first, k - 1):
            yield (first, *rest)


def _product_size(factors: Sequence[Any]) -> int:
    """A product of powers of sums of variables and numbers: its expansion has one term per
    monomial of degree up to the total degree (exactly that degree when no sum has a
    number), at least a few characters each."""
    variables: set[Any] = set()
    degree = 0
    constant = False
    for f in factors:
        base, exponent = (f.base, f.exp) if f.is_Pow else (f, sympy.Integer(1))
        if not base.is_Add or not exponent.is_Integer or exponent < 1:
            if f.free_symbols:
                return 0
            continue
        if not (_linear_terms(base) and _positive_terms(base)):
            return 0
        for term in base.args:
            if term.is_number:
                constant = True
            else:
                variables |= term.free_symbols
        degree += int(exponent)
    if not variables:
        return 0
    v = len(variables) + (1 if constant else 0)
    terms = math.comb(degree + v - 1, v - 1)
    return terms * (3 * len(variables) + 2) * 2


def _too_large(size: int, limits: Limits) -> LimitExceeded:
    return LimitExceeded(
        "the result is too large",
        hint=f"it has about {size} characters; the limit is {limits.max_output_chars}",
    )


def _lost_constraints(before: Sequence[tuple[str, Any]], after: Any) -> list[str]:
    """Where the input is undefined but the rewritten result is not: `x != 2`."""
    kept = _expr_constraints(after)
    lost: list[Any] = []
    for op, expr in before:
        if any(
            sympy.simplify(expr - other) == 0
            and (op == other_op or (other_op == ">" and op in (">=", "!=")))
            for other_op, other in kept
        ):
            continue
        relation = _relation(op, expr)
        if relation is not None:
            lost.append(relation)
    if not lost:
        return []
    return [_relation_text(r) for r in _normalized(lost) if r is not sympy.false]


def _agrees_under_real_reading(before: Any, after: Any) -> bool:
    """Both forms agree at sample points with odd roots of negatives read as real."""
    symbols = sorted(before.free_symbols | after.free_symbols, key=str)
    left, right = _real_reading(before), _real_reading(after)
    rng = _Choices(_SEED)
    pool = [sympy.Rational(v) for v in ("-7/3", "-2", "-1/2", "1/3", "3/2", "5")]
    for _ in range(6):
        point = {s: rng.choice(pool) for s in symbols}
        a, b = left.xreplace(point), right.xreplace(point)
        if a.has(sympy.zoo, sympy.nan) or b.has(sympy.zoo, sympy.nan):
            continue
        gap, size = sympy.N(a - b, _WORK), sympy.N(a, 20)
        if gap.has(sympy.nan) or size.has(sympy.nan):
            continue  # no value at this point, like the exact NaN above
        if abs(gap) > _TINY * (1 + abs(size)):
            return False
    return True


def _rewrite(op: str, args: Mapping[str, Any], ctx: _Context) -> dict[str, Any]:
    ctx.symbols.constraints.clear()
    expr = ctx.expression(str(args["expression"]))
    constraints = _adapt(ctx.symbols.constraints, False)
    if op == "factor" and expr.is_Integer and abs(int(expr)) > 1:
        return _factor_integer(expr, ctx)
    if op == "expand":
        size = _expansion_size(expr)
        if size > ctx.limits.max_output_chars:
            raise _too_large(size, ctx.limits)
    result = _defined(_REWRITES[op](expr))
    notes: list[str] = []
    odd = expr.has(sympy.Pow) and any(_odd_root(n) for n in sympy.preorder_traversal(expr))
    if odd:
        if not _agrees_under_real_reading(expr, result):
            result = expr  # SymPy's rewrite assumed principal roots
        notes.append(_NOTE_ODD_ROOTS)
    elif ctx.symbols.odd_roots_read:
        notes.append(_NOTE_ODD_ROOTS)
    lost = _lost_constraints(constraints, result)
    if lost:
        notes.insert(0, "valid where " + ", ".join(lost))
    if ctx.trace.on:
        ctx.trace.add(op, [printer.text(expr)], printer.text(result))
    return _expression_result(result, ctx, notes, must_be_real=True)


def _differentiate(args: Mapping[str, Any], ctx: _Context) -> dict[str, Any]:
    expr = ctx.expression(str(args["expression"]))
    x = _variable(expr, args, ctx)
    order = args.get("order", 1)
    if not isinstance(order, int) or isinstance(order, bool) or order < 1:
        raise InvalidInput("`order` must be a whole number of at least 1", hint="write 1, 2, ...")
    result = _defined(sympy.diff(expr, x, order))
    if ctx.trace.on:
        ctx.trace.add(
            "differentiate",
            [printer.text(expr)],
            printer.text(result),
            note=f"by {x}, order {order}",
        )
    return _expression_result(result, ctx)


def _diverges(value: Any) -> bool:
    if value in (sympy.oo, -sympy.oo, sympy.zoo, sympy.nan):
        return True
    if isinstance(value, sympy.AccumBounds) or value.has(sympy.AccumBounds):
        return True
    return not value.free_symbols and value.is_finite is False


def _has_variable_log(expr: Any) -> bool:
    return any(node.args[0].free_symbols for node in expr.atoms(sympy.log))


def _integrate(args: Mapping[str, Any], ctx: _Context) -> dict[str, Any]:
    ctx.symbols.constraints.clear()
    expr = ctx.expression(str(args["expression"]))
    constraints = _adapt(ctx.symbols.constraints, False)
    x = _variable(expr, args, ctx)
    low_text, high_text = args.get("from"), args.get("to")
    if (low_text is None) != (high_text is None):
        raise InvalidInput(
            "give both `from` and `to`, or neither",
            hint="omit both for an antiderivative",
        )
    notes: list[str] = []
    if low_text is None or high_text is None:
        result = sympy.integrate(expr, x)
        note = f"by {x}"
        bounds = None
    else:
        low = ctx.expression(str(low_text), record=False)
        high = ctx.expression(str(high_text), record=False)
        if x in low.free_symbols or x in high.free_symbols:
            raise InvalidInput(
                f"a bound contains the integration variable `{x}`",
                hint="bounds are numbers or expressions of other symbols",
            )
        if (expr.free_symbols | low.free_symbols | high.free_symbols) - {x}:
            return _parametric_integral(expr, x, low, high, constraints, ctx)
        if any(_odd_root(n, {x}) for n in sympy.preorder_traversal(expr)):
            result = _odd_root_integral(expr, x, low, high)
            notes.append(_NOTE_ODD_ROOTS)
        else:
            result = sympy.integrate(expr, (x, low, high))
        note = f"by {x} from {printer.text(low)} to {printer.text(high)}"
        bounds = (low, high)
    if result.has(sympy.Integral):
        raise MathError(
            "no closed-form integral found", hint="behemath integrates symbolically only"
        )
    if bounds is not None and _diverges(result):
        raise MathError(
            "the integral does not converge",
            hint="the integrand is unbounded or oscillates on the interval",
        )
    result = _defined(result)
    if ctx.trace.on:
        ctx.trace.add("integrate", [printer.text(expr)], printer.text(result), note=note)
    if bounds is None:
        notes.append(_NOTE_CONSTANT)
        if _has_variable_log(result):
            notes.append(_NOTE_LN)
    return _expression_result(result, ctx, notes)


# --- integrate: definite integrals with parameters, odd roots --------------------------------

_NOTE_NOT_GIVEN = "outside these conditions the integral is not given"
_INTEGRAL_POOL = tuple(
    sympy.Rational(v)
    for v in ("1/2", "2", "-1/2", "3", "-3/2", "1/3", "5/2", "-3", "3/4", "-2/3", "7/2", "-5")
)
_MAX_INTEGRAL_CHECKS = 5


def _cannot_condition() -> MathError:
    return MathError(
        "behemath cannot state where this integral is valid for general parameter values",
        hint="give the limits and the parameters numeric values",
    )


def _real_arguments(condition: Any) -> Any:
    """SymPy's convergence conditions for real symbols: `arg(g)` is 0 where g > 0 and pi where
    g < 0 (undefined at 0)."""
    for node in list(condition.atoms(sympy.arg)):
        g = node.args[0]
        condition = sympy.Or(
            sympy.And(condition.xreplace({node: sympy.Integer(0)}), sympy.Gt(g, 0)),
            sympy.And(condition.xreplace({node: sympy.pi}), sympy.Lt(g, 0)),
        )
    return condition


def _condition_relations(condition: Any) -> list[Any]:
    """A SymPy condition on the parameters as a list of plain relations (all must hold)."""
    condition = _real_arguments(condition)
    if condition is sympy.true:
        return []
    if condition is sympy.false:
        return [sympy.false]
    symbols = condition.free_symbols
    if len(symbols) == 1:
        (p,) = symbols
        try:
            found = condition.as_set().intersect(sympy.S.Reals)
        except (NotImplementedError, ValueError, TypeError):
            raise _cannot_condition() from None
        relations = _set_relations(p, found)
        if relations is None:
            raise _cannot_condition()
        return relations
    try:
        return _split(condition)
    except MathError:
        raise _cannot_condition() from None


def _point_condition(condition: Any) -> dict[Any, Any] | None:
    """A condition that holds at one value of one parameter only (`a = 0`), as that value."""
    symbols = condition.free_symbols
    if len(symbols) != 1:
        return None
    (p,) = symbols
    try:
        found = condition.as_set().intersect(sympy.S.Reals)
    except (NotImplementedError, ValueError, TypeError):
        return None
    if isinstance(found, sympy.FiniteSet) and len(found) == 1:
        return {p: next(iter(found))}
    return None


def _parameter_set_text(condition: Any) -> str:
    """A condition on one parameter as plain text (`a <= -1`), or "" when it has none."""
    symbols = condition.free_symbols
    if len(symbols) != 1:
        return ""
    (p,) = symbols
    try:
        found = condition.as_set().intersect(sympy.S.Reals)
        return str(_set_payload(found, str(p))["description"])
    except (NotImplementedError, ValueError, TypeError, MathError):
        return ""


def _branches(value: Any) -> list[tuple[Any, Any]]:
    """A (possibly piecewise) value as exclusive (value, condition) branches; `0^E` splits
    into 0 where E > 0, a divergence where E < 0 and 1 where E = 0."""
    out: list[tuple[Any, Any]] = []
    if isinstance(value, sympy.Piecewise):
        earlier: list[Any] = []
        for piece, condition in value.args:
            exclusive = sympy.And(condition, *(sympy.Not(c) for c in earlier))
            earlier.append(condition)
            out += [(v, sympy.And(exclusive, c)) for v, c in _branches(piece)]
        return out
    zero_powers = [n for n in value.atoms(sympy.Pow) if n.base == 0 and n.exp.free_symbols]
    if zero_powers:
        node = zero_powers[0]
        e = node.exp
        return [
            *_branches_of(value.xreplace({node: sympy.Integer(0)}), sympy.Gt(e, 0)),
            (sympy.oo, sympy.Lt(e, 0)),
            *_branches_of(value.xreplace({node: sympy.Integer(1)}), sympy.Eq(e, 0)),
        ]
    return [(value, sympy.true)]


def _branches_of(value: Any, condition: Any) -> list[tuple[Any, Any]]:
    return [(v, sympy.And(condition, c)) for v, c in _branches(value)]


def _outside(z: Any, low: Any, high: Any) -> Any:
    """`z` lies outside the closed interval between the limits."""
    if low.is_infinite and high.is_infinite:
        return sympy.false
    if high.is_infinite or low.is_infinite:
        finite, infinite = (low, high) if high.is_infinite else (high, low)
        return sympy.Lt(z, finite) if infinite == sympy.oo else sympy.Gt(z, finite)
    if not (low.free_symbols or high.free_symbols):
        small, large = sorted((low, high), key=lambda v: sympy.N(v))
        return sympy.Or(sympy.Lt(z, small), sympy.Gt(z, large))
    return sympy.Gt(sympy.expand((z - low) * (z - high)), 0)


def _inside_component(g_set: Any, low: Any, high: Any) -> Any:
    """Both limits in one closed component of a set of real x (the integrand's domain)."""
    pieces = _set_pieces(g_set)
    options = []
    for piece in pieces:
        parts = []
        for end in (low, high):
            if end.is_infinite:
                if (end == sympy.oo and piece.end != sympy.oo) or (
                    end == -sympy.oo and piece.start != -sympy.oo
                ):
                    parts.append(sympy.false)
                continue
            if piece.start.is_finite:
                parts.append(sympy.Ge(end, piece.start))
            if piece.end.is_finite:
                parts.append(sympy.Le(end, piece.end))
        options.append(sympy.And(*parts))
    return sympy.Or(*options)


def _integral_validity(
    expr: Any, x: Any, low: Any, high: Any, constraints: Sequence[tuple[str, Any]]
) -> list[Any]:
    """Conditions on the parameters under which the interval between the limits avoids every
    point where the integrand is undefined (poles, the edge of an ln or root domain)."""
    relations: list[Any] = []
    found = list(constraints) + _expr_constraints(expr)
    seen: list[tuple[str, Any]] = []
    for op, g in found:
        if x not in g.free_symbols or (op, g) in seen:
            continue
        seen.append((op, g))
        if _has_periodic(g):
            raise _cannot_condition()
        if op == "!=":
            numerator = sympy.fraction(sympy.together(g))[0]
            try:
                zeros = sympy.solve(numerator, x)
            except (NotImplementedError, sympy.PolynomialError, ValueError):
                raise _cannot_condition() from None
            for z in zeros:
                if z.has(sympy.I):
                    imaginary = sympy.simplify(sympy.im(z))
                    if imaginary.has(sympy.im, sympy.re):
                        raise _cannot_condition()
                    relations.append(sympy.Ne(imaginary, 0))
                elif not any(
                    not end.is_infinite and sympy.simplify(z - end) == 0 for end in (low, high)
                ):
                    # a pole on an end (1/sqrt(x) from 0) is left to SymPy's convergence
                    # result and the quadrature check
                    relations.append(_outside(z, low, high))
            continue
        poly = None
        if g.is_polynomial(x):
            poly = sympy.Poly(g, x)
        if poly is not None and poly.degree() == 1:
            slope = poly.coeff_monomial(x)
            for end in (low, high):
                if end.is_infinite:
                    relations.append(sympy.Gt(slope * sympy.sign(end), 0))
                else:
                    relations.append(sympy.Ge(g.subs(x, end), 0))
            continue
        if g.free_symbols != {x}:
            raise _cannot_condition()
        relation = sympy.Gt(g, 0) if op == ">" else sympy.Ge(g, 0)
        domain = _univariate_set(relation, x)
        if domain is None:
            raise _cannot_condition()
        closure = sympy.Union(*(sympy.Interval(p.start, p.end) for p in _set_pieces(domain)))
        relations.append(_inside_component(closure, low, high))
    return relations


def _integral_points(relations: Sequence[Any], params: Sequence[Any]) -> list[dict[Any, Any]]:
    """Moderate parameter values meeting the conditions (quadrature is checked there)."""
    pools = [list(_INTEGRAL_POOL) for _ in params]
    for relation in relations:
        for b in _exact_boundaries([relation], params):
            ((p, v),) = b.items()
            i = list(params).index(p)
            pools[i] = [v + sympy.Rational(1, 2), v - sympy.Rational(1, 2), v + 2, *pools[i]]
    rng = _Choices(_SEED)
    out: list[dict[Any, Any]] = []
    seen: set[str] = set()
    for attempt in range(200):
        if len(params) == 1:
            if attempt >= len(pools[0]):
                break
            point = {params[0]: pools[0][attempt]}
        else:
            point = {p: rng.choice(pool) for p, pool in zip(params, pools, strict=True)}
        key = str(point)
        if key in seen:
            continue
        seen.add(key)
        if all(_satisfied(r, point) for r in relations):
            out.append(point)
            if len(out) == _MAX_INTEGRAL_CHECKS:
                break
    return out


def _quadrature(expr: Any, x: Any, low: Any, high: Any, cuts: Sequence[Any] = ()) -> Any | None:
    """The integral of the real function (odd roots read as real) by mpmath, to about 30
    digits."""
    try:
        f = _compile(_real_reading(expr), x, exact=True)
    except _Unsupported:
        return None

    def bound(v: Any) -> Any:
        if v == sympy.oo:
            return mpmath.inf
        if v == -sympy.oo:
            return -mpmath.inf
        return mpmath.mpf(str(sympy.N(v, 40)))

    with mpmath.workdps(50):  # a strong end singularity (x^(-2/3) at 0) costs digits
        points = [bound(low), *(bound(c) for c in cuts), bound(high)]

        def g(t: Any) -> Any:
            value = _real_at(f, t)
            return mpmath.mpf(0) if value is None else value

        try:
            value = mpmath.quad(g, points)
        except (ValueError, ZeroDivisionError, OverflowError, mpmath.NoConvergence):
            return None
        if not mpmath.isfinite(value):
            return None
        return sympy.Float(mpmath.nstr(value, 30), 30)


def _agrees(value: Any, reference: Any, digits: int = 15) -> bool:
    approx = sympy.N(value, 30)
    if not approx.is_number or not _is_real_number(approx):
        return False
    tolerance = sympy.Float(10) ** -digits * (1 + abs(reference))
    return bool(abs(sympy.re(approx) - reference) <= tolerance)


def _abs_logs(value: Any) -> Any:
    return value.replace(
        lambda n: isinstance(n, sympy.log) and n.args[0].free_symbols,
        lambda n: sympy.log(sympy.Abs(n.args[0])),
    )


def _verified_value(
    value: Any, relations: Sequence[Any], expr: Any, x: Any, low: Any, high: Any, params: Any
) -> Any | None:
    """The value, or its `ln(abs(u))` form, or the antiderivative with `ln(abs(u))` taken
    between the limits, when it agrees with quadrature at sample points (and is real there
    under the real reading)."""
    points = _integral_points(relations, params)
    if not points:
        return None
    candidates = [value, _abs_logs(value)]
    if not (low.is_infinite or high.is_infinite):
        antiderivative = _abs_logs(sympy.integrate(expr, x))
        if not antiderivative.has(sympy.Integral):
            candidates.append(
                sympy.simplify(antiderivative.subs(x, high) - antiderivative.subs(x, low))
            )
    for candidate in candidates:
        checked = 0
        ok = True
        for point in points:
            if _leaves_the_reals(candidate, point):
                ok = False  # `ln(-a)` at a > 1: undefined under the real reading
                break
            reference = _quadrature(
                expr.xreplace(point), x, low.xreplace(point), high.xreplace(point)
            )
            if reference is None:
                continue
            checked += 1
            if not _agrees(candidate.xreplace(point), reference, 12):
                ok = False
                break
        if ok and checked >= min(2, len(points)):
            return candidate
    return None


def _symmetric_parameters(expr: Any, low: Any, high: Any, params: Sequence[Any]) -> list[Any]:
    """Parameters the integral depends on only through their square (`x^2 + a^2`)."""
    out = []
    for p in params:
        flipped = [e.xreplace({p: -p}) for e in (expr, low, high)]
        if all(
            f == e or (not e.is_infinite and sympy.expand(f - e) == 0)
            for f, e in zip(flipped, (expr, low, high), strict=True)
        ):
            out.append(p)
    return out


def _parametric_integral(
    expr: Any,
    x: Any,
    low: Any,
    high: Any,
    constraints: Sequence[tuple[str, Any]],
    ctx: _Context,
) -> dict[str, Any]:
    """A definite integral with parameters: rows with the conditions under which each is
    valid (the interval avoids the integrand's singular points; the integral converges), each
    checked against quadrature; divergent branches are stated in the note."""
    if any(_odd_root(n, {x}) for n in sympy.preorder_traversal(expr)):
        raise MathError(
            "behemath does not integrate odd roots over a range that depends on parameters",
            hint="give the limits and the parameters numeric values",
        )
    params = sorted((expr.free_symbols | low.free_symbols | high.free_symbols) - {x}, key=str)
    validity = _integral_validity(expr, x, low, high, constraints)
    symmetric = _symmetric_parameters(expr, low, high, params)
    positive = {p: sympy.Dummy(str(p), positive=True) for p in symmetric}
    raw = sympy.integrate(
        expr.xreplace(positive),
        (x, low.xreplace(positive), high.xreplace(positive)),
        conds="piecewise",
    )
    raw = raw.xreplace({d: sympy.Abs(p) for p, d in positive.items()})
    rows: list[tuple[Any, list[Any]]] = []
    divergent: list[Any] = []
    points: list[str] = []
    for value, condition in _branches(raw):
        condition = _real_arguments(condition)
        if value.has(sympy.oo, -sympy.oo, sympy.zoo, sympy.nan):
            divergent.append(condition)
            continue
        if value.has(sympy.Integral):
            continue
        at_points = _point_condition(condition)
        if at_points is not None:
            if all(_satisfied(r, at_points) for r in validity):
                shown = _when_text(at_points)
                points.append(f"at {shown} the value is {printer.text(value.xreplace(at_points))}")
            continue
        relations = _normalized([*_condition_relations(condition), *validity])
        if any(r is sympy.false for r in relations):
            continue
        verified = _verified_value(value, relations, expr, x, low, high, params)
        if verified is None:
            raise MathError(
                "the integral could not be checked for general parameter values",
                hint="give the limits and the parameters numeric values",
            )
        relations = _normalized([*relations, *_derived(verified, False)])
        if any(r is sympy.false for r in relations):
            continue
        rows.append((verified, relations))
    if not rows:
        if divergent:
            raise MathError(
                "the integral does not converge",
                hint="the integrand is unbounded or oscillates on the interval",
            )
        raise MathError("no closed-form integral found", hint="give the limits numeric values")
    notes = []
    if divergent:
        text = _parameter_set_text(sympy.Or(*divergent))
        notes.append(
            f"the integral diverges for {text}" if text else "the integral diverges elsewhere"
        )
    notes += points
    if any(relations for _, relations in rows) and not divergent and not points:
        notes.append(_NOTE_NOT_GIVEN)
    if ctx.trace.on:
        ctx.trace.add(
            "integrate",
            [printer.text(expr)],
            "; ".join(printer.text(v) for v, _ in rows),
            note=f"by {x} from {printer.text(low)} to {printer.text(high)}",
        )
    if len(rows) == 1:
        ((value, relations),) = rows
        out = _expression_result(value, ctx, notes)
        if relations:
            out["conditions"] = [_relation_text(r) for r in relations]
        return out
    cases = []
    for value, relations in rows:
        case: dict[str, Any] = {"expression": printer.text(value), "latex": printer.latex(value)}
        if relations:
            case["conditions"] = [_relation_text(r) for r in relations]
        cases.append(case)
    out = {"expression": None, "latex": None, "cases": cases}
    if notes:
        out["note"] = "; ".join(notes)
    return out


def _odd_root_integral(expr: Any, x: Any, low: Any, high: Any) -> Any:
    """A definite integral of odd roots read as real: split where each base changes sign,
    integrate each piece with the sign of the base fixed, add; checked by quadrature."""
    nodes = [n for n in sympy.preorder_traversal(expr) if _odd_root(n, {x})]
    bases = list(dict.fromkeys(n.base for n in nodes))
    cuts: list[Any] = []
    for base in bases:
        if not base.is_polynomial(x):
            raise MathError(
                "behemath integrates odd roots of polynomials only",
                hint="split the range where the root's argument changes sign",
            )
        for root in sympy.Poly(base, x).real_roots():
            inside = (low.is_infinite or root > low) and (high.is_infinite or root < high)
            if low.is_finite and high.is_finite and low > high:
                inside = high < root < low
            if inside and root not in cuts:
                cuts.append(root)
    ends = [
        low,
        *sorted(
            cuts,
            key=lambda r: (
                sympy.N(r) * (1 if high.is_infinite or low.is_infinite or low <= high else -1)
            ),
        ),
        high,
    ]
    total: Any = sympy.Integer(0)
    for a, b in itertools.pairwise(ends):
        if a.is_infinite and b.is_infinite:
            middle = sympy.Integer(0)
        elif a.is_infinite:
            middle = b - 1 if a == -sympy.oo else b + 1
        elif b.is_infinite:
            middle = a + 1 if b == sympy.oo else a - 1
        else:
            middle = (a + b) / 2
        signs = {base: sympy.sign(base.subs(x, middle)) for base in bases}

        def read(node: Any, signs: dict[Any, Any] = signs) -> Any:
            s = signs[node.base]
            return s**node.exp.p * sympy.Pow(s * node.base, node.exp)

        def chosen(n: Any, signs: dict[Any, Any] = signs) -> bool:
            return _odd_root(n, {x}) and n.base in signs

        piece = expr.replace(chosen, read)
        value = sympy.integrate(piece, (x, a, b))
        if value.has(sympy.Integral):
            raise MathError(
                "no closed-form integral found", hint="behemath integrates symbolically only"
            )
        total += value
    total = sympy.simplify(total)
    if _diverges(total):
        return total
    reference = _quadrature(
        expr,
        x,
        low,
        high,
        sorted(cuts, key=lambda r: sympy.N(r))
        if not (low.is_finite and high.is_finite and low > high)
        else sorted(cuts, key=lambda r: -sympy.N(r)),
    )
    if reference is None or not _agrees(total, reference, 20):
        raise MathError(
            "the integral of the real odd root could not be checked",
            hint="split the range where the root's argument changes sign",
        )
    return total


def _substitute(args: Mapping[str, Any], ctx: _Context) -> dict[str, Any]:
    """The expression as written, evaluated at the values: every part that turns into a number
    is checked (`x/x` at 0 is a division by zero, `sqrt(x)^2` at -4 is not real), exactly as
    `solve` reads the domain; odd roots of negative numbers are real."""
    text = str(args["expression"])
    ctx.symbols.defer_big = True  # this first read only names the symbols and the trace
    try:
        expr = ctx.expression(text)
    finally:
        ctx.symbols.defer_big = False
    values = args.get("values") or {}
    if not values:
        raise InvalidInput("`values` is empty", hint='give at least one value, e.g. {"x": "2"}')
    by_name: dict[str, Any] = {}
    shown: list[str] = []
    for key, value in values.items():
        symbol = ctx.name(str(key), "values")
        replacement = ctx.expression(str(value), record=False)
        by_name[str(symbol)] = replacement
        shown.append(f"{symbol} = {printer.text(replacement)}")
    node = parse_expression(text, ctx.locale, ctx.limits, declared=ctx.declared, symbolic=True)
    read_before = ctx.symbols.odd_roots_read
    ctx.symbols.odd_roots_read = False
    result = translate.evaluate(node, ctx.symbols, ctx.limits, by_name)
    odd = ctx.symbols.odd_roots_read or read_before
    if result.has(sympy.zoo, sympy.nan):
        raise MathError(
            "division by zero", hint="the substituted values make the expression undefined"
        )
    if ctx.trace.on:
        ctx.trace.add("substitute", [printer.text(expr), *shown], printer.text(result))
    notes = [_NOTE_ODD_ROOTS] if odd else []
    return _expression_result(result, ctx, notes, must_be_real=True)


# --- solve: data ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Value:
    """One component of a solution.

    `exact` is the closed form (None for a root known only numerically); `approx` is its value
    to 60 digits (None while it depends on symbols); `real` is decided for every numeric value.
    """

    exact: Any  # SymPy expression or None
    approx: Any = None
    real: bool | None = None
    defining: str | None = None  # the polynomial a numeric root solves


@dataclass(frozen=True)
class _Row:
    values: tuple[_Value, ...]
    conditions: tuple[str, ...] = ()
    relations: tuple[Any, ...] = field(default=(), compare=False)  # the conditions as SymPy


@dataclass
class _Outcome:
    kind: str
    rows: list[_Row] = field(default_factory=list)
    families: list[str] = field(default_factory=list)
    parameter: str | None = None
    set_value: Any = None  # kind "set": a SymPy set of real values of the one unknown
    conditions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    complete: bool | None = None
    relations: list[Any] = field(default_factory=list)  # `conditions` as SymPy relations
    family_exprs: list[Any] = field(default_factory=list)  # the families, in `family_symbol`
    family_symbol: Any = None
    # (when, outcome, problem): the answer at special parameter values (see _special_values)
    special_cases: list[tuple[str, _Outcome, _Problem]] = field(default_factory=list)

    def incomplete(self, note: str) -> _Outcome:
        self.complete = False
        if note not in self.notes:
            self.notes.append(note)
        return self


@dataclass
class _Problem:
    """The equations as `left - right`, the unknowns, the parameters and the domain.

    `checks` are the equations as candidates are verified against them: in the real domain an
    odd root of a negative number is read as the real root (`(-8)^(1/3) = -2`). `constraints`
    are the domain of the equations as written (see translate.Symbols).
    """

    exprs: tuple[Any, ...]
    unknowns: tuple[Any, ...]
    params: tuple[Any, ...]
    complex_domain: bool
    taken: frozenset[str]
    constraints: tuple[tuple[str, Any], ...] = ()
    checks: tuple[Any, ...] = ()
    notes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.constraints = tuple(_adapt(self.constraints, self.complex_domain))
        if self.complex_domain:
            self.checks = self.exprs
            return
        self.checks = tuple(_real_reading(e, self.unknowns) for e in self.exprs)
        if self.checks != self.exprs and _NOTE_ODD_ROOTS not in self.notes:
            self.notes.append(_NOTE_ODD_ROOTS)

    @property
    def domain(self) -> Any:
        return sympy.S.Complexes if self.complex_domain else sympy.S.Reals


# --- solve: values -------------------------------------------------------------------------


def _exact(expr: Any) -> _Value:
    if expr.free_symbols:
        return _Value(expr)
    real = _is_real_number(expr)
    approx = sympy.N(expr, _WORK)
    if real:
        approx = sympy.re(approx)
    return _Value(expr, approx, real)


def _numeric_roots(poly: Any) -> list[_Value]:
    """All roots of an irreducible polynomial to 60 digits; realness decided by Sturm count."""
    defining = printer.text(poly.as_expr())
    try:
        found = poly.nroots(n=_WORK, maxsteps=200)
    except mpmath.NoConvergence:
        found = None
    if found is None or sum(1 for r in found if r.is_real) != poly.count_roots():
        roots = poly.all_roots()  # slower, but exact isolation
        return [_Value(None, sympy.N(r, _WORK), bool(r.is_real), defining) for r in roots]
    out = []
    for root in found:
        if root.is_real:
            out.append(_Value(None, root, True, defining))
            continue
        re, im = root.as_real_imag()
        if abs(re) <= sympy.Float("1e-55") * abs(im):
            re = sympy.Integer(0)
        out.append(_Value(None, re + im * sympy.I, False, defining))
    return out


def _factor_roots(poly: Any) -> list[_Value]:
    """The roots of one irreducible factor: closed forms when short, else 60-digit values."""
    degree = poly.degree()
    if degree <= 4 or len(poly.terms()) == 2:
        found = sympy.roots(poly)
        listed = list(found)
        if sum(found.values()) == degree and (
            degree <= 2 or all(r.is_real is not None and len(printer.text(r)) <= 80 for r in listed)
        ):
            return [_exact(r) for r in listed]
    return _numeric_roots(poly)


def _polynomial_values(poly: Any, complex_domain: bool) -> list[_Value]:
    """Roots of a univariate polynomial with rational coefficients."""
    values: list[_Value] = []
    for factor, _ in poly.factor_list()[1]:
        if factor.degree() >= 1:
            values.extend(_factor_roots(factor))
    if not complex_domain:
        values = [v for v in values if v.real]
    return values


# --- solve: verification -------------------------------------------------------------------


def _leaves_the_reals(expr: Any, mapping: dict[Any, Any]) -> bool:
    """Whether some part of `expr` turns non-real at the candidate (`ln(-1)`, `sqrt(-4)`)."""
    wanted = set(mapping)
    for node in sympy.preorder_traversal(expr):
        if node.is_Symbol or not node.free_symbols & wanted:
            continue
        if node.xreplace(mapping).is_real is False:
            return True
    return False


_MAX_ASSUMPTION_OPS = 60  # SymPy's `is_zero` on a long nested radical can take seconds


def _is_zero(value: Any) -> bool | None:
    """True or False when decided; None when the residual vanishes to 50 digits but no further.

    A long numeric residual (a nested radical root put back) skips SymPy's assumption system,
    which can spend seconds on it, and is decided at 50 digits only."""
    if value.free_symbols or value.count_ops() <= _MAX_ASSUMPTION_OPS:
        zero = value.is_zero
        if zero is not None:
            return bool(zero)
    if value.free_symbols:
        zero = sympy.simplify(value).is_zero
        return None if zero is None else bool(zero)
    approx = sympy.N(value, _PRECISION)
    if approx.has(sympy.nan):
        return False  # no value: not a zero
    return None if abs(approx) < _TINY else False


def _small_residual(check: Any, mapping: dict[Any, Any]) -> bool:
    """The equation vanishes at 60-digit values, relative to the size of its terms."""
    total: Any = sympy.Integer(0)
    scale: Any = sympy.Integer(1)
    for term in sympy.Add.make_args(check):
        value = term.xreplace(mapping).evalf(_WORK)
        if not value.is_number or value.has(sympy.zoo, sympy.nan, sympy.oo, -sympy.oo):
            return False
        total += value
        scale += abs(value)
    return bool(abs(total) <= _TINY * scale)


def _in_domain(problem: _Problem, mapping: dict[Any, Any]) -> bool:
    for op, expr in problem.constraints:
        value = expr.xreplace(mapping)
        if value.free_symbols or not _numeric_ok(op, value, problem.complex_domain):
            return False
    return True


def _holds_numerically(values: Sequence[_Value], problem: _Problem) -> bool:
    """Every equation vanishes at the 60-digit values, inside the domain as written."""
    mapping = {u: v.approx for u, v in zip(problem.unknowns, values, strict=True)}
    if not all(_small_residual(check, mapping) for check in problem.checks):
        return False
    return _in_domain(problem, mapping)


def _holds(values: Sequence[_Value], problem: _Problem) -> bool:
    """Substitute a numeric candidate back; no extraneous root survives.

    SymPy 1.14 `solveset` returns {-1, 3} for `ln(x) + ln(x - 2) = ln(3)`; this drops -1.
    """
    if not problem.complex_domain and any(not v.real for v in values):
        return False
    if not _holds_numerically(values, problem):
        return False
    if any(v.exact is None for v in values):
        return True  # roots of the eliminated polynomials, verified to 60 digits
    mapping = {u: v.exact for u, v in zip(problem.unknowns, values, strict=True)}
    for check in problem.checks:
        if not problem.complex_domain and _leaves_the_reals(check, mapping):
            return False
        value = check.subs(mapping, simultaneous=True)
        if value.has(sympy.zoo, sympy.nan) or _is_zero(value) is False:
            return False
    for op, expr in problem.constraints:
        if not _numeric_ok(op, expr.subs(mapping, simultaneous=True), problem.complex_domain):
            return False
    return True


# --- solve: parametric rows, checked at sample points --------------------------------------

_POOL = tuple(
    sympy.Rational(v)
    for v in ("2", "-3", "1/2", "5", "-1/3", "7/2", "-2", "1", "3", "-5", "-1/2", "1/7", "-7",
              "10", "-10", "1000", "-1000", "1/1000", "-1/1000", "0", "100", "-100", "1/3")
)  # fmt: skip
_OFFSETS = tuple(sympy.Rational(v) for v in ("0", "1/1000", "1/10", "1", "10", "1000"))


def _near(value: Any) -> Any:
    """A rational at or next to a real number (boundaries such as -1/4 or sqrt(2))."""
    if value.is_Rational:
        return value
    return sympy.Rational(Fraction(str(sympy.N(value, 30))).limit_denominator(10**6))


def _boundaries(p: Any, relations: Sequence[Any]) -> list[Any]:
    """Where relations on `p` alone change truth value."""
    out: list[Any] = []
    for relation in relations:
        parts = [relation]
        if isinstance(relation, (sympy.Or, sympy.And)):
            parts = list(relation.atoms(sympy.core.relational.Relational))
        for part in parts:
            if part.free_symbols != {p} or _has_periodic(part):
                continue
            try:
                zeros = sympy.solveset(part.lhs - part.rhs, p, sympy.S.Reals)
            except (NotImplementedError, ValueError, TypeError):
                continue
            if isinstance(zeros, sympy.FiniteSet) and len(zeros) <= 6:
                out += [_near(z) for z in zeros if z.is_real]
    return out


def _pool(p: Any, relations: Sequence[Any]) -> list[Any]:
    """Values next to every boundary first (where rows break), then generic values."""
    found = _boundaries(p, relations)
    values: list[Any] = []
    for b in found:
        values += [b + s * o for o in _OFFSETS for s in (1, -1)]
    ordered = sorted(set(found))
    values += [(u + v) / 2 for u, v in itertools.pairwise(ordered)]
    values += [(3 * u + v) / 4 for u, v in itertools.pairwise(ordered)]
    values += list(_POOL)
    return list(dict.fromkeys(values))


def _sample_points(
    symbols: Sequence[Any], relations: Sequence[Any], hints: Sequence[Any] = ()
) -> list[dict[Any, Any]]:
    """Points meeting every relation: values next to each boundary on the allowed side (of the
    relations and of `hints`, expressions whose sign change may break a row), both signs, small
    and large values. Deterministic (fixed seed)."""
    pools = [_pool(p, [*relations, *hints]) for p in symbols]
    if len(symbols) == 1:
        candidates: Iterable[tuple[Any, ...]] = ((v,) for v in pools[0])
    else:
        rng = _Choices(_SEED)
        candidates = (tuple(rng.choice(pool) for pool in pools) for _ in range(_SAMPLE_TRIES))
    seen: set[tuple[Any, ...]] = set()
    accepted: list[dict[Any, Any]] = []
    for combo in candidates:
        if combo in seen:
            continue
        seen.add(combo)
        assign = dict(zip(symbols, combo, strict=True))
        if all(_satisfied(r, assign) for r in relations):
            accepted.append(assign)
            if len(accepted) == _SAMPLES:
                break
    return accepted


def _row_holds_at(values: Sequence[Any], assign: dict[Any, Any], problem: _Problem) -> bool:
    """The row, at one sample point, is real (real domain), defined, in the domain as written,
    and solves the original equations to 60 digits.

    A failure at 70-digit floats is checked again exactly: `x = a + exp(b)` at b = -100 puts
    `x - a` below the float resolution (a false "not in the domain")."""
    if _row_holds_in_floats(values, assign, problem):
        return True
    return _row_holds_exactly(values, assign, problem)


def _row_holds_exactly(values: Sequence[Any], assign: dict[Any, Any], problem: _Problem) -> bool:
    if sum(v.count_ops() for v in values) > 4 * _MAX_SET_OPS:
        return False
    point = dict(assign)
    for unknown, value in zip(problem.unknowns, values, strict=True):
        at = value.xreplace(assign)
        if at.has(sympy.zoo, sympy.nan) or at.free_symbols:
            return False
        if not problem.complex_domain and _is_real_number(at) is False:
            return False
        point[unknown] = at
    if not _in_domain(problem, point):
        return False
    for check in problem.checks:
        value = check.xreplace(point)
        if value.free_symbols or value.has(sympy.zoo, sympy.nan) or _is_zero(value) is False:
            return False
    return True


def _approx(value: Any, digits: int) -> Any:
    """A number as a Float of `digits` digits, for numeric comparison only. An algebraic value
    (`sqrt(2)`, `(-1 + sqrt(5))/2`) is evaluated with `evalf`; `sympy.Float` takes only
    numbers mpmath can read directly."""
    if isinstance(value, int | float) or value.is_Float or value.is_Rational:
        return sympy.Float(value, digits)
    return sympy.Float(value.evalf(digits), digits)


def _row_holds_in_floats(values: Sequence[Any], assign: dict[Any, Any], problem: _Problem) -> bool:
    point: dict[Any, Any] = {k: _approx(v, _WORK + 10) for k, v in assign.items()}
    for unknown, value in zip(problem.unknowns, values, strict=True):
        at = value.xreplace(assign)
        if at.has(sympy.zoo, sympy.nan) or at.free_symbols:
            return False
        approx = sympy.N(at, _WORK + 10)
        if not approx.is_number or approx.has(sympy.nan):
            return False
        re, im = approx.as_real_imag()
        if not problem.complex_domain:
            if abs(im) > _TINY * (1 + abs(re)):
                return False
            approx = re
        point[unknown] = approx
    if not _in_domain(problem, point):
        return False
    return all(_small_residual(check, point) for check in problem.checks)


def _verdict(
    values: Sequence[Any], relations: Sequence[Any], problem: _Problem, hints: Sequence[Any] = ()
) -> str:
    """ "pass" (at least `_MIN_SAMPLES` points, all hold), "fail" (one fails; "never" when
    none holds) or "few" (too few points meet the relations)."""
    symbols = sorted(
        set(problem.params).union(
            *(v.free_symbols for v in values), *(r.free_symbols for r in relations)
        ),
        key=str,
    )
    if not symbols:
        return "pass" if _row_holds_at(values, {}, problem) else "never"
    points = _sample_points(symbols, relations, hints)
    if sum(v.count_ops() for v in values) > _MAX_SET_OPS:
        points = points[:_MIN_SAMPLES]  # long closed forms: the minimum, to bound the time
    results = [_row_holds_at(values, assign, problem) for assign in points]
    if not any(results):
        return "never"  # holds nowhere, or its conditions hold at no sampled value
    if not all(results):
        return "fail"
    return "pass" if len(results) >= _MIN_SAMPLES else "few"


def _linear_in(expr: Any, node: Any) -> Any | None:
    """`G` with `expr = c*(node - G)`, when `expr` is linear in `node`."""
    marker = sympy.Dummy()
    replaced = expr.xreplace({node: marker})
    if node in sympy.preorder_traversal(replaced):
        return None
    expanded = sympy.expand(replaced)
    c = expanded.coeff(marker, 1)
    d = expanded.coeff(marker, 0)
    if c == 0 or c.has(marker) or d.has(marker) or sympy.expand(c * marker + d - expanded) != 0:
        return None
    return -d / c


def _isolation_options(mapping: dict[Any, Any], problem: _Problem) -> list[list[Any]]:
    """Sign conditions from back-substitution: `sqrt(E) = G` needs `G >= 0` at the row; for
    `abs(E) = G` also the case `E >= 0` or `E <= 0`."""
    if problem.complex_domain:
        return []
    wanted = set(problem.unknowns)
    options: list[list[Any]] = []
    for check in problem.checks:
        for node in sympy.preorder_traversal(check):
            even = (
                node.is_Pow
                and node.exp.is_Rational
                and node.exp.is_positive
                and node.exp.q % 2 == 0
                and node.base.free_symbols & wanted
            )
            absolute = isinstance(node, sympy.Abs) and node.args[0].free_symbols & wanted
            if not (even or absolute):
                continue
            g = _linear_in(check, node)
            if g is None:
                continue
            sign = _relation(">=", g.subs(mapping, simultaneous=True))
            if sign is None or sign is sympy.false:
                continue
            options.append([sign])
            if absolute:
                inner = node.args[0].subs(mapping, simultaneous=True)
                for op_expr in (inner, -inner):
                    case = _relation(">=", op_expr)
                    if case is not None and case is not sympy.false:
                        options.append([sign, case])
    if len(options) > 1:
        options.append([r for option in options for r in option])
    return options[:8]


def _piecewise_relations(residual: Any, p: Any) -> list[Any] | None:
    """Where a residual in one parameter vanishes, when it is rational after resolving `abs`
    (square roots of perfect squares become `abs`); None when it is not of that kind."""
    expr = residual.replace(
        lambda n: n.is_Pow and n.exp == sympy.Rational(1, 2),
        lambda n: sympy.sqrt(sympy.factor(n.base)),
    )
    absolutes = list(expr.atoms(sympy.Abs))
    if not absolutes or any(
        n.is_Pow and not n.exp.is_Integer and n.base.has(p)
        for n in sympy.preorder_traversal(expr.xreplace({a: sympy.Dummy() for a in absolutes}))
    ):
        return None
    breaks: list[Any] = []
    for a in absolutes:
        zeros = _univariate_set(sympy.Eq(a.args[0], 0), p)
        if not isinstance(zeros, sympy.FiniteSet) and zeros != sympy.S.EmptySet:
            return None
        breaks += [z for z in zeros if z.is_real]
    breaks = sorted(set(breaks), key=lambda z: sympy.N(z))
    edges = [-sympy.oo, *breaks, sympy.oo]
    found: Any = sympy.S.EmptySet
    for low, high in itertools.pairwise(edges):
        if low == -sympy.oo:
            inside = (high - 1) if high != sympy.oo else sympy.Integer(0)
        elif high == sympy.oo:
            inside = low + 1
        else:
            inside = (low + high) / 2
        signs = {a: sympy.sign(a.args[0].subs(p, inside)) for a in absolutes}
        piece = sympy.simplify(expr.xreplace({a: s * a.args[0] for a, s in signs.items()}))
        if piece == 0:
            found = found | sympy.Interval.open(low, high)
    for b in breaks:
        if sympy.simplify(expr.subs(p, b)) == 0:
            found = found | sympy.FiniteSet(b)
    return _set_relations(p, sympy.Union(found) if found != sympy.S.EmptySet else found)


def _residual_options(residuals: Sequence[Any]) -> list[list[Any]]:
    options: list[list[Any]] = []
    for residual in residuals:
        symbols = residual.free_symbols
        if len(symbols) != 1 or residual.count_ops() > _MAX_SET_OPS:
            continue
        (p,) = symbols
        relations = _piecewise_relations(residual, p)
        if relations is not None:
            options.append(relations)
        found = _univariate_set(sympy.Eq(residual, 0), p)
        if found is not None:
            relations = _set_relations(p, found)
            if relations is not None:
                options.append(relations)
    return options


def _parametric_row(
    values: tuple[Any, ...], given: Sequence[Any], problem: _Problem
) -> tuple[_Row | None, str]:
    """A candidate that depends on symbols: its conditions, checked at sample points.

    Returns the row, or None with "extraneous" (never a solution at the sampled values, or a
    necessary condition that cannot hold) or "unverified" (holds somewhere, but no stated
    conditions make it hold everywhere they are met).
    """
    mapping = dict(zip(problem.unknowns, values, strict=True))
    if not problem.complex_domain and any(v.has(sympy.I) for v in values):
        # A principal-branch form (Cardano) is never shown in the real domain.
        held = _passing_points(values, given, problem)
        return None, "unverified" if held else "extraneous"
    relations: list[Any] = list(given)
    for value in values:
        relations += _derived(value, problem.complex_domain)
    for op, expr in problem.constraints:
        relation = _relation(op, expr.subs(mapping, simultaneous=True))
        if relation is not None:
            relations.append(relation)
    residuals = []
    for check in problem.checks:
        residual = check.subs(mapping, simultaneous=True)
        if residual.has(sympy.zoo, sympy.nan) or residual.is_zero is False:
            return None, "extraneous"
        if residual.is_zero is not True:
            residuals.append(residual)
    base = _normalized(relations)
    if any(r is sympy.false for r in base):
        return None, "extraneous"
    options = _isolation_options(mapping, problem)
    hints = [r for option in options for r in option]
    first = _verdict(values, base, problem, hints)
    if first == "pass":
        return _row(values, base), "ok"
    if first == "never":
        return None, "extraneous"
    if residuals:
        options += _residual_options(residuals)
    for option in options:
        tightened = _normalized([*base, *option])
        if any(r is sympy.false for r in tightened):
            continue
        if _verdict(values, tightened, problem, hints) == "pass":
            return _row(values, tightened), "ok"
    return None, "unverified"


def _passing_points(
    values: tuple[Any, ...], given: Sequence[Any], problem: _Problem
) -> list[dict[Any, Any]]:
    """The sample points where an unverified candidate does solve the equations."""
    relations = _normalized(
        [*given, *(r for v in values for r in _derived(v, problem.complex_domain))]
    )
    if any(r is sympy.false for r in relations):
        return []
    symbols = sorted(
        set(problem.params).union(
            *(v.free_symbols for v in values), *(r.free_symbols for r in relations)
        ),
        key=str,
    )
    points = _sample_points(symbols, relations)
    if any(v.has(sympy.I) for v in values) or sum(v.count_ops() for v in values) > _MAX_SET_OPS:
        points = points[:_MIN_SAMPLES]  # long closed forms: the minimum, to bound the time
    return [p for p in points if _row_holds_at(values, p, problem)]


def _covered(
    values: tuple[Any, ...], points: Sequence[dict[Any, Any]], rows: Sequence[_Row]
) -> bool:
    """At every point where the candidate holds, a kept row (its conditions met) has the same
    value: SymPy's complex cube-root rows equal the real row where they turn real (a = 0)."""
    for point in points:
        here = [sympy.N(v.xreplace(point), _WORK) for v in values]
        if not any(
            all(_satisfied(r, point) for r in row.relations)
            and all(
                v.exact is not None and _close(sympy.N(v.exact.xreplace(point), _WORK), h)
                for v, h in zip(row.values, here, strict=True)
            )
            for row in rows
        ):
            return False
    return True


def _close(a: Any, b: Any) -> bool:
    """Two sampled values agree to 40 digits; a NaN agrees with nothing."""
    if a.has(sympy.nan) or b.has(sympy.nan):
        return False
    return bool(abs(a - b) <= _TINY * (1 + abs(b)))


def _row(values: tuple[Any, ...], relations: Sequence[Any]) -> _Row:
    return _Row(
        tuple(_exact(v) for v in values),
        tuple(_relation_text(r) for r in relations),
        tuple(relations),
    )


def _derived(expr: Any, complex_domain: bool) -> list[Any]:
    """Where a value is defined: denominators != 0; in the real domain even radicands >= 0
    and ln arguments > 0."""
    out = []
    for op, base in _expr_constraints(expr):
        if complex_domain and op != "!=":
            if op == ">=":
                continue
            op = "!="
        relation = _relation(op, base)
        if relation is not None:
            out.append(relation)
    return out


def _unpack(values: tuple[Any, ...]) -> list[tuple[tuple[Any, ...], list[Any]]]:
    """Split Piecewise components into (values, conditions) branches; nan branches go."""
    options: list[list[tuple[Any, Any]]] = []
    for value in values:
        if isinstance(value, sympy.Piecewise):
            options.append([(e, c) for e, c in value.args if not e.has(sympy.nan)])
        else:
            options.append([(value, sympy.true)])
    out = []
    for choice in itertools.product(*options):
        relations: list[Any] = []
        for _, condition in choice:
            relations += _split(condition)
        out.append((tuple(e for e, _ in choice), relations))
    return out


# --- solve: candidates to an outcome --------------------------------------------------------


def _same(a: _Value, b: _Value) -> bool:
    if a.exact is not None and b.exact is not None and a.exact == b.exact:
        return True
    if a.approx is None or b.approx is None:
        if a.exact is not None and b.exact is not None and a.approx is None and b.approx is None:
            return bool(sympy.simplify(a.exact - b.exact) == 0)
        return False
    if abs(a.approx - b.approx) > _TINY * (1 + abs(a.approx)):
        return False
    if a.exact is not None and b.exact is not None:
        return bool(sympy.simplify(a.exact - b.exact) == 0)
    return True


def _same_row(a: _Row, b: _Row) -> bool:
    return a.conditions == b.conditions and all(
        _same(u, v) for u, v in zip(a.values, b.values, strict=True)
    )


def _value_text(v: _Value) -> str:
    return printer.text(v.exact) if v.exact is not None else ""


def _ordered(rows: list[_Row]) -> list[_Row]:
    """Duplicates removed; by numeric value (real, then imaginary part) when all are numbers."""
    kept: list[_Row] = []
    for row in rows:
        if not any(_same_row(row, k) for k in kept):
            kept.append(row)
    texts = [tuple(_value_text(v) for v in row.values) for row in kept]
    if all(v.approx is not None for row in kept for v in row.values):
        keyed = [
            (tuple(v.approx.as_real_imag() for v in row.values), text, row)
            for row, text in zip(kept, texts, strict=True)
        ]
        return [row for _, _, row in sorted(keyed, key=lambda item: (item[0], item[1]))]
    order = sorted(range(len(kept)), key=lambda i: texts[i])
    return [kept[i] for i in order]


def _verified_rows(
    candidates: Sequence[tuple[tuple[Any, ...], Sequence[Any]]], problem: _Problem
) -> tuple[list[_Row], bool]:
    """The candidates that pass the gate; and whether one was dropped unverified."""
    rows: list[_Row] = []
    unverified = False
    doubtful: list[tuple[tuple[Any, ...], Sequence[Any]]] = []
    sampled = 0
    for values, relations in candidates:
        if any(v.free_symbols for v in values) or relations or problem.params:
            sampled += 1
            if sampled > _MAX_SAMPLED_ROWS:
                unverified = True
                continue
            row, status = _parametric_row(values, relations, problem)
            if row is not None:
                rows.append(row)
            elif status == "unverified":
                doubtful.append((values, relations))
            continue
        exact = tuple(_exact(v) for v in values)
        if _holds(exact, problem):
            rows.append(_Row(exact))
    for values, relations in doubtful:
        if not _covered(values, _passing_points(values, relations, problem), rows):
            unverified = True
    return _ordered(_merged(rows)), unverified


def _merged(rows: list[_Row]) -> list[_Row]:
    """Rows with the same values and conditions on one symbol become one row whose conditions
    are the union (`a^3 if a >= 0` and `a^3 if a <= 0` → `a^3`)."""
    out: list[_Row] = []
    for row in rows:
        twin = next(
            (
                k
                for k in out
                if k.relations
                and row.relations
                and all(_same(u, v) for u, v in zip(row.values, k.values, strict=True))
            ),
            None,
        )
        symbols = set().union(
            *(r.free_symbols for r in (*row.relations, *(twin.relations if twin else ())))
        )
        if twin is None or len(symbols) != 1:
            out.append(row)
            continue
        (p,) = symbols
        joined = sympy.Or(sympy.And(*twin.relations), sympy.And(*row.relations))
        try:
            union = sympy.S.Reals if joined is sympy.true else joined.as_set()
        except (NotImplementedError, ValueError, TypeError):
            out.append(row)
            continue
        relations = _set_relations(p, union.intersect(sympy.S.Reals))
        if relations is None or sympy.false in relations:
            out.append(row)
            continue
        out[out.index(twin)] = _Row(
            twin.values, tuple(_relation_text(r) for r in relations), tuple(relations)
        )
    return out


def _none(problem: _Problem) -> _Outcome:
    return _Outcome("none")


def _candidates(
    candidates: Sequence[tuple[tuple[Any, ...], Sequence[Any]]],
    problem: _Problem,
    proven: bool = True,
) -> _Outcome:
    """Verify every candidate and build the outcome (finite, parametric or none).

    `proven`: the candidates are every solution (before verification); only then may an empty
    result be `none`.
    """
    rows, unverified = _verified_rows(candidates, problem)
    if not rows:
        if unverified or not proven:
            if problem.params:
                raise _general_parameters()
            raise _NoClosedForm()
        return _none(problem)
    outcome = _rows_outcome(rows, problem)
    if unverified:
        outcome.incomplete(_NOTE_UNVERIFIED)
    if not proven:
        outcome.incomplete(_NOTE_INCOMPLETE)
    return outcome


def _rows_outcome(rows: list[_Row], problem: _Problem) -> _Outcome:
    if not rows:
        return _none(problem)
    symbolic = any(v.exact is not None and v.exact.free_symbols for r in rows for v in r.values)
    return _Outcome("parametric" if symbolic else "finite", rows)


# --- solve: sets and families ---------------------------------------------------------------


def _parameter_name(taken: frozenset[str]) -> str:
    for name in _PARAMETER_NAMES:
        if name not in taken:
            return name
    index = 1
    while f"n{index}" in taken:
        index += 1
    return f"n{index}"


def _is_family(part: Any) -> bool:
    return bool(
        isinstance(part, sympy.ImageSet)
        and len(part.lamda.variables) == 1
        and part.base_sets == (sympy.S.Integers,)
    )


class _Piece(NamedTuple):
    """An interval of real values; a single point is `[m, m]` (SymPy turns that into a set)."""

    start: Any
    end: Any
    left_open: bool
    right_open: bool

    def as_set(self) -> Any:
        return sympy.Interval(self.start, self.end, self.left_open, self.right_open)


def _set_pieces(found: Any) -> list[_Piece]:
    """A union of intervals and points as sorted intervals (a point is a closed interval)."""
    if found == sympy.S.EmptySet:
        return []
    parts = list(found.args) if isinstance(found, sympy.Union) else [found]
    pieces: list[_Piece] = []
    for part in parts:
        if isinstance(part, sympy.Interval):
            pieces.append(_Piece(part.start, part.end, bool(part.left_open), bool(part.right_open)))
        elif isinstance(part, sympy.FiniteSet) and all(m.is_real for m in part):
            pieces += [_Piece(m, m, False, False) for m in part]
        else:
            raise _no_simple_description()
    pieces.sort(key=lambda piece: sympy.N(piece.start) if piece.start.is_finite else -math.inf)
    return pieces


_LATEX_OPS = {"<": "<", "<=": r"\leq", ">": ">", ">=": r"\geq", "!=": r"\neq", "=": "="}


def _set_payload(found: Any, name: str) -> dict[str, Any]:
    """A set of real values as `intervals` (null for an infinite end), the single points the
    intervals miss as `excluded`, and plain inequality text (`x > 0`, `0 <= x <= 1`, `x != 0`,
    `x <= -1 or x >= 1`) with its LaTeX."""
    pieces = _set_pieces(found)
    runs: list[list[Any]] = [[pieces[0]]]
    for piece in pieces[1:]:
        last = runs[-1][-1]
        if last.end == piece.start and last.right_open and piece.left_open:
            runs[-1].append(piece)
        else:
            runs.append([piece])
    intervals: list[dict[str, Any]] = []
    excluded: list[Any] = []
    texts: list[str] = []
    latexes: list[str] = []
    symbol = sympy.Symbol(name)
    for run in runs:
        low, high = run[0].start, run[-1].end
        low_closed, high_closed = not run[0].left_open, not run[-1].right_open
        intervals.append(
            {
                "lower": printer.text(low) if low.is_finite else None,
                "upper": printer.text(high) if high.is_finite else None,
                "lower_closed": bool(low.is_finite and low_closed),
                "upper_closed": bool(high.is_finite and high_closed),
            }
        )
        parts: list[tuple[str, str, Any]] = []  # (left, op, right) with the name as a side
        if low.is_finite and high.is_finite and low == high:
            parts.append((name, "=", low))
        elif low.is_finite and high.is_finite:
            parts.append(("", "<=" if low_closed else "<", low))
            parts.append((name, "<=" if high_closed else "<", high))
        elif low.is_finite:
            parts.append((name, ">=" if low_closed else ">", low))
        elif high.is_finite:
            parts.append((name, "<=" if high_closed else "<", high))
        missing = [piece.end for piece in run[:-1]]
        excluded += missing
        text_parts: list[str] = []
        latex_parts: list[str] = []
        if len(parts) == 2:  # a chain: low <= x <= high
            (_, op1, a), (_, op2, b) = parts
            text_parts.append(f"{printer.text(a)} {op1} {name} {op2} {printer.text(b)}")
            latex_parts.append(
                f"{printer.latex(a)} {_LATEX_OPS[op1]} {printer.latex(symbol)} "
                f"{_LATEX_OPS[op2]} {printer.latex(b)}"
            )
        elif parts:
            (_, op, a) = parts[0]
            text_parts.append(f"{name} {op} {printer.text(a)}")
            latex_parts.append(f"{printer.latex(symbol)} {_LATEX_OPS[op]} {printer.latex(a)}")
        for point in missing:
            text_parts.append(f"{name} != {printer.text(point)}")
            latex_parts.append(f"{printer.latex(symbol)} \\neq {printer.latex(point)}")
        texts.append(" and ".join(text_parts))
        latexes.append(r" \land ".join(latex_parts))
    out: dict[str, Any] = {
        "description": " or ".join(texts),
        "latex": r" \lor ".join(latexes),
        "intervals": intervals,
    }
    if excluded:
        out["excluded"] = [printer.text(p) for p in excluded]
    return out


def _domain_set(problem: _Problem) -> Any:
    """The real values of the one unknown where the equations as written are defined."""
    (x,) = problem.unknowns
    found: Any = sympy.S.Reals
    for op, expr in problem.constraints:
        if expr.free_symbols - {x} or _has_periodic(expr):
            raise _no_simple_description()
        relation = {"!=": sympy.Ne, ">=": sympy.Ge, ">": sympy.Gt}[op](expr, 0)
        part = _univariate_set(relation, x)
        if part is None:
            raise _no_simple_description()
        found = found.intersect(part)
    return found


def _set_points(found: Any) -> list[Any]:
    """Sample points of a union of intervals and points: ends, middles, far values."""
    pieces = list(found.args) if isinstance(found, sympy.Union) else [found]
    points: list[Any] = []
    for piece in pieces:
        if isinstance(piece, sympy.FiniteSet):
            points += list(piece)
            continue
        if not isinstance(piece, sympy.Interval):
            raise _no_simple_description()
        low, high = piece.start, piece.end
        if low.is_finite and high.is_finite:
            width = high - low
            points += [low + width / 1000, (low + high) / 2, high - width / 1000]
        elif low.is_finite:
            points += [low + sympy.Rational(1, 1000), low + 1, low + 10, low + 1000]
        elif high.is_finite:
            points += [high - sympy.Rational(1, 1000), high - 1, high - 10, high - 1000]
        else:
            points += [sympy.Rational(-7, 3), sympy.Rational(1, 2), sympy.Integer(5)]
            points += [sympy.Integer(-1000), sympy.Integer(1000)]
        if low.is_finite and not piece.left_open:
            points.append(low)
        if high.is_finite and not piece.right_open:
            points.append(high)
    return [_near(p) if p.is_real else p for p in points]


def _verify_set(found: Any, problem: _Problem) -> None:
    """Every sampled point of a claimed solution set solves the equation inside its domain."""
    (x,) = problem.unknowns
    for point in _set_points(found):
        mapping = {x: sympy.Float(point, _WORK + 10) if not point.is_Rational else point}
        if not _in_domain(problem, mapping) or not all(
            _small_residual(check, mapping) for check in problem.checks
        ):
            raise _no_simple_description()


def _complex_identity(problem: _Problem) -> bool:
    """An identity in the complex domain, checked off the real line and off principal branches."""
    (x,) = problem.unknowns
    points = [
        sympy.Rational(1) + 2 * sympy.I,
        sympy.Rational(-3) + sympy.I / 2,
        sympy.Rational(-1, 2) - 2 * sympy.I,
        sympy.Rational(2) - 3 * sympy.I,
        sympy.Rational(-5) - sympy.Rational(7, 3) * sympy.I,
        sympy.Rational(-2),
    ]
    for point in points:
        mapping = {x: point}
        if not _in_domain(problem, mapping):
            continue
        for expr in problem.exprs:
            value = _sampled(expr, mapping)
            if value is None or abs(value) > _TINY:
                return False
    return True


def _as_outcome(found: Any, problem: _Problem) -> _Outcome:
    """A verified set of real values of the one unknown as `none`, `all`, finite or `set`."""
    if found == sympy.S.EmptySet:
        return _none(problem)
    if found == sympy.S.Reals:
        _verify_set(found, problem)
        return _Outcome("all")
    if isinstance(found, sympy.FiniteSet):
        return _candidates([((m,), []) for m in found], problem)
    _verify_set(found, problem)
    _set_payload(found, "x")  # refuses a set without a plain description
    return _Outcome("set", set_value=found)


def _everything(problem: _Problem) -> _Outcome:
    """Both sides agree: the answer is the domain of the equation as written."""
    if problem.complex_domain:
        if not _complex_identity(problem):
            raise MathError(
                "this identity does not hold for every complex number",
                hint="it depends on the branch of a function; solve in the real domain",
            )
        if problem.constraints:
            raise _no_simple_description()
        return _Outcome("all")
    if problem.params:
        if any(expr.free_symbols & set(problem.unknowns) for _, expr in problem.constraints):
            raise _no_simple_description()
        relations = _normalized(
            [r for op, e in problem.constraints if (r := _relation(op, e)) is not None]
        )
        if any(r is sympy.false for r in relations):
            return _none(problem)
        return _Outcome(
            "all", conditions=[_relation_text(r) for r in relations], relations=relations
        )
    return _as_outcome(_domain_set(problem), problem)


def _families(families: list[Any], problem: _Problem) -> list[Any]:
    """Family members at n = -2..2 must pass the gate (no parameters only)."""
    if problem.params:
        return families
    n = sympy.Dummy("n", integer=True)
    for family in families:
        expr = family.lamda.expr.xreplace({family.lamda.variables[0]: n})
        for k in range(-2, 3):
            value = _exact(expr.xreplace({n: k}))
            if not _holds((value,), problem):
                raise _no_simple_description()
    return families


def _joined_conditions(found: Any, x: Any) -> Any:
    """A union of condition sets whose parameter conditions agree (`cos(x)^2 = a`: both
    `-1 <= sqrt(a) <= 1` and `-1 <= -sqrt(a) <= 1` read 0 <= a <= 1) as one condition set."""
    if not isinstance(found, sympy.Union) or not all(
        isinstance(part, sympy.ConditionSet) for part in found.args
    ):
        return found
    keys = []
    for part in found.args:
        if x in part.condition.free_symbols:
            return found
        try:
            relations = _normalized([*_split(part.condition), *_derived(part.condition, False)])
        except MathError:
            return found
        keys.append(sorted(_relation_text(r) for r in relations))
    if any(key != keys[0] for key in keys):
        return found
    first = found.args[0]
    return sympy.ConditionSet(
        x, first.condition, sympy.Union(*(part.base_set for part in found.args))
    )


def _from_set(found: Any, problem: _Problem) -> _Outcome:
    """A SymPy solution set as finite solutions, families, an interval set, or a refusal."""
    (x,) = problem.unknowns
    relations: list[Any] = []
    found = _joined_conditions(found, x)
    if isinstance(found, sympy.ConditionSet):
        if x in found.condition.free_symbols:
            raise _NoClosedForm()
        relations = _split(found.condition)
        found = found.base_set
    if found == sympy.S.EmptySet:
        if problem.params:
            raise _general_parameters()  # SymPy's empty set is no proof
        return _none(problem)
    if found == problem.domain:
        return _everything(problem)
    parts = list(found.args) if isinstance(found, sympy.Union) else [found]
    members: list[Any] = []
    families: list[Any] = []
    intervals = False
    for part in parts:
        if isinstance(part, sympy.FiniteSet):
            try:
                members.extend(part)
            except TypeError:
                raise _no_simple_description() from None
        elif _is_family(part):
            families.append(part)
        elif isinstance(part, sympy.Interval):
            intervals = True
        elif isinstance(part, sympy.ConditionSet):
            raise _NoClosedForm()
        else:
            raise _no_simple_description()
    if intervals:
        if families or relations or problem.params or problem.complex_domain:
            raise _no_simple_description()
        return _as_outcome(found.intersect(_domain_set(problem)), problem)
    finite = _candidates([((m,), relations) for m in members], problem)
    if not families:
        return finite
    name = _parameter_name(problem.taken)
    n = sympy.Symbol(name, integer=True)
    families = _families(families, problem)
    lambdas = [f.lamda.expr.xreplace({f.lamda.variables[0]: n}) for f in families]
    for expr in lambdas:
        relations += _derived(expr, problem.complex_domain)
    relations = _normalized(relations)
    if any(r is sympy.false for r in relations):
        return finite
    order = sorted(range(len(lambdas)), key=lambda i: printer.text(lambdas[i]))
    return _Outcome(
        "family",
        rows=finite.rows,
        families=[printer.text(lambdas[i]) for i in order],
        parameter=name,
        conditions=[_relation_text(r) for r in relations],
        relations=relations,
        family_exprs=[lambdas[i] for i in order],
        family_symbol=n,
    )


def _periodic_in(expr: Any, unknowns: Sequence[Any], complex_domain: bool) -> bool:
    """Whether an unknown sits inside a periodic function (infinitely many solutions possible)."""
    wanted = set(unknowns)
    for node in sympy.preorder_traversal(expr):
        if isinstance(node, sympy.Pow):
            inside = node.exp.free_symbols
            periodic = complex_domain
        elif isinstance(node, sympy.exp):
            inside = node.free_symbols
            periodic = complex_domain
        elif isinstance(node, sympy.functions.elementary.trigonometric.TrigonometricFunction):
            inside = node.free_symbols
            periodic = True
        elif isinstance(node, sympy.functions.elementary.hyperbolic.HyperbolicFunction):
            inside = node.free_symbols
            periodic = complex_domain
        else:
            continue
        if periodic and inside & wanted:
            return True
    return False


# --- solve: one equation ----------------------------------------------------------------------


def _odd_cases(expr: Any, unknowns: Sequence[Any]) -> list[Any]:
    """The real reading of odd roots as a case split on the sign of each base:
    `b^(p/q)` is `b^(p/q)` where b >= 0 and `(-1)^p*(-b)^(p/q)` where b < 0."""
    return [case for case, _ in _signed_odd_cases(expr, unknowns)]


def _signed_odd_cases(
    expr: Any, unknowns: Sequence[Any]
) -> list[tuple[Any, list[tuple[Any, int]]]]:
    """`_odd_cases` with each case's sign choice: (base, 1) for b >= 0, (base, -1) for b < 0."""
    wanted = set(unknowns)
    bases = list(
        dict.fromkeys(n.base for n in sympy.preorder_traversal(expr) if _odd_root(n, wanted))
    )
    if not bases:
        return [(expr, [])]
    if 2 ** len(bases) > _MAX_CASES:
        raise _NoClosedForm()
    cases = []
    for signs in itertools.product((1, -1), repeat=len(bases)):
        choice = dict(zip(bases, signs, strict=True))

        def read(node: Any, choice: dict[Any, int] = choice) -> Any:
            if choice[node.base] == 1:
                return node
            return sympy.Integer(-1) ** node.exp.p * sympy.Pow(-node.base, node.exp)

        def chosen(node: Any, choice: dict[Any, int] = choice) -> bool:
            return _odd_root(node, wanted) and node.base in choice

        cases.append((expr.replace(chosen, read), list(choice.items())))
    return cases


def _rational_values(expr: Any, problem: _Problem) -> list[_Value] | None:
    """Roots of a rational function with rational coefficients, factor by factor; no `solve`."""
    (x,) = problem.unknowns
    numerator, denominator = sympy.fraction(sympy.together(expr))
    for part in (numerator, denominator):
        if part.free_symbols - {x} or not part.is_polynomial(x):
            return None
    try:
        poly = sympy.Poly(numerator, x)
    except sympy.PolynomialError:
        return None
    if not (poly.domain.is_ZZ or poly.domain.is_QQ) or poly.is_zero:
        return None
    return _polynomial_values(poly, problem.complex_domain)


def _power_values(expr: Any, problem: _Problem) -> list[_Value] | None:
    """Fractional powers of one base `±x` only: with `±x = t^L` (t >= 0, L the common
    denominator) the equation is rational in t, and its roots t >= 0 are every solution."""
    (x,) = problem.unknowns
    nodes = [
        n
        for n in sympy.preorder_traversal(expr)
        if n.is_Pow and n.exp.is_Rational and not n.exp.is_Integer and x in n.base.free_symbols
    ]
    bases = {n.base for n in nodes}
    if problem.complex_domain or len(bases) != 1 or not bases <= {x, -x}:
        return None
    sign = 1 if bases == {x} else -1
    lcm = math.lcm(*(int(n.exp.q) for n in nodes))
    t = sympy.Dummy("t", real=True)
    replaced = expr.xreplace({n: t ** (lcm * n.exp) for n in nodes}).xreplace({x: sign * t**lcm})
    numerator, denominator = sympy.fraction(sympy.together(replaced))
    try:
        poly = sympy.Poly(numerator, t)
        sympy.Poly(denominator, t)
    except sympy.PolynomialError:
        return None
    if not (poly.domain.is_ZZ or poly.domain.is_QQ) or poly.is_zero:
        return None
    values = []
    for root in _polynomial_values(poly, False):
        if root.approx < -_TINY:
            continue
        if root.exact is not None:
            values.append(_exact(sign * root.exact**lcm))
        else:
            values.append(_Value(None, sign * root.approx**lcm, True))
    return values


def _identically_zero(expr: Any, x: Any) -> bool:
    numerator = sympy.fraction(sympy.together(expr))[0]
    return bool(numerator == 0 or sympy.expand(numerator) == 0)


def _exact_one(expr: Any, problem: _Problem) -> _Outcome:
    """One equation, one unknown, no parameters, no odd roots of the unknown."""
    (x,) = problem.unknowns
    if _identically_zero(expr, x):
        return _everything(problem)
    values = _rational_values(expr, problem)
    if values is None:
        values = _power_values(expr, problem)
    if values is not None:
        return _rows_outcome(
            _ordered([_Row((v,)) for v in values if _holds((v,), problem)]), problem
        )
    identity = _identity_on_domain(expr, problem)
    if identity is not None:
        return identity
    try:
        found = sympy.solveset(expr, x, problem.domain)
    except (NotImplementedError, ValueError):
        raise _NoClosedForm() from None
    return _from_set(found, problem)


def _identity_on_domain(expr: Any, problem: _Problem) -> _Outcome | None:
    """`asin(x) + acos(x) = pi/2`, `ln(x^2) = 2*ln(abs(x))`: the difference has derivative 0
    on each interval of the domain (simplified with the sign of x fixed there), so it is
    constant there; the intervals where it is exactly 0 at one point are the solutions
    (`atan(x) + atan(1/x) = pi/2` holds for x > 0 only)."""
    (x,) = problem.unknowns
    if problem.complex_domain or _has_periodic(expr) or expr.count_ops() > _MAX_SET_OPS:
        return None
    try:
        domain = _domain_set(problem)
    except MathError:
        return None
    pieces = _set_pieces(domain)
    if not any(_small_on_points(expr, x, _set_points(p.as_set()), problem) for p in pieces):
        return None
    derivative = sympy.diff(expr, x)
    found: Any = sympy.S.EmptySet
    for piece in pieces:
        if piece.start == piece.end:
            if sympy.simplify(expr.xreplace({x: piece.start})) == 0:
                found = found | piece.as_set()
            continue
        if piece.start >= 0:
            t = sympy.Dummy("t", positive=True)
        elif piece.end <= 0:
            t = sympy.Dummy("t", negative=True)
        else:
            t = sympy.Dummy("t", real=True)
        if sympy.simplify(derivative.xreplace({x: t})) != 0:
            return None
        value = sympy.simplify(expr.xreplace({x: _inner_point(piece)}))
        if value == 0:
            found = found | piece.as_set()
        elif not value.is_number or value.is_zero is not False:
            return None
    return _as_outcome(found, problem)


def _inner_point(piece: Any) -> Any:
    low, high = piece.start, piece.end
    if low.is_finite and high.is_finite:
        return (low + high) / 2
    if low.is_finite:
        return low + 1
    if high.is_finite:
        return high - 1
    return sympy.Integer(1)


def _sampled(expr: Any, mapping: dict[Any, Any]) -> Any | None:
    """`expr` at a sample point, to 60 digits; None when it has no finite value there (SymPy
    gives NaN for `binomial(n, n)` at a Float, mpmath raises at a pole of gamma). None means
    "cannot decide at this point": a caller never counts it as a zero."""
    try:
        value = sympy.N(expr.xreplace(mapping), _WORK)
    except (ValueError, ZeroDivisionError):
        return None
    if not value.is_number or value.has(sympy.nan, sympy.zoo, sympy.oo, -sympy.oo):
        return None
    return value


def _small_on_points(expr: Any, x: Any, points: Sequence[Any], problem: _Problem) -> bool:
    """A cheap numeric screen before any simplification: 0 to 50 digits at every point."""
    for point in points:
        mapping = {x: sympy.Float(point, _WORK + 10)}
        if not _in_domain(problem, mapping):
            continue
        value = _sampled(expr, mapping)
        if value is None or abs(value) > sympy.Float(10) ** -50:
            return False
    return True


def _finite_members(expr: Any, problem: _Problem) -> list[_Row]:
    """The verified finite solutions of one case of an odd-root split."""
    (x,) = problem.unknowns
    values = _rational_values(expr, problem)
    if values is None:
        values = _power_values(expr, problem)
    if values is not None:
        return [_Row((v,)) for v in values if _holds((v,), problem)]
    try:
        found = sympy.solveset(expr, x, problem.domain)
    except (NotImplementedError, ValueError):
        raise _NoClosedForm() from None
    if found == sympy.S.EmptySet:
        return []
    if not isinstance(found, sympy.FiniteSet):
        raise _NoClosedForm()
    rows, _ = _verified_rows([((m,), []) for m in found], problem)
    return rows


def _square_bases(expr: Any, x: Any) -> Any:
    """Real domain: a power whose base is a perfect square, `(s^2)^r`, is `abs(s)^(2*r)`
    (`sqrt(x^2-4*x+4)` is `abs(x - 2)`); SymPy's solvers miss these as written."""

    def square(node: Any) -> bool:
        return bool(
            node.is_Pow
            and node.exp.is_Rational
            and not node.exp.is_Integer
            and x in node.base.free_symbols
            and node.base.is_polynomial(x)
            and _perfect_root(node.base, 2) is not None
        )

    def read(node: Any) -> Any:
        root = _perfect_root(node.base, 2)
        return sympy.Abs(root) ** (2 * node.exp)

    return expr.replace(square, read)


def _abs_cases(expr: Any, x: Any) -> list[Any]:
    """`abs(s)` replaced by s and by -s, for each absolute value of the unknown."""
    inner = list(dict.fromkeys(n.args[0] for n in expr.atoms(sympy.Abs) if x in n.free_symbols))
    if 2 ** len(inner) > _MAX_CASES:
        raise _NoClosedForm()
    cases = []
    for signs in itertools.product((1, -1), repeat=len(inner)):
        cases.append(
            expr.xreplace({sympy.Abs(s): sign * s for s, sign in zip(inner, signs, strict=True)})
        )
    return cases


def _solve_squares(expr: Any, problem: _Problem) -> _Outcome | None:
    """An equation with a power of a perfect square: as an absolute value; with fractional
    powers left over, by cases on the sign inside each absolute value (each verified)."""
    (x,) = problem.unknowns
    rewritten = _square_bases(expr, x)
    abs_powers = any(
        n.is_Pow and isinstance(n.base, sympy.Abs) and x in n.free_symbols
        for n in sympy.preorder_traversal(rewritten)
    )  # SymPy itself writes `(x^2)^(1/3)` as `abs(x)^(2/3)`
    if rewritten == expr and not abs_powers:
        return None
    fractional = any(
        n.is_Pow and n.exp.is_Rational and not n.exp.is_Integer and x in n.base.free_symbols
        for n in sympy.preorder_traversal(rewritten)
    )
    if not fractional:
        return _exact_one(rewritten, problem)
    rows: list[_Row] = []
    for case in _abs_cases(rewritten, x):
        if _identically_zero(case, x):
            raise _NoClosedForm()
        rows += _finite_members(case, problem)
    return _rows_outcome(_ordered(_unique_rows(rows)), problem)


def _unique_rows(rows: list[_Row]) -> list[_Row]:
    out: list[_Row] = []
    for row in rows:
        if not any(_same_row(row, kept) for kept in out):
            out.append(row)
    return out


def _solve_plain(problem: _Problem) -> _Outcome:
    (x,) = problem.unknowns
    (expr,) = problem.exprs
    if not problem.complex_domain:
        squares = _solve_squares(expr, problem)
        if squares is not None:
            return squares
    cases = [(expr, [])] if problem.complex_domain else _signed_odd_cases(expr, [x])
    if len(cases) == 1:
        return _exact_one(expr, problem)
    rows: list[_Row] = []
    regions: Any = sympy.S.EmptySet
    for case, signs in cases:
        if _identically_zero(case, x) or _zero_on_region(case, signs, x, problem):
            # `(x^3)^(1/3) = x`: every x where the bases have these signs
            regions = regions | _sign_region(signs, x)
            continue
        rows += _finite_members(case, problem)
    if regions == sympy.S.EmptySet:
        return _rows_outcome(_ordered(rows), problem)
    if any(row.values[0].exact is None for row in rows):
        raise _no_simple_description()
    points = sympy.FiniteSet(*(row.values[0].exact for row in rows))
    return _as_outcome(regions.intersect(_domain_set(problem)) | points, problem)


def _zero_on_region(case: Any, signs: Sequence[tuple[Any, int]], x: Any, problem: _Problem) -> bool:
    """One case of the odd-root split vanishes wherever its sign choice holds: checked at
    sample points, then simplified with the sign of x fixed on each interval."""
    try:
        region = _sign_region(signs, x)
        pieces = _set_pieces(region)
    except (_NoClosedForm, MathError):
        return False
    if not pieces or not all(
        _small_on_points(case, x, _set_points(p.as_set()), problem) for p in pieces
    ):
        return False
    for piece in pieces:
        if piece.start == piece.end:
            continue
        t = sympy.Dummy("t", positive=True)
        if piece.start >= 0:
            value = case.xreplace({x: t})
        elif piece.end <= 0:
            value = case.xreplace({x: -t})
        else:
            return False
        if sympy.simplify(value) != 0:
            return False
    return True


def _sign_region(signs: Sequence[tuple[Any, int]], x: Any) -> Any:
    """The real x where each base has the chosen sign (b >= 0 for 1, b < 0 for -1)."""
    found: Any = sympy.S.Reals
    for base, sign in signs:
        relation = sympy.Ge(base, 0) if sign == 1 else sympy.Lt(base, 0)
        part = _univariate_set(relation, x)
        if part is None:
            raise _NoClosedForm()
        found = found.intersect(part)
    return found


def _perfect_root(r: Any, m: int) -> Any | None:
    """`s` with `s^m = r` when r is visibly a perfect m-th power of a polynomial (`4*a^2`)."""
    if not r.free_symbols:
        return None
    coefficient, factors = sympy.factor(r).as_coeff_mul()
    if not coefficient.is_Rational or (m % 2 == 0 and coefficient < 0):
        return None
    sign = -1 if coefficient < 0 else 1
    p, p_exact = sympy.integer_nthroot(int(abs(coefficient.p)), m)
    q, q_exact = sympy.integer_nthroot(int(coefficient.q), m)
    if not (p_exact and q_exact):
        return None
    out: Any = sympy.Rational(sign * p, q)
    for factor in factors:
        base, exponent = factor.as_base_exp()
        if not exponent.is_Integer or int(exponent) % m:
            return None
        out *= base ** (int(exponent) // m)
    return out


def _binomial(poly: Any, x: Any, complex_domain: bool) -> list[tuple[tuple[Any, ...], list[Any]]]:
    """`c*x^m + d = 0` with parameters: real roots by cases on the sign of -d/c."""
    (m,), c = poly.terms()[0]
    d = poly.coeff_monomial(1)
    r = sympy.cancel(-d / c)
    out: list[tuple[tuple[Any, ...], list[Any]]] = []
    if m == 1:
        return [((r,), [])]
    exact = _perfect_root(r, m)
    if exact is not None:  # x^2 = a^2: x = ±a, not ±abs(a)
        return [((exact,), [])] if m % 2 == 1 else [((exact,), []), ((-exact,), [])]
    root = r ** sympy.Rational(1, m)
    if m % 2 == 1:
        out.append(((root,), [sympy.Ge(r, 0)]))
        out.append(((-((-r) ** sympy.Rational(1, m)),), [sympy.Le(r, 0)]))
    else:
        out.append(((root,), [sympy.Ge(r, 0)]))
        out.append(((-root,), [sympy.Ge(r, 0)]))
    return out


def _parametric_candidates(
    expr: Any, problem: _Problem, depth: int = 0
) -> tuple[list[tuple[tuple[Any, ...], list[Any]]], bool]:
    """Candidates for one equation with parameters, and whether they are every solution."""
    (x,) = problem.unknowns
    numerator = sympy.fraction(sympy.together(expr))[0]
    try:
        poly = sympy.Poly(numerator, x)
    except sympy.PolynomialError:
        poly = None
    if poly is not None and not any(c.has(x) for c in poly.coeffs()):
        return _polynomial_candidates(poly, x, problem.complex_domain)
    powers = _power_candidates(expr, problem)
    if powers is not None:
        return powers
    try:
        found = sympy.solve(expr, x, dict=True)
    except (NotImplementedError, sympy.PolynomialError, ValueError):
        found = []
    candidates: list[tuple[tuple[Any, ...], list[Any]]] = []
    for row in found:
        candidates += _unpack((row.get(x, x),))
    if candidates:
        return candidates, True
    if depth == 0:
        isolated = _isolated(expr, problem)
        if isolated is not None:
            return isolated
    try:
        found_set = sympy.solveset(expr, x, problem.domain)
    except (NotImplementedError, ValueError, TypeError):
        return [], False
    if isinstance(found_set, sympy.FiniteSet) and found_set != sympy.S.EmptySet:
        return [((m,), []) for m in found_set], True
    return [], False


def _power_candidates(
    expr: Any, problem: _Problem
) -> tuple[list[tuple[tuple[Any, ...], list[Any]]], bool] | None:
    """Fractional powers of one base `±x` (real domain): with `±x = t^L`, t >= 0, a polynomial
    in t; its roots give `x = ±t^L` under the condition t >= 0."""
    (x,) = problem.unknowns
    nodes = [
        n
        for n in sympy.preorder_traversal(expr)
        if n.is_Pow and n.exp.is_Rational and not n.exp.is_Integer and x in n.base.free_symbols
    ]
    bases = {n.base for n in nodes}
    if problem.complex_domain or len(bases) != 1 or not bases <= {x, -x}:
        return None
    sign = 1 if bases == {x} else -1
    lcm = math.lcm(*(int(n.exp.q) for n in nodes))
    t = sympy.Dummy("t", real=True)
    replaced = expr.xreplace({n: t ** (lcm * n.exp) for n in nodes}).xreplace({x: sign * t**lcm})
    numerator = sympy.fraction(sympy.together(replaced))[0]
    try:
        poly = sympy.Poly(numerator, t)
    except sympy.PolynomialError:
        return None
    if any(c.has(t) for c in poly.coeffs()):
        return None
    found, complete = _polynomial_candidates(poly, t, False)
    out = [
        ((sign * values[0] ** lcm,), [*relations, *_condition(">=", values[0])])
        for values, relations in found
    ]
    return out, complete


def _polynomial_candidates(
    poly: Any, x: Any, complex_domain: bool
) -> tuple[list[tuple[tuple[Any, ...], list[Any]]], bool]:
    """Roots of a polynomial in `x` whose coefficients hold other symbols: complete only when
    every root has a closed form."""
    candidates: list[tuple[tuple[Any, ...], list[Any]]] = []
    low = min(monomial[0] for monomial in poly.monoms())
    if low > 0:
        candidates.append(((sympy.Integer(0),), []))
        poly = sympy.Poly(sympy.cancel(poly.as_expr() / x**low), x)
    if poly.degree() < 1:
        return candidates, True
    if len(poly.terms()) == 2 and poly.coeff_monomial(1) != 0:
        if complex_domain:
            roots = sympy.roots(poly)
            if sum(roots.values()) == poly.degree():
                return candidates + [((r,), []) for r in roots], True
            return [], False
        return candidates + _binomial(poly, x, False), True
    if not complex_domain and poly.degree() > 2:
        # Real roots of a cubic or quartic with parameters need casework the Cardano and
        # Ferrari forms do not show (principal complex roots); only factors of degree <= 2,
        # binomials and quadratics in x^k (biquadratics) are solved.
        inner = _in_a_power(poly, x)
        if inner is not None:
            return candidates + inner[0], inner[1]
        try:
            factors = [f for f, _ in sympy.factor_list(poly.as_expr(), x)[1] if f.has(x)]
        except (NotImplementedError, sympy.PolynomialError):
            return [], False
        if len(factors) < 2 and not (len(factors) == 1 and factors[0] != poly.as_expr()):
            return [], False
        complete = True
        for factor in factors:
            found, ok = _polynomial_candidates(sympy.Poly(factor, x), x, complex_domain)
            candidates += found
            complete = complete and ok
        return candidates, complete
    try:
        roots = sympy.roots(poly, cubics=True, quartics=True)
    except (NotImplementedError, sympy.PolynomialError):
        return [], False
    if sum(roots.values()) != poly.degree():
        return [], False
    return candidates + [((_shorter(r),), []) for r in roots], True


def _in_a_power(poly: Any, x: Any) -> tuple[list[tuple[tuple[Any, ...], list[Any]]], bool] | None:
    """A quadratic in `x^k` (k >= 2, every exponent a multiple of k): with t = x^k the roots
    t of the quadratic, then `x^k = t` by sign cases (real domain)."""
    exponents = [m[0] for m in poly.monoms()]
    k = math.gcd(*exponents)
    if k < 2 or poly.degree() // k > 2:
        return None
    t = sympy.Dummy("t", real=True)
    quadratic = sympy.Poly(sum(c * t ** (m[0] // k) for m, c in poly.terms()), t)
    found, complete = _polynomial_candidates(quadratic, t, False)
    out: list[tuple[tuple[Any, ...], list[Any]]] = []
    for (value,), relations in found:
        for (root,), more in _binomial(sympy.Poly(x**k - value, x), x, False):
            out.append(((root,), [*relations, *more]))
    return out, complete


def _shorter(expr: Any) -> Any:
    """`(-b + sqrt(d))/(2*a)` rather than `-b/(2*a) + sqrt(d)/(2*a)`."""
    joined = sympy.together(expr)
    return joined if joined.count_ops() <= expr.count_ops() else expr


def _isolated(
    expr: Any, problem: _Problem
) -> tuple[list[tuple[tuple[Any, ...], list[Any]]], bool] | None:
    """One even root or `abs` of the unknown, isolated: `sqrt(E) = G` → `E = G^2` with G >= 0;
    `abs(E) = G` → `E = ±G` with G >= 0."""
    (x,) = problem.unknowns
    nodes = [
        n
        for n in sympy.preorder_traversal(expr)
        if x in n.free_symbols
        and (
            isinstance(n, sympy.Abs)
            or (n.is_Pow and n.exp.is_Rational and n.exp.is_positive and n.exp.q % 2 == 0)
        )
    ]
    if len(set(nodes)) != 1:
        return None
    (node,) = set(nodes)
    g = _linear_in(expr, node)
    if g is None:
        return None
    if isinstance(node, sympy.Abs):
        equations = [node.args[0] - g, node.args[0] + g]
    else:
        equations = [node.base**node.exp.p - g**node.exp.q]
    out: list[tuple[tuple[Any, ...], list[Any]]] = []
    complete = True
    for equation in equations:
        found, ok = _parametric_candidates(equation, problem, depth=1)
        complete = complete and ok
        out += [
            (values, [*relations, *_condition(">=", g.subs(x, values[0]))])
            for values, relations in found
        ]
    return out, complete


def _provably_nonzero(expr: Any) -> bool:
    together = sympy.together(expr)
    numerator = sympy.fraction(together)[0]
    return bool(numerator.is_positive or numerator.is_negative or numerator.is_zero is False)


def _solve_parametric(problem: _Problem) -> _Outcome:
    (x,) = problem.unknowns
    (expr,) = problem.exprs
    if _periodic_in(expr, [x], problem.complex_domain):
        try:
            found = sympy.solveset(expr, x, problem.domain)
        except (NotImplementedError, ValueError):
            raise _general_parameters() from None
        return _from_set(found, problem)
    if _identically_zero(expr, x):
        return _everything(problem)
    cases = [expr] if problem.complex_domain else _odd_cases(expr, [x])
    candidates: list[tuple[tuple[Any, ...], list[Any]]] = []
    proven = True
    for case in cases:
        found, complete = _parametric_candidates(case, problem)
        candidates += found
        proven = proven and complete
    if not candidates:
        if proven or _provably_nonzero(expr):
            return _none(problem)
        raise _general_parameters()
    return _candidates(candidates, problem, proven)


def _solve_one(problem: _Problem) -> _Outcome:
    if problem.params:
        return _solve_parametric(problem)
    return _solve_plain(problem)


# --- solve: numeric search (one real equation, one unknown, no parameters) ------------------


class _Unsupported(Exception):
    pass


def _float_pow(base: float, exponent: float) -> float:
    if base < 0 and not float(exponent).is_integer():
        raise ValueError
    return float(base**exponent)


def _float_log(value: float) -> float:
    return math.log(value)


_FLOAT_FUNCTIONS: dict[type, Callable[..., Any]] = {
    sympy.sin: math.sin,
    sympy.cos: math.cos,
    sympy.tan: math.tan,
    sympy.asin: math.asin,
    sympy.acos: math.acos,
    sympy.atan: math.atan,
    sympy.sinh: math.sinh,
    sympy.cosh: math.cosh,
    sympy.tanh: math.tanh,
    sympy.exp: math.exp,
    sympy.log: _float_log,
    sympy.Abs: abs,
    sympy.sign: lambda v: float((v > 0) - (v < 0)),
}
_MP_FUNCTIONS: dict[type, Callable[..., Any]] = {
    sympy.sin: mpmath.sin,
    sympy.cos: mpmath.cos,
    sympy.tan: mpmath.tan,
    sympy.asin: mpmath.asin,
    sympy.acos: mpmath.acos,
    sympy.atan: mpmath.atan,
    sympy.sinh: mpmath.sinh,
    sympy.cosh: mpmath.cosh,
    sympy.tanh: mpmath.tanh,
    sympy.exp: mpmath.exp,
    sympy.log: mpmath.log,
    sympy.Abs: abs,
    sympy.sign: mpmath.sign,
}


def _compile(expr: Any, x: Any, exact: bool) -> Callable[[Any], Any]:
    """A closure evaluating the expression with floats or mpmath numbers (no `eval`).

    With `exact`, every constant is built when the closure runs, at the working precision of
    that moment (a constant built once at 15 digits caps every root at 15 digits).
    """
    functions = _MP_FUNCTIONS if exact else _FLOAT_FUNCTIONS
    if expr == x:
        return lambda t: t
    if expr.is_Rational:
        p, q = int(expr.p), int(expr.q)
        if exact:
            return lambda t: mpmath.mpf(p) / q
        value = p / q
        return lambda t: value
    if expr is sympy.pi or expr is sympy.E:
        if exact:
            return (lambda t: +mpmath.pi) if expr is sympy.pi else (lambda t: +mpmath.e)
        constant = math.pi if expr is sympy.pi else math.e
        return lambda t: constant
    args = [_compile(arg, x, exact) for arg in expr.args]
    if expr.is_Add:
        return lambda t: sum((f(t) for f in args[1:]), args[0](t))
    if expr.is_Mul:
        return lambda t: math.prod((f(t) for f in args[1:]), start=args[0](t))
    if expr.is_Pow:
        base, power = args
        if exact:
            if expr.exp.is_Integer:
                n = int(expr.exp)
                return lambda t: base(t) ** n
            return lambda t: mpmath.power(base(t), power(t))
        return lambda t: _float_pow(base(t), power(t))
    function = functions.get(type(expr))
    if function is None or len(args) != 1:
        raise _Unsupported
    (arg,) = args
    return lambda t: function(arg(t))


def _real_at(f: Callable[[Any], Any], t: Any) -> Any | None:
    try:
        value = f(t)
    except (ValueError, ZeroDivisionError, OverflowError, TypeError):
        return None
    if isinstance(value, (complex, mpmath.mpc)):
        if abs(value.imag) > 1e-12 * (1 + abs(value.real)):
            return None
        value = value.real
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, mpmath.mpf) and not mpmath.isfinite(value):
        return None
    return value


def _samples() -> list[float]:
    """About 4 000 points on [-1000, 1000], denser near 0."""
    count = 4001
    top = math.asinh(1000 / 0.5)
    return [0.5 * math.sinh(-top + 2 * top * i / (count - 1)) for i in range(count)]


def _refine(f: Callable[[Any], Any], low: Any, high: Any, dps: int = 80) -> Any | None:
    """A root inside a sign-change bracket to about dps - 8 digits, or None (a pole)."""
    with mpmath.workdps(dps):
        a, b = mpmath.mpf(low), mpmath.mpf(high)
        fa, fb = _real_at(f, a), _real_at(f, b)
        if fa is None or fb is None or fa * fb > 0:
            return None
        size = 1 + abs(fa) + abs(fb)
        for _ in range(4 * dps):
            mid = (a + b) / 2
            fm = _real_at(f, mid)
            if fm is None:
                return None
            if fm == 0:
                a = b = mid
                break
            if (fm > 0) == (fa > 0):
                a, fa = mid, fm
            else:
                b = mid
            if b - a < mpmath.mpf(10) ** (8 - dps) * (1 + abs(a)):
                break
        root = (a + b) / 2
        value = _real_at(f, root)
        if value is None or abs(value) > mpmath.mpf(10) ** (35 - dps) * size:
            return None
        return root


def _confirmed(f: Callable[[Any], Any], check: Any, x: Any, root: Any) -> Any | None:
    """The guard on every numeric root: a second refinement at 120 digits agrees to 50 digits,
    and the residual in the original SymPy equation at 80 digits is below 1e-60 relative to
    the slope there. Returns the 120-digit root, or None."""
    with mpmath.workdps(120):
        width = mpmath.mpf(10) ** -66 * (1 + abs(root))
        again = _refine(f, root - width, root + width, dps=120)
        if again is None:
            return None
        if abs(again - root) > mpmath.mpf(10) ** -52 * max(abs(root), mpmath.mpf(10) ** -30):
            return None
        h = mpmath.mpf(10) ** -40 * (1 + abs(again))
        up, down = _real_at(f, again + h), _real_at(f, again - h)
        if up is None or down is None:
            return None
        slope = abs(up - down) / (2 * h)
        text = mpmath.nstr(again, 110, strip_zeros=False)
    value = check.xreplace({x: sympy.Float(text, 110)}).evalf(80)
    if not value.is_number or value.has(sympy.nan):
        return None
    if abs(value) > sympy.Float("1e-60") * (
        1 + sympy.Float(str(slope), 30) * (1 + abs(sympy.Float(text, 30)))
    ):
        return None
    return again


_PROBES = tuple(
    sympy.Rational(n, d)
    for d in (1, 2, 3, 4)
    for n in range(-10 * d, 10 * d + 1)
    if math.gcd(n, d) == 1
)


def _exact_probes(problem: _Problem) -> list[Any]:
    """Small rationals (|r| <= 10, denominator <= 4) that solve the equation exactly: a root
    where the function touches 0 without changing sign is missed by bracketing."""
    (x,) = problem.unknowns
    found = []
    for value in _PROBES:
        if not _in_domain(problem, {x: value}):
            continue
        if all(_is_zero(check.xreplace({x: value})) is True for check in problem.checks):
            found.append(value)
    return found


def _numeric_search(problem: _Problem) -> _Outcome | None:
    (x,) = problem.unknowns
    (check,) = problem.checks
    try:
        fast = _compile(check, x, exact=False)
        precise = _compile(check, x, exact=True)
    except _Unsupported:
        return None
    points = _samples()
    values = [_real_at(fast, t) for t in points]
    # Sign changes only (and exact zeros, refined at the point if no bracket holds a root);
    # refined nearest to 0 first, so a cap keeps the roots people look for.
    brackets: list[tuple[float, float, float | None]] = []
    for i in range(1, len(points)):
        if values[i - 1] == 0 and values[i] == 0:
            return None  # zero on a whole stretch: not a list of points
        u, v = values[i - 1], values[i]
        if v == 0:
            brackets.append((points[i - 1], points[min(i + 1, len(points) - 1)], points[i]))
        elif u is not None and v is not None and u != 0 and (u > 0) != (v > 0):
            brackets.append((points[i - 1], points[i], None))
    brackets.sort(key=lambda b: min(abs(b[0]), abs(b[1])))
    roots: list[Any] = []
    truncated = False
    for index, (low, high, zero) in enumerate(brackets):
        if len(roots) == _MAX_NUMERIC_ROOTS:
            truncated = index < len(brackets)
            break
        root = _refine(precise, low, high)
        if root is None and zero is not None:
            root = _refine(precise, zero, zero)
        if root is None or any(abs(root - r) < 1e-40 * (1 + abs(r)) for r in roots):
            continue
        root = _confirmed(precise, check, x, root)
        if root is None:
            continue
        with mpmath.workdps(120):
            text = mpmath.nstr(root, 70, strip_zeros=False)
        if not _in_domain(problem, {x: sympy.Float(text, _WORK + 10)}):
            continue
        roots.append(root)
    for value in _exact_probes(problem):
        root = mpmath.mpf(value.p) / value.q
        if not any(abs(root - r) < 1e-40 * (1 + abs(r)) for r in roots):
            roots.append(root)  # a root where the sign does not change (`x^x = x` at 1)
    if not roots:
        raise MathError(
            "no closed-form solution, and the numeric search on [-1000, 1000] found no root",
            hint="behemath cannot prove there is no solution; check the equation",
        )
    rows = []
    for root in roots:
        with mpmath.workdps(120):
            text = mpmath.nstr(root, 70, strip_zeros=False)
        approx = sympy.Float(text, _WORK + 5)
        guess = Fraction(text).limit_denominator(1000)
        exact = sympy.Rational(guess.numerator, guess.denominator)
        residual = check.subs(x, exact)
        if abs(approx - exact) < _TINY and _is_zero(residual) is True:
            rows.append(_Row((_exact(exact),)))
        else:
            rows.append(_Row((_Value(None, sympy.Float(approx, _WORK), True),)))
    outcome = _Outcome("numeric", _ordered(rows), complete=False)
    note = _NOTE_NUMERIC_NEAREST if truncated else _NOTE_NUMERIC
    if any(op == "!=" for op, _ in problem.constraints):
        note = note.replace("; other", f"; {_NOTE_POLES}; other")
    outcome.notes.append(note)
    return outcome


# --- solve: systems -------------------------------------------------------------------------


def _is_linear(exprs: Sequence[Any], unknowns: Sequence[Any]) -> bool:
    for expr in exprs:
        try:
            if not sympy.Poly(expr, *unknowns).is_linear:
                return False
        except sympy.PolynomialError:
            return False
    return True


def _numerators(exprs: Sequence[Any], unknowns: Sequence[Any]) -> list[Any] | None:
    """Numerators of a polynomial system with rational coefficients, else None."""
    out = []
    for expr in exprs:
        numerator, denominator = sympy.fraction(sympy.together(expr))
        try:
            poly = sympy.Poly(numerator, *unknowns)
            sympy.Poly(denominator, *unknowns)
        except sympy.PolynomialError:
            return None
        if not (poly.domain.is_ZZ or poly.domain.is_QQ):
            return None
        out.append(numerator)
    return out


def _eliminant(polys: Sequence[Any], unknowns: Sequence[Any], last: Any) -> Any:
    order = [u for u in unknowns if u != last] + [last]
    basis = sympy.groebner(polys, *order, order="lex")
    tail = basis.exprs[-1]
    if tail.free_symbols != {last}:
        raise _no_simple_description()
    return sympy.Poly(tail, last)


def _nonnegative_base(term: Any) -> Any | None:
    """For a term that is >= 0 for every real value (`B^2`, `abs(B)`, `sqrt(B)`): B."""
    if isinstance(term, sympy.Abs):
        return term.args[0]
    if term.is_Pow:
        exponent = term.exp
        if isinstance(term.base, sympy.Abs) and exponent.is_positive:
            return term.base.args[0]
        if exponent.is_Integer and exponent.is_positive and exponent % 2 == 0:
            return term.base
        if exponent.is_Rational and exponent.is_positive and exponent.q % 2 == 0:
            return term.base
    return None


def _sum_of_squares(expr: Any, unknowns: Sequence[Any]) -> list[Any] | None:
    """`B1^2 + c*abs(B2) + ... + k = 0` (all coefficients of one sign): with k of the same sign
    as the terms there is no real solution (returned as [1]); with k = 0 each B is 0."""
    wanted = set(unknowns)
    sign = 0
    constant: Any = sympy.Integer(0)
    bases: list[Any] = []
    parameter_terms = False  # terms like a^2: > 0 for generic parameter values
    for term in sympy.Add.make_args(expr):
        if not term.free_symbols & wanted and not term.free_symbols:
            if not term.is_real:
                return None
            constant += term
            continue
        coefficient, rest = term.as_coeff_Mul()
        base = _nonnegative_base(rest)
        if base is None or not coefficient.is_nonzero:
            return None
        here = 1 if coefficient.is_positive else -1
        if sign and here != sign:
            return None
        sign = here
        if base.free_symbols & wanted:
            bases.append(base)
        else:
            parameter_terms = True
    if not bases:
        return None
    if constant * sign > 0 or (parameter_terms and constant * sign >= 0):
        return [sympy.Integer(1)]
    if parameter_terms or (len(bases) < 2 and constant == 0):
        return None
    if constant != 0:
        return None
    return bases


def _split_cases(exprs: Sequence[Any], unknowns: Sequence[Any]) -> list[list[Any]] | None:
    """A product equal to zero is a union over its factors: every combination of factors.
    None when no equation splits, or there would be too many cases."""
    wanted = set(unknowns)
    options: list[list[Any]] = []
    for expr in exprs:
        numerator = sympy.fraction(sympy.together(expr))[0]
        try:
            factors = [f for f, _ in sympy.factor_list(numerator)[1] if f.free_symbols & wanted]
        except (sympy.PolynomialError, NotImplementedError):
            factors = []
        options.append(factors or [numerator])
    count = math.prod(len(o) for o in options)
    if count == 1 or count > _MAX_CASES:
        return None
    return [list(dict.fromkeys(choice)) for choice in itertools.product(*options)]


def _vanishes(exprs: Sequence[Any], row: _Row, problem: _Problem) -> bool:
    """Every equation of a case is identically zero on a row (the row lies in its component)."""
    mapping = {}
    for u, v in zip(problem.unknowns, row.values, strict=True):
        mapping[u] = v.exact if v.exact is not None else v.approx
    for expr in exprs:
        value = expr.subs(mapping, simultaneous=True)
        if value.free_symbols:
            if sympy.simplify(value) != 0:
                return False
        else:
            approx = sympy.N(value, _WORK)
            if approx.has(sympy.nan) or abs(approx) > _TINY:
                return False
    return True


def _positive_dimensional() -> MathError:
    return MathError(
        "no solution found, and behemath cannot prove there is none",
        hint="the system has infinitely many complex solutions and behemath cannot list the real "
        "ones; give more equations, or write a sum of squares as separate equations",
    )


def _polynomial_system(polys: list[Any], problem: _Problem) -> tuple[list[_Row], bool]:
    """Zero-dimensional elimination: per-unknown eliminants, every tuple verified.

    A Gröbner basis {1} proves there is no solution; so does an unknown with no root.
    """
    unknowns = problem.unknowns
    basis = sympy.groebner(polys, *unknowns, order="lex")
    if list(basis.exprs) == [1]:
        return [], True
    if not basis.is_zero_dimensional:
        if not problem.complex_domain and any(
            sympy.Poly(p, *unknowns).total_degree() > 2 for p in polys
        ):
            raise _positive_dimensional()  # SymPy's `solve` can run for minutes here
        return _sympy_system(polys, problem, positive_dimensional=True)
    choices = []
    for u in unknowns:
        values = _polynomial_values(_eliminant(polys, unknowns, u), problem.complex_domain)
        if not values:
            return [], True
        choices.append(values)
    if math.prod(len(c) for c in choices) > _MAX_TUPLES:
        raise LimitExceeded(
            "the system has too many candidate solutions",
            hint=f"the limit is {_MAX_TUPLES}; solve a smaller system",
        )
    rows = [_Row(combo) for combo in itertools.product(*choices) if _holds(combo, problem)]
    return rows, True


def _sympy_system(
    exprs: Sequence[Any], problem: _Problem, positive_dimensional: bool = False
) -> tuple[list[_Row], bool]:
    """SymPy's `solve`; its answer is complete only when the system is zero-dimensional
    and it found something."""
    unknowns = list(problem.unknowns)
    try:
        found = sympy.solve(list(exprs), unknowns, dict=True)
    except (NotImplementedError, sympy.PolynomialError):
        raise _NoClosedForm() from None
    if any(_periodic_in(expr, unknowns, problem.complex_domain) for expr in exprs):
        # `solve` lists principal values only; reporting them as the solutions would be wrong.
        raise MathError(
            "this system has infinitely many solutions in families behemath cannot list",
            hint="solve the periodic equation on its own to get every solution family",
        )
    candidates = []
    for row in found:
        candidates += _unpack(tuple(row.get(u, u) for u in unknowns))
    rows, unverified = _verified_rows(candidates, problem)
    return rows, bool(found) and not unverified and not positive_dimensional


def _solve_case(exprs: Sequence[Any], problem: _Problem) -> tuple[list[_Row], bool]:
    """One case of the system: its verified rows and whether they are all its solutions."""
    unknowns = list(problem.unknowns)
    wanted = set(unknowns)
    if any(not e.free_symbols and sympy.simplify(e) != 0 for e in exprs):
        return [], True  # a factor that is a nonzero number: this case has no solution
    exprs = [e for e in exprs if e.free_symbols & wanted]
    if _is_linear(exprs, unknowns):
        found = sympy.linsolve(list(exprs), unknowns)
        if found == sympy.S.EmptySet:
            return [], True
        (row,) = list(found)
        rows, unverified = _verified_rows([(tuple(row), [])], problem)
        return rows, not unverified
    if len(exprs) == 1:
        single = _one_polynomial(exprs[0], problem)
        if single is not None:
            return single
    if not problem.params:
        polys = _numerators(exprs, unknowns)
        if polys is not None:
            return _polynomial_system(polys, problem)
    return _sympy_system(exprs, problem)


def _one_polynomial(expr: Any, problem: _Problem) -> tuple[list[_Row], bool] | None:
    """One equation in several unknowns, polynomial in one of them with closed-form roots:
    that unknown in terms of the others (free), every root listed, so the rows are complete."""
    numerator = sympy.fraction(sympy.together(expr))[0]
    for u in problem.unknowns:
        try:
            poly = sympy.Poly(numerator, u)
        except sympy.PolynomialError:
            continue
        if poly.degree() < 1 or any(c.has(u) for c in poly.coeffs()):
            continue
        found, complete = _polynomial_candidates(poly, u, problem.complex_domain)
        if not complete:
            continue
        candidates = [
            (tuple(values[0] if w == u else w for w in problem.unknowns), relations)
            for values, relations in found
        ]
        rows, unverified = _verified_rows(candidates, problem)
        return rows, not unverified
    return None


def _free_count(row: _Row, problem: _Problem) -> int:
    wanted = set(problem.unknowns)
    return len(
        {s for v in row.values if v.exact is not None for s in v.exact.free_symbols & wanted}
    )


def _solve_system(problem: _Problem) -> _Outcome:
    exprs = list(problem.exprs)
    unknowns = list(problem.unknowns)
    if not problem.complex_domain:
        reduced: list[Any] = []
        for expr in exprs:
            bases = _sum_of_squares(expr, unknowns)
            if bases == [1]:
                return _none(problem)  # a sum of squares plus a positive number
            reduced += bases if bases is not None else [expr]
        exprs = reduced
    if _is_linear(exprs, unknowns):
        rows, complete = _solve_case(exprs, problem)
        cases = [exprs]
        results = [(exprs, rows, complete)]
    else:
        cases = _split_cases(exprs, unknowns) or [exprs]
        results = []
        for case in cases:
            try:
                rows, complete = _solve_case(case, problem)
            except MathError:
                if len(cases) == 1:
                    raise
                rows, complete = [], False
            results.append((case, rows, complete))
    complete = all(ok for _, _, ok in results)
    tagged = [(row, case, ok) for case, rows, ok in results for row in rows]
    tagged.sort(key=lambda item: -_free_count(item[0], problem))
    kept: list[tuple[_Row, list[Any], bool]] = []
    for row, case, ok in tagged:
        if any(_same_row(row, k) for k, _, _ in kept):
            continue
        if any(
            other is not case and other_ok and _vanishes(other, row, problem)
            for _, other, other_ok in kept
        ):
            continue  # inside a larger component already listed
        kept.append((row, case, ok))
    rows = _ordered([row for row, _, _ in kept])
    if not rows:
        if complete:
            return _none(problem)
        try:
            polys: Any = [sympy.Poly(sympy.together(e), *unknowns) for e in problem.exprs]
        except sympy.PolynomialError:
            polys = None
        raise MathError(
            "no solution found, and behemath cannot prove there is none",
            hint=(
                "the system has infinitely many complex solutions and behemath cannot list the "
                "real ones; give more equations, or write a sum of squares as separate equations"
                if polys is not None
                else "this system is not polynomial; try isolating an unknown"
            ),
        )
    outcome = _rows_outcome(rows, problem)
    if not complete:
        outcome.incomplete(_NOTE_COMPONENTS)
    return outcome


# --- solve: special parameter values ---------------------------------------------------------
#
# A parametric answer must not be silently wrong at a parameter value its conditions allow
# (`(a-1)*x = a^2-1` is `x = a + 1`, but every x at a = 1). After the generic rows are found,
# candidate special values are collected (values where the equation holds at several unknown
# values at once; roots of coefficients, denominators and linear-system minors; condition
# boundaries; values where rows coincide or an exponent or base degenerates); at each the
# equation is solved again without the parameter. Where that answer differs from the rows, the
# rows get the condition excluding the value and the answer becomes a special case.

_MAX_SPECIAL = 12
_MAX_ROOTS = 6
_X_SAMPLES = tuple(
    sympy.Rational(v) for v in ("1/3", "7/5", "3/5", "13/4", "1/7", "-1/3", "-7/5", "-13/4", "-3/5")
)
_GENERIC = tuple(sympy.Rational(v) for v in ("2/7", "-5/3", "11/4", "3/11", "-9/2"))
_EPSILON = sympy.Float("1e-9", _WORK)
_WINDOW = 10  # families are compared by their members in [-10, 10]


def _param_roots(expr: Any, p: Any) -> list[Any]:
    """The real roots in `p` of an expression in `p` alone (a few, exact), else []."""
    if expr.free_symbols != {p} or expr.count_ops() > _MAX_SET_OPS or _has_periodic(expr):
        return []
    numerator = sympy.fraction(sympy.together(expr))[0]
    try:
        found = sympy.solveset(numerator, p, sympy.S.Reals)
    except (NotImplementedError, ValueError, TypeError):
        return []
    if not isinstance(found, sympy.FiniteSet) or len(found) > _MAX_ROOTS:
        return []
    return [r for r in found if r.is_real and not r.has(sympy.I)]


def _when_text(assign: dict[Any, Any]) -> str:
    return " and ".join(f"{p} = {printer.text(v)}" for p, v in sorted(assign.items(), key=str))


def _exclusion(assign: dict[Any, Any]) -> Any:
    parts = [sympy.Ne(p, v) for p, v in sorted(assign.items(), key=str)]
    return parts[0] if len(parts) == 1 else sympy.Or(*parts)


def _completed(
    assign: dict[Any, Any], params: Sequence[Any], extra: dict[Any, Any]
) -> dict[Any, Any]:
    """A full numeric assignment: the candidate, with the other parameters at `extra`."""
    full = {p: v for p, v in extra.items() if p not in assign}
    for p, v in assign.items():
        full[p] = sympy.sympify(v).xreplace(full)
    return full


def _generic_points(free: Sequence[Any]) -> list[dict[Any, Any]]:
    if not free:
        return [{}]
    return [{p: _GENERIC[(i + k) % len(_GENERIC)] for k, p in enumerate(free)} for i in range(3)]


def _vanishes_at(problem: _Problem, point: dict[Any, Any]) -> bool:
    """Every equation is zero at a numeric point, inside the domain as written."""
    try:
        if not _in_domain(problem, point):
            return False
        for check in problem.checks:
            value = check.xreplace(point)
            if value.free_symbols or value.has(sympy.zoo, sympy.nan):
                return False
            if _is_zero(value) is False:
                return False
    except (TypeError, ValueError):
        return False
    return True


def _identity_values(problem: _Problem) -> list[dict[Any, Any]]:
    """Parameter values at which one equation holds for at least three sample values of the
    unknown (an identity, or an interval of solutions)."""
    if len(problem.exprs) != 1 or len(problem.unknowns) != 1:
        return []
    (x,) = problem.unknowns
    (check,) = problem.checks
    params = list(problem.params)
    out: list[dict[Any, Any]] = []

    def count(assign: dict[Any, Any]) -> int:
        free = [p for p in params if p not in assign]
        total = 0
        for xv in _X_SAMPLES:
            point = {**_completed(assign, params, _generic_points(free)[0]), x: xv}
            total += _vanishes_at(problem, point)
        return total

    if len(params) == 1:
        (p,) = params
        for xv in _X_SAMPLES[:4] + _X_SAMPLES[5:7]:
            for root in _param_roots(check.xreplace({x: xv}), p):
                assign = {p: root}
                if assign not in out and count(assign) >= 3:
                    out.append(assign)
        return out
    points = _X_SAMPLES[: len(params) + 2]
    system = [check.xreplace({x: xv}) for xv in points]
    if any(not e.is_polynomial(*params) for e in system):
        return []
    if sum(e.count_ops() for e in system) > 4 * _MAX_SET_OPS:
        return []
    try:
        found = sympy.solve(system, params, dict=True)
    except (NotImplementedError, sympy.PolynomialError, ValueError):
        return []
    for solution in found[:_MAX_ROOTS]:
        if solution and not any(v.has(sympy.I) for v in solution.values()) and count(solution) >= 3:
            out.append(dict(solution))
    return out


def _relation_values(expr: Any, params: Sequence[Any]) -> list[dict[Any, Any]]:
    """Where an expression in the parameters vanishes: roots in one parameter, or (several
    parameters) the first parameter solved in terms of the others."""
    symbols = sorted(expr.free_symbols & set(params), key=str)
    if not symbols or expr.free_symbols - set(params):
        return []
    if len(symbols) == 1:
        return [{symbols[0]: r} for r in _param_roots(expr, symbols[0])]
    out = []
    for factor, _ in sympy.factor_list(sympy.fraction(sympy.together(expr))[0])[1]:
        p = sorted(factor.free_symbols, key=str)[0]
        if len(factor.free_symbols) == 1:
            out += [{p: r} for r in _param_roots(factor, p)]
            continue
        try:
            poly = sympy.Poly(factor, p)
        except sympy.PolynomialError:
            continue
        if poly.degree() != 1:
            continue
        value = sympy.cancel(-poly.coeff_monomial(1) / poly.coeff_monomial(p))
        out.append({p: value})
    return out


def _minor_values(problem: _Problem) -> list[dict[Any, Any]]:
    """A linear system: where a maximal minor of the coefficient or augmented matrix vanishes
    (the rank drops: a line of solutions, or no solution, or one where there was none)."""
    unknowns = list(problem.unknowns)
    if not _is_linear(problem.exprs, unknowns):
        return []
    try:
        matrix, rhs = sympy.linear_eq_to_matrix(list(problem.exprs), unknowns)
    except (ValueError, TypeError):
        return []
    out: list[dict[Any, Any]] = []
    for m in (matrix, matrix.row_join(rhs)):
        size = min(m.rows, m.cols)
        row_sets = list(itertools.combinations(range(m.rows), size))
        col_sets = list(itertools.combinations(range(m.cols), size))
        if len(row_sets) * len(col_sets) > 40:
            continue
        for rows in row_sets:
            for cols in col_sets:
                det = sympy.factor(m.extract(list(rows), list(cols)).det())
                if det.free_symbols:
                    out += _relation_values(det, problem.params)
    return out


def _generators(expr: Any, unknowns: set[Any]) -> list[Any] | None:
    try:
        gens = sympy.Poly(expr).gens
    except (sympy.PolynomialError, sympy.GeneratorsNeeded):
        return None
    return [g for g in gens if g.free_symbols & unknowns]


def _coefficient_values(problem: _Problem) -> list[dict[Any, Any]]:
    """Roots of the coefficients of each equation in its unknown parts, of its denominators,
    and of parameter-only domain conditions."""
    wanted = set(problem.unknowns)
    out: list[dict[Any, Any]] = []
    for expr in problem.exprs:
        numerator, denominator = sympy.fraction(sympy.together(expr))
        gens = _generators(numerator, wanted)
        if gens:
            try:
                coefficients = sympy.Poly(numerator, *gens).coeffs()
            except sympy.PolynomialError:
                coefficients = []
            for c in coefficients:
                out += _relation_values(c, problem.params)
        if denominator.free_symbols and not denominator.free_symbols & wanted:
            out += _relation_values(denominator, problem.params)
        for node in sympy.preorder_traversal(expr):
            argument = None
            if node.is_Pow and node.exp.free_symbols - wanted and node.base.free_symbols & wanted:
                out += _relation_values(node.exp, problem.params)  # x^a at a = 0
            elif node.is_Pow and node.exp.free_symbols & wanted and node.base.free_symbols:
                if not node.base.free_symbols & wanted:  # a^x at a = 0, 1
                    out += _relation_values(node.base, problem.params)
                    out += _relation_values(node.base - 1, problem.params)
                argument = node.exp
            elif isinstance(node, sympy.exp):
                argument = node.args[0]
            if argument is not None and argument.free_symbols & wanted:
                try:
                    for c in sympy.Poly(argument, *problem.unknowns).coeffs():
                        out += _relation_values(c, problem.params)
                except sympy.PolynomialError:
                    pass
    for _, expr in problem.constraints:
        if not expr.free_symbols & wanted:
            out += _relation_values(expr, problem.params)
    return out


def _exact_boundaries(relations: Sequence[Any], params: Sequence[Any]) -> list[dict[Any, Any]]:
    out: list[dict[Any, Any]] = []
    for relation in relations:
        parts = list(relation.atoms(sympy.core.relational.Relational))
        if isinstance(relation, sympy.core.relational.Relational):
            parts = [relation]
        for part in parts:
            if len(part.free_symbols) == 1 and part.free_symbols <= set(params):
                (p,) = part.free_symbols
                out += [{p: r} for r in _param_roots(part.lhs - part.rhs, p)]
    return out


def _coincidences(outcome: _Outcome, problem: _Problem) -> list[dict[Any, Any]]:
    if len(problem.unknowns) != 1 or len(problem.params) != 1 or len(outcome.rows) > 6:
        return []
    (p,) = problem.params
    out: list[dict[Any, Any]] = []
    values = [r.values[0].exact for r in outcome.rows if r.values[0].exact is not None]
    for u, v in itertools.combinations(values, 2):
        out += [{p: r} for r in _param_roots(u - v, p)]
    return out


def _special_candidates(problem: _Problem, outcome: _Outcome) -> list[dict[Any, Any]]:
    relations = [r for row in outcome.rows for r in row.relations] + list(outcome.relations)
    found = [
        *_identity_values(problem),
        *_minor_values(problem),
        *_coefficient_values(problem),
        *_coincidences(outcome, problem),
        *_exact_boundaries(relations, problem.params),
    ]
    out: list[dict[Any, Any]] = []
    texts: set[str] = set()
    for assign in found:
        if any(v.has(sympy.I, sympy.oo, -sympy.oo, sympy.zoo, sympy.nan) for v in assign.values()):
            continue
        text = _when_text(assign)
        if text not in texts:
            texts.add(text)
            out.append(assign)
    return out[:_MAX_SPECIAL]


def _substituted(problem: _Problem, assign: dict[Any, Any]) -> _Problem | None:
    """The problem at parameter values; None when the equations are undefined there."""
    exprs = []
    for expr in problem.exprs:
        value = expr.subs(assign, simultaneous=True)
        if value.has(sympy.zoo, sympy.nan):
            return None
        exprs.append(value)
    constraints = []
    for op, expr in problem.constraints:
        value = expr.subs(assign, simultaneous=True)
        if value.has(sympy.zoo, sympy.nan):
            return None
        if not value.free_symbols:
            if not _numeric_ok(op, value, problem.complex_domain):
                return None
            continue
        constraints.append((op, value))
    present = set().union(
        *(e.free_symbols for e in exprs), *(e.free_symbols for _, e in constraints)
    )
    return _Problem(
        tuple(exprs),
        problem.unknowns,
        tuple(p for p in problem.params if p in present and p not in assign),
        problem.complex_domain,
        problem.taken,
        tuple(constraints),
    )


def _plain_outcome(problem: _Problem | None) -> _Outcome:
    """Solve a problem again (no numeric search, no special-value analysis)."""
    if problem is None:
        return _Outcome("none")
    wanted = set(problem.unknowns)
    if not any(e.free_symbols & wanted for e in problem.exprs):
        for expr in problem.exprs:
            zero = sympy.simplify(expr).is_zero
            if zero is None:
                raise _general_parameters()
            if not zero:
                return _Outcome("none")
        if len(problem.unknowns) == 1:
            return _everything(problem)
        if any(e.free_symbols & wanted for _, e in problem.constraints):
            raise _no_simple_description()
        return _Outcome("all")
    if len(problem.exprs) == 1 and len(problem.unknowns) == 1:
        return _solve_one(problem)
    return _solve_system(problem)


def _number_key(value: Any) -> tuple[str, str]:
    approx = sympy.N(value, 30)
    re, im = approx.as_real_imag()

    def key(part: Any) -> str:
        return "0" if abs(part) < 1e-25 else mpmath.nstr(mpmath.mpf(str(part)), 18)

    return key(re), key(im)


def _answer_at(outcome: _Outcome, problem: _Problem, assign: dict[Any, Any]) -> Any:
    """The answer at numeric parameter values, as a comparable value."""
    wanted = set(problem.unknowns)
    if not all(_satisfied(r, assign) for r in outcome.relations):
        return ("points", frozenset(), frozenset())
    if outcome.kind == "none":
        return ("points", frozenset(), frozenset())
    if outcome.kind == "all":
        return ("all",)
    if outcome.kind == "set":
        return ("set", str(outcome.set_value.xreplace(assign)))
    points: set[Any] = set()
    components: set[Any] = set()
    for row in outcome.rows:
        if not all(_satisfied(r, assign) for r in row.relations):
            continue
        values = []
        for value in row.values:
            expr = value.exact if value.exact is not None else value.approx
            values.append(expr.xreplace(assign))
        if any(v.has(sympy.zoo, sympy.nan) for v in values):
            continue
        if any(v.free_symbols & wanted for v in values):
            components.add(tuple(printer.text(sympy.simplify(v)) for v in values))
            continue
        if any(v.free_symbols for v in values):
            return None
        if not problem.complex_domain and any(_is_real_number(v) is False for v in values):
            continue
        points.add(tuple(_number_key(v) for v in values))
    if outcome.kind == "family" and outcome.family_symbol is not None:
        for family in outcome.family_exprs:
            expr = family.xreplace(assign)
            if expr.free_symbols - {outcome.family_symbol}:
                return None
            for k in range(-40, 41):
                value = expr.xreplace({outcome.family_symbol: k})
                approx = sympy.N(value, 30)
                if approx.is_real and not approx.has(sympy.nan) and abs(approx) < _WINDOW:
                    points.add((_number_key(value),))
    return ("points", frozenset(points), frozenset(components))


def _special_at(
    problem: _Problem, outcome: _Outcome, assign: dict[Any, Any], depth: int = 0
) -> tuple[str, _Outcome | None, _Problem | None]:
    """("special", answer, problem), ("same", …) or ("undetermined", …) at one candidate."""
    sub = _substituted(problem, assign)
    free = list(sub.params) if sub is not None else []
    differs = False
    try:
        for extra in _generic_points(free):
            full = _completed(assign, problem.params, extra)
            generic = _answer_at(outcome, problem, full)
            here = _substituted(problem, full)
            resolved = _plain_outcome(here)
            answer = _answer_at(resolved, here or problem, {})
            if generic is None or answer is None:
                return "undetermined", None, None
            if generic != answer:
                differs = True
                break
        if not differs and not free and len(assign) == 1:
            # an isolated value the rows exclude (`a != 1`): the answer there is stated too
            ((p, v),) = assign.items()
            if v.is_number and _answer_at(outcome, problem, {p: v}) == (
                "points",
                frozenset(),
                frozenset(),
            ):
                sides = [
                    _answer_at(outcome, problem, {p: _approx(v, _WORK) + s})
                    for s in (_EPSILON, -_EPSILON)
                ]
                empty: tuple[Any, ...] = ("points", frozenset(), frozenset())
                differs = all(side is not None and side != empty for side in sides)
        if not differs:
            return "same", None, None
        result = _plain_outcome(sub)
        if sub is not None and sub.params:
            if depth == 0:
                result = _special_values(sub, result, depth + 1)
            _parameter_note(result, analysed=depth == 0)
    except MathError:
        return "undetermined", None, None
    return "special", result, sub


def _with_exclusion(relations: Sequence[Any], assign: dict[Any, Any]) -> list[Any] | None:
    """Relations plus the exclusion of a special value; None when they already exclude it."""
    for relation in relations:
        try:
            value = relation.subs(assign, simultaneous=True)
        except TypeError:
            continue
        if value is sympy.false:
            return None
    exclusion = _exclusion(assign)
    if len(assign) == 1:
        return _normalized([*relations, exclusion])
    return [*relations, exclusion]


def _excluded(outcome: _Outcome, assign: dict[Any, Any]) -> None:
    """Every row (and the outcome's own conditions) gets the condition excluding a value."""
    rows = []
    for row in outcome.rows:
        relations = _with_exclusion(row.relations, assign)
        if relations is None:
            rows.append(row)
        elif any(r is sympy.false for r in relations):
            continue
        else:
            rows.append(
                _Row(row.values, tuple(_relation_text(r) for r in relations), tuple(relations))
            )
    outcome.rows = rows
    if outcome.kind in ("family", "all"):
        relations = _with_exclusion(outcome.relations, assign)
        if relations is not None:
            outcome.relations = relations
            outcome.conditions = [_relation_text(r) for r in relations]


def _special_values(problem: _Problem, outcome: _Outcome, depth: int = 0) -> _Outcome:
    """The special parameter values of a parametric answer, found and stated (see above)."""
    undetermined: list[str] = []
    found: list[tuple[dict[Any, Any], _Outcome, _Problem]] = []
    for assign in _special_candidates(problem, outcome):
        verdict, result, sub = _special_at(problem, outcome, assign, depth)
        if verdict == "undetermined":
            undetermined.append(_when_text(assign))
        elif verdict == "special" and result is not None and sub is not None:
            found.append((assign, result, sub))
    for assign, _, _ in found:
        _excluded(outcome, assign)
    for assign, result, _ in found:  # `a = 0` gives way to `a = 0 and b = 0`
        for other, _, _ in found:
            if other is not assign and set(assign.items()) < set(other.items()):
                _excluded(result, {k: v for k, v in other.items() if k not in assign})
    found.sort(key=lambda item: _when_text(item[0]))
    outcome.special_cases = [(_when_text(a), r, s) for a, r, s in found]
    if undetermined:
        outcome.incomplete(
            "the solutions at " + "; ".join(undetermined) + " could not be determined"
        )
    return outcome


_NOTE_ROWS = "at each parameter value the solutions are the rows whose conditions hold"
_NOTE_FAMILIES = (
    "at each parameter value meeting the conditions the solutions are the families and rows listed"
)
_NOTE_NO_SOLUTION = "no solution at any parameter value"
_NOTE_SPECIAL = "except at the parameter values in special_cases, solved there"
_NOTE_NO_SPECIAL = (
    "no special parameter value found (checked: roots of coefficients and denominators, "
    "condition boundaries, values where the equation degenerates)"
)


def _parameter_note(outcome: _Outcome, analysed: bool = True) -> None:
    """The accurate note of a parametric answer."""
    if outcome.kind == "none":
        lead = _NOTE_NO_SOLUTION
    elif outcome.kind == "family":
        lead = _NOTE_FAMILIES
    elif outcome.kind in ("finite", "parametric"):
        lead = _NOTE_ROWS
    else:
        lead = "the answer holds where its conditions hold" if outcome.conditions else ""
    tail = ""
    if analysed:
        tail = _NOTE_SPECIAL if outcome.special_cases else _NOTE_NO_SPECIAL
    note = (
        ", ".join(part for part in (lead, tail) if part)
        if outcome.special_cases
        else "; ".join(part for part in (lead, tail) if part)
    )
    if note:
        outcome.notes.insert(0, note)


# --- solve: documents ------------------------------------------------------------------------


def _carrier_pair(value: _Value) -> dict[str, dict[str, str]] | None:
    re, im = value.approx.as_real_imag()
    if value.exact is not None:
        exact_re, exact_im = value.exact.as_real_imag()
        re = exact_re if exact_re.is_Rational else re
        im = exact_im if exact_im.is_Rational else im
    re_carrier, im_carrier = printer.number(re), printer.number(im)
    if re_carrier is None or im_carrier is None:
        return None
    return {"re": _clean(re_carrier), "im": _clean(im_carrier)}


_TIDY_OPS = (12, 150)  # cells this long are worth tidying, and still cheap to factor


def _tidy(expr: Any) -> Any:
    """A shorter equal form of a long cell (`(1 - s)*s*(-s - 1)/a` as `s*(s^2 - 1)/a` and
    the like): `factor(expand(...))` when it is shorter, which is an identity of
    expressions, so the verified value is unchanged."""
    ops = expr.count_ops()
    if not (expr.free_symbols and _TIDY_OPS[0] < ops < _TIDY_OPS[1]):
        return expr
    try:
        candidate = sympy.factor(sympy.expand(expr))
    except (sympy.PolynomialError, NotImplementedError, ValueError):
        return expr
    if len(printer.text(candidate)) < len(printer.text(expr)):
        return candidate
    return expr


def _cell(value: _Value, conditions: tuple[str, ...]) -> dict[str, Any]:
    closed = value.exact is not None and not (value.real and value.exact.has(sympy.I))
    note = None
    if closed:
        shown = _tidy(value.exact)
        out: dict[str, Any] = {
            "expression": printer.text(shown),
            "latex": printer.latex(shown),
        }
    else:
        out = {"expression": None, "latex": None}
        note = "not expressed in closed form"
        if value.defining is not None:
            note += f"; a root of {value.defining} = 0"
    if value.approx is not None:
        if value.real:
            carrier = printer.number(value.exact) if closed else None
            out["number"] = _clean(carrier or printer.number(value.approx) or {"approx": "0"})
        else:
            pair = _carrier_pair(value)
            if pair is not None:
                out["complex"] = pair
    if closed:
        outside = printer.outside_grammar(value.exact)
        if outside:
            out["outside_grammar"] = outside
    if note is not None:
        out["note"] = note
    if conditions:
        out["conditions"] = list(conditions)
    return out


def _carrier_text(carrier: dict[str, str]) -> str:
    if "approx" in carrier:
        return carrier["approx"]
    return carrier["num"] if carrier["den"] == "1" else f"{carrier['num']}/{carrier['den']}"


def _shown(name: str, cell: dict[str, Any]) -> str:
    """`x = 2`, or `x ≈ 1.16…` for a root without a closed form."""
    if cell["expression"] is not None:
        text = f"{name} = {cell['expression']}"
    elif "number" in cell:
        text = f"{name} ≈ {cell['number']['approx']}"
    else:
        part = cell["complex"]
        text = f"{name} ≈ {_carrier_text(part['re'])} + ({_carrier_text(part['im'])})*i"
    if cell.get("conditions"):
        text += " (" + ", ".join(cell["conditions"]) + ")"
    return text


def _summary(doc: dict[str, Any], complex_domain: bool) -> str:
    kind = doc["kind"]
    names = doc["symbols"]
    if kind == "none":
        return "no solution"
    if kind == "all":
        return "every complex number" if complex_domain else "every real number"
    if kind == "set":
        return str(doc["description"])
    rows = ["; ".join(_shown(name, row[name]) for name in names) for row in doc["solutions"]]
    if kind == "family":
        lead = names[0] if names else "x"
        rows += [f"{lead} = {f}" for f in doc["families"]]
        return "; ".join(rows) + f", {doc['parameter']} an integer"
    return "; ".join(rows)


def _row_has_odd_roots(outcome: _Outcome) -> bool:
    return any(
        v.exact is not None and any(_odd_root(n) for n in sympy.preorder_traversal(v.exact))
        for row in outcome.rows
        for v in row.values
    )


def _document(outcome: _Outcome, problem: _Problem, names: list[str]) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "kind": outcome.kind,
        "symbols": names,
        "solutions": [
            {n: _cell(v, row.conditions) for n, v in zip(names, row.values, strict=True)}
            for row in outcome.rows
        ],
    }
    if outcome.kind == "family":
        doc["parameter"] = outcome.parameter
        doc["families"] = outcome.families
    if outcome.kind == "set":
        doc |= _set_payload(outcome.set_value, names[0])
    if outcome.kind == "parametric":
        wanted = set(problem.unknowns)
        free = {
            str(s)
            for row in outcome.rows
            for v in row.values
            if v.exact is not None
            for s in v.exact.free_symbols & wanted
        }
        if free:
            doc["free"] = sorted(free)
    if outcome.conditions:
        doc["conditions"] = outcome.conditions
    if outcome.special_cases:
        cases = []
        for when, result, sub in outcome.special_cases:
            cases.append({"when": when, "result": _document(result, sub, names)})
        doc["special_cases"] = cases
    if outcome.complete is False:
        doc["complete"] = False
    notes = [*problem.notes, *outcome.notes]
    if not problem.complex_domain and _row_has_odd_roots(outcome):
        notes.append(_NOTE_ODD_ROOTS)
    notes = list(dict.fromkeys(notes))
    if notes:
        doc["note"] = "; ".join(notes)
    return doc


# --- solve: entry ----------------------------------------------------------------------------


def _decide_constant(exprs: Sequence[Any]) -> _Outcome:
    """Equations without any symbol: every one holds (`all`) or one fails (`none`)."""
    for expr in exprs:
        zero = sympy.simplify(expr).is_zero
        if zero is None:
            raise MathError(
                "cannot decide whether the equation holds",
                hint="simplify the two sides and compare them",
            )
        if not zero:
            return _Outcome("none")
    return _Outcome("all")


def _unknowns(
    args: Mapping[str, Any], ctx: _Context, occurring: list[str], count: int
) -> list[Any]:
    wanted = [str(n) for n in args.get("for") or []]
    if not wanted:
        if len(occurring) > count:
            raise InvalidInput(
                "name the unknowns in `for`",
                hint="the free symbols are: " + ", ".join(occurring),
            )
        return [ctx.symbols.get(name) for name in occurring]
    unknowns: list[Any] = []
    for text in wanted:
        symbol = ctx.name(text, "for")
        if str(symbol) not in occurring:
            raise InvalidInput(
                f"`{symbol}` does not occur in the equations",
                hint="the symbols in the equations are: " + (", ".join(occurring) or "none"),
            )
        if symbol in unknowns:
            raise InvalidInput(f"`{symbol}` is named twice in `for`", hint="name each unknown once")
        unknowns.append(symbol)
    return unknowns


def _refuse_negative_bases(problem: _Problem) -> None:
    """`(-1)^x`: a negative number to a power with the unknown is real only at some rational
    exponents (a dense set with no plain description); refused rather than half answered."""
    wanted = set(problem.unknowns)
    for expr in problem.exprs:
        for node in sympy.preorder_traversal(expr):
            if (
                node.is_Pow
                and node.base.is_number
                and node.base.is_negative
                and node.exp.free_symbols & wanted
            ):
                raise MathError(
                    "a negative number to the power of the unknown is real only at some "
                    "rational exponents",
                    hint="write the power with a positive base, or solve in the complex domain",
                )


def _zero_powers(problem: _Problem) -> _Outcome | None:
    """`0^E` with the unknown in E: 0 where E > 0 and 1 where E = 0 (undefined below), solved
    as the union of the two cases."""
    wanted = set(problem.unknowns)
    nodes = {
        node
        for expr in problem.exprs
        for node in sympy.preorder_traversal(expr)
        if node.is_Pow and node.base == 0 and node.exp.free_symbols & wanted
    }
    if not nodes:
        return None
    if len(nodes) > 1 or problem.params or len(problem.exprs) != 1 or len(wanted) != 1:
        raise _no_simple_description()
    ((node,), (x,), (expr,)) = (tuple(nodes), problem.unknowns, problem.exprs)
    positive = _Problem(
        (expr.xreplace({node: sympy.Integer(0)}),),
        problem.unknowns,
        (),
        problem.complex_domain,
        problem.taken,
        (*problem.constraints, (">", node.exp)),
    )
    found = _as_set(_solve_one(positive), x)
    at_zero = _rational_values(node.exp, problem)
    if at_zero is None:
        raise _no_simple_description()
    one = expr.xreplace({node: sympy.Integer(1)})
    for value in at_zero:
        if value.exact is not None and _is_zero(one.subs(x, value.exact)) is not False:
            found = found | sympy.FiniteSet(value.exact)
    return _as_outcome(found, problem)


def _as_set(outcome: _Outcome, x: Any) -> Any:
    """A one-unknown outcome without parameters as a SymPy set of real values."""
    if outcome.kind == "none":
        return sympy.S.EmptySet
    if outcome.kind == "all":
        return sympy.S.Reals
    if outcome.kind == "set":
        return outcome.set_value
    if outcome.kind == "finite" and all(r.values[0].exact is not None for r in outcome.rows):
        return sympy.FiniteSet(*(r.values[0].exact for r in outcome.rows))
    raise _no_simple_description()


def _outcome(problem: _Problem, occurring: list[str]) -> _Outcome:
    if not occurring:
        return _decide_constant(problem.exprs)
    zero_powers = _zero_powers(problem)
    if zero_powers is not None:
        return zero_powers
    if len(problem.exprs) == 1 and len(problem.unknowns) == 1:
        try:
            outcome = _solve_one(problem)
        except MathError:
            # Any exact failure: one real equation without parameters is searched numerically.
            if problem.complex_domain or problem.params:
                raise
            found = _numeric_search(problem)
            if found is None:
                raise
            return found
    else:
        outcome = _solve_system(problem)
    if problem.params:
        outcome = _special_values(problem, outcome)
        _parameter_note(outcome)
    return outcome


_NOTE_WHOLE = "the arguments of factorial, comb and perm are whole numbers that are not negative"


def _keep_whole_solutions(outcome: _Outcome, problem: _Problem, whole: Sequence[Any]) -> None:
    """Arguments of factorial/comb/perm that hold an unknown are whole numbers, not negative:
    SymPy expands `perm(x; 2)` to `x*(x - 1)` and loses that, so the explicit solutions are
    filtered here and every other kind of answer is refused."""
    wanted = set(problem.unknowns)
    checks = [w for w in whole if w.free_symbols & wanted]
    if not checks or outcome.kind == "none":
        return
    refusal = MathError(
        "cannot solve for a variable inside factorial, comb or perm",
        hint="try whole values with `substitute`",
    )
    if outcome.kind != "finite" or problem.params or outcome.families or outcome.special_cases:
        raise refusal
    kept = []
    for row in outcome.rows:
        if row.conditions or any(v.exact is None for v in row.values):
            raise refusal
        point = {u: v.exact for u, v in zip(problem.unknowns, row.values, strict=True)}
        verdicts = []
        for expr in checks:
            value = expr.subs(point)
            if value.free_symbols or value.is_integer is None or value.is_nonnegative is None:
                raise refusal
            verdicts.append(value.is_integer and value.is_nonnegative)
        if all(verdicts):
            kept.append(row)
    outcome.rows = kept
    if not kept:
        outcome.kind = "none"
    if _NOTE_WHOLE not in outcome.notes:
        outcome.notes.append(_NOTE_WHOLE)


def _solve(args: Mapping[str, Any], ctx: _Context) -> dict[str, Any]:
    complex_domain = ctx.symbols.complex_domain
    texts = [str(t) for t in args.get("equations") or []]
    if not texts:
        raise InvalidInput("give at least one equation", hint="write `x^2 - 4 = 0`")
    exprs = []
    for text in texts:
        if _INEQUALITY & set(text):
            raise InvalidInput(
                "inequalities are not supported", hint="behemath solves equations: `left = right`"
            )
        if "=" not in text:
            raise InvalidInput("not an equation", hint="write `x^2 - 4 = 0`")
        expr = translate.equation(text, ctx.locale, ctx.symbols, ctx.limits, ctx.declared)
        if ctx.trace.on:
            ctx.trace.add("parse", [text], f"{printer.text(expr)} = 0")
        exprs.append(expr)
    occurring = ctx.symbols.names()
    unknowns = _unknowns(args, ctx, occurring, len(exprs))
    names = [str(u) for u in unknowns]
    params = tuple(ctx.symbols.get(n) for n in occurring if n not in names)
    notes = [_NOTE_ODD_ROOTS] if ctx.symbols.odd_roots_read else []
    wanted = set(unknowns)
    for base in ctx.symbols.positive_bases:
        if base.free_symbols & wanted and not complex_domain:
            notes.append(
                f"a power with a symbolic exponent is read with a positive base "
                f"({printer.text(base)} > 0)"
            )
    problem = _Problem(
        tuple(exprs),
        tuple(unknowns),
        params,
        complex_domain,
        frozenset(occurring),
        tuple(ctx.symbols.constraints),
        notes=notes,
    )
    _refuse_negative_bases(problem)
    outcome = _outcome(problem, occurring)
    _keep_whole_solutions(outcome, problem, ctx.symbols.whole)
    doc = _document(outcome, problem, names)
    if ctx.trace.on:
        ctx.trace.add(
            "solve",
            [f"{printer.text(e)} = 0" for e in exprs],
            _summary(doc, complex_domain),
            note="for " + ", ".join(names) if names else None,
        )
    return doc


# --- entry point ---------------------------------------------------------------------------


def _declared(args: Mapping[str, Any]) -> frozenset[str]:
    """The names a call declares, as written in `for`, `by` and the keys of `values`."""
    names = [str(name) for name in args.get("for") or []]
    if args.get("by") is not None:
        names.append(str(args["by"]))
    names.extend(str(key) for key in args.get("values") or {})
    return frozenset(name.strip() for name in names)


def run(
    op: str, args: Mapping[str, Any], locale: Locale, limits: Limits, steps: bool
) -> dict[str, Any]:
    """Run one symbolic operation; the result and steps are plain JSON data."""
    if op not in OPS:  # the catalogue names the op; anything else is a programming error
        raise ValueError(f"unknown symbolic operation {op!r}")
    trace = _Trace(steps)
    complex_domain = op == "solve" and args.get("domain") == "complex"
    ctx = _Context(locale, limits, trace, complex_domain, _declared(args))
    if op == "solve":
        result = _solve(args, ctx)
    elif op == "differentiate":
        result = _differentiate(args, ctx)
    elif op == "integrate":
        result = _integrate(args, ctx)
    elif op == "substitute":
        result = _substitute(args, ctx)
    else:
        result = _rewrite(op, args, ctx)
    out = {"result": result, "steps": trace.steps}
    size = len(json.dumps(out))
    if size > limits.max_output_chars:
        raise _too_large(size, limits)
    return out
