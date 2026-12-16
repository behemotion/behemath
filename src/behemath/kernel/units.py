"""Area D3: units of measure with exact factors (spec 5.2.1, 6 D3, 7, 9).

A unit string is an optional scale word and a blank, then terms joined by `/` or `·`
(`t/m3`, `kW·h`, `тыс t`): each term a unit name with an optional exponent (`m2`, `m^-1`,
`m²`). A `·` after a `/` is refused as ambiguous (`W/m2·K`: write `W/m2/K`). Three capital
letters that are an active ISO 4217 code are a currency (`USD`, `kernel/currencies.py`); other
three-capital tokens are refused. Converting between currencies, or between dimensions, needs a
bridge factor. Celsius and Fahrenheit are affine and stand alone only.
"""

from __future__ import annotations

import functools
import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction

from behemath.kernel.currencies import ISO_4217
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
    LONG_NAMES,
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
MAX_UNIT_CHARS = 200
QUOTE_CHARS = 40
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


def _cut(text: str) -> str:
    """User text as quoted in a message: at most QUOTE_CHARS characters."""
    return text if len(text) <= QUOTE_CHARS else text[:QUOTE_CHARS] + "…"


def _check_length(text: str, what: str = "a unit") -> None:
    if len(text) > MAX_UNIT_CHARS:
        raise LimitExceeded(
            f"{what} is too long ({len(text)} characters)",
            hint=f"the limit is {MAX_UNIT_CHARS} characters",
        )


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
        f"ambiguous unit `{_cut(name)}`: {why}",
        hint="write " + " or ".join(f"`{o}`" for o in options),
    )


def _takes(unit: UnitDef, prefix: str) -> bool:
    return unit.deca if prefix == "da" else prefix in unit.prefixes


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
        if rest in UNITS and _takes(UNITS[rest], prefix):
            base = UNITS[rest]
            return UnitDef(base.factor * size, base.dims)
        if rest in AMBIGUOUS:
            options, why = AMBIGUOUS[rest]
            if all(_takes(UNITS[o], prefix) for o in options):
                raise _ambiguous(name, [prefix + o for o in options], why)
    if name in ISO_4217:  # no ISO code is a unit spelling (tests/test_currencies.py)
        return UnitDef(Fraction(1), (("¤" + name, 1),))
    spellings = _suggest(name)
    hint = (
        "units are written like t, kg, m3, bbl, l, kWh, MJ, Pa, °C, h; "
        "a currency is an active ISO 4217 code such as KZT, USD, EUR"
    )
    if _CURRENCY.fullmatch(name) and not spellings:
        raise InvalidInput(
            f"`{name}` is not an ISO 4217 currency code or a known unit",
            hint="write money with an active ISO 4217 code such as KZT, USD, EUR, RUB",
        )
    if spellings:
        hint = "did you mean " + " or ".join(f"`{x}`" for x in spellings) + "? " + hint
    raise InvalidInput(f"unknown unit `{_cut(name)}`", hint=hint)


@functools.cache
def _spelling_index() -> Mapping[str, tuple[str, ...]]:
    """Every valid unit spelling by its lower-case form."""
    found: dict[str, set[str]] = {}
    for unit, definition in UNITS.items():
        found.setdefault(unit.lower(), set()).add(unit)
        for prefix in PREFIXES:
            if _takes(definition, prefix):
                found.setdefault((prefix + unit).lower(), set()).add(prefix + unit)
    return {key: tuple(sorted(values)) for key, values in found.items()}


def _suggest(name: str) -> list[str]:
    """Spellings a wrong one probably meant: a long name, or the same letters in another case."""
    if len(name) > 40:
        return []
    key = name.lower()
    if key in LONG_NAMES:
        return [LONG_NAMES[key]]
    return [x for x in _spelling_index().get(key, ()) if x != name][:3]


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
            f"a unit name is missing at `{_cut(text[pos : pos + 10])}`",
            hint="write units like `t/m3`",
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
        raise InvalidInput(f"`{_cut(text[pos:exponent_end])}` has no exponent", hint="write `m^2`")
    exponent = 1
    if raw:
        if not re.fullmatch(r"-?[0-9]+", raw):
            raise InvalidInput(
                f"bad exponent in `{_cut(text[pos:exponent_end])}`", hint="write `m^2`"
            )
        exponent = int(raw)
        if exponent == 0 or abs(exponent) > MAX_UNIT_EXPONENT:
            raise InvalidInput(
                f"bad exponent in `{_cut(text[pos:exponent_end])}`",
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
                f"`{_cut(name)}` cannot be part of a compound unit",
                hint="Celsius and Fahrenheit have an offset; use K in compound units",
            )
        if pos == len(text):
            return tuple(terms)
        joiner = text[pos]
        if joiner not in _JOINERS:
            raise InvalidInput(
                f"unexpected `{joiner}` in the unit `{_cut(text)}`",
                hint="join units with `/` or `·` and no blanks: `t/m3`, `kW·h`",
            )
        if joiner == "·" and divided:
            raise InvalidInput(
                f"ambiguous unit `{_cut(text)}`: `·` after `/`",
                hint="write every divisor with its own `/`: `W/m2/K`",
            )
        divided = divided or joiner == "/"
        sign = -1 if joiner == "/" else 1
        pos += 1


def parse_unit(text: str) -> Unit:
    """A unit string from `from`, `to` or a factor."""
    _check_length(text)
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
            f"unit `{_cut(body)}` has a blank inside",
            hint="write it without blanks: `t/m3`, `kW·h`",
        )
    terms = _bounded(_parse_terms(body))
    offset = Fraction(0)
    if len(terms) == 1 and terms[0].exponent == 1:
        offset = lookup(terms[0].name).offset
        if offset and scale != 1:
            raise InvalidInput(
                f"`{_cut(terms[0].name)}` cannot take a scale word",
                hint="write the temperature alone",
            )
    return Unit(text.strip(), terms, scale, offset)


def parse_quantity(text: str, locale: Locale, name: str) -> tuple[Fraction, Unit]:
    """`0.85 t/m3`: a number with a unit, as given in `factors`."""
    _check_length(text, "a quantity")
    body = text.strip()
    sign = -1 if body[:1] in ("-", "−") else 1
    if sign == -1:
        body = body[1:].lstrip()
    if not body or not body[0].isdigit():
        raise InvalidInput(
            f"`{_cut(name)}`: not a quantity: {_cut(text.strip())!r}",
            hint="write a number and a unit: `0.85 t/m3`",
        )
    value, end = scan_number(body, 0, locale)
    value *= sign
    multiplier, end = scan_suffix(body, end)
    rest = body[end:].strip()
    if not rest:
        raise InvalidInput(
            f"`{_cut(name)}` has no unit",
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
    _check_length(name, "a factor name")
    label = f"factors.{_cut(name)}"
    value, unit = parse_quantity(text, locale, label)
    if unit.offset:
        raise InvalidInput(f"`{label}` cannot be a temperature", hint="use a ratio")
    if value <= 0:
        raise InvalidInput(
            f"`{label}`: a factor must be above 0", hint="a factor is a positive ratio"
        )
    if not unit.dims:
        raise InvalidInput(f"`{label}` bridges nothing", hint="a factor needs a unit such as t/m3")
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
        what = f"a factor in {_cut(target.text)}/{_cut(source.text)}"
        example = f'{{"factor": "<number> {_cut(target.text)}/{_cut(source.text)}"}}'
    return MathError(
        f"cannot convert {describe(source.dims)} ({_cut(source.text)}) to "
        f"{describe(target.dims)} ({_cut(target.text)}) without {what}",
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
            names = [" and ".join(_cut(f.name) for f, _ in way) for way in found]
            raise InvalidInput(
                "the factors bridge the units in more than one way: " + "; ".join(names),
                hint="pass only the factors this conversion needs",
            )
    raise _missing(source, target)


@dataclass
class Converted:
    value: Num
    used: list[str] = field(default_factory=list)


def _below_absolute_zero(value: Fraction, unit: Unit) -> bool:
    """Whether `value` in a single temperature unit (K, °C, °F) is colder than 0 K."""
    if unit.dims != TEMPERATURE or len(unit.terms) != 1 or unit.terms[0].exponent != 1:
        return False
    return (value + unit.offset) * unit.factor < 0


def convert(
    value: Num,
    source: Unit,
    target: Unit,
    factors: Sequence[Factor],
    limits: Limits,
    trace: Trace | None,
    check_zero: bool = True,
) -> Converted:
    """`value` in `source` expressed in `target`, through the bridge factors it needs.
    A temperature below absolute zero is refused unless `check_zero` is off (a difference)."""
    if check_zero and _below_absolute_zero(value.value, source):
        raise MathError(
            "the temperature is below absolute zero",
            hint="absolute zero is 0 K, -273.15 °C or -459.67 °F",
        )
    if (source.offset or target.offset) and source.dims != target.dims:
        raise MathError(
            f"cannot convert {describe(source.dims)} ({_cut(source.text)}) to "
            f"{describe(target.dims)} ({_cut(target.text)})",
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
    """The terms, refused when a term or the combined exponent of a base dimension is above
    MAX_UNIT_EXPONENT in size."""
    total: Dims = ()
    for term in terms:
        total = _combine(total, term.dims, term.exponent)
        if abs(term.exponent) > MAX_UNIT_EXPONENT:
            break
    else:
        if all(abs(e) <= MAX_UNIT_EXPONENT for _, e in total):
            return terms
    raise InvalidInput(
        f"the unit {_cut(_terms_text([(t.name, t.exponent) for t in terms]))} "
        "has too large an exponent",
        hint=f"a unit exponent is at most {MAX_UNIT_EXPONENT}; raise pure numbers instead",
    )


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
        self.arith = False  # whether any arithmetic happened (a lone quantity is not arithmetic)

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

    def after_blanks(self, pos: int) -> int:
        while pos < len(self.text) and (self.text[pos] in SPACES or self.text[pos].isspace()):
            pos += 1
        return pos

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
            hint = "write numbers with units joined by + - * / ^ and parentheses"
            if self.text[self.pos] == "%":
                hint = "a bare percent has no unit; use calculate"
            raise self.error(f"unexpected `{self.text[self.pos]}`", hint)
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
            if not operand.offset:
                self.arith = True
            result = Quantity(-operand.value, operand.terms, operand.exact, operand.offset)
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
                f"`{_cut(self.text[self.pos : end])}` stands alone",
                "a unit follows a number directly (`120 t`, `1 h`); "
                "calculate-units has no variables or functions",
            )
        raise self.error(f"unexpected `{self.text[self.pos]}`", "write a number or `(`")

    def quantity(self) -> Quantity:
        value, end = scan_number(self.text, self.pos, self.locale)
        word_start = self.after_blanks(end)
        word_end = word_start
        while word_end < len(self.text) and _is_name_char(self.text[word_end]):
            word_end += 1
        word = self.text[word_start:word_end]
        if not (word in UNITS and word not in SCALES):  # `5 K` is kelvin here, not 5 thousand
            multiplier, end = scan_suffix(self.text, end)
            value *= multiplier
        start = self.after_blanks(end)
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
                    f"a temperature in {_cut(q.text)} cannot take part in arithmetic",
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
        self.arith = True
        if left.dims != right.dims:
            raise MathError(
                f"cannot {'add' if op == '+' else 'subtract'} {describe(right.dims)} "
                f"({_cut(right.text) or 'a number'}) {'to' if op == '+' else 'from'} "
                f"{describe(left.dims)} ({_cut(left.text) or 'a number'})",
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
        self.arith = True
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
        self.arith = True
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
                f"the result is {describe(result.dims)} ({_cut(result.text) or 'a number'}), "
                f"not {describe(target.dims)} ({_cut(target.text)})",
                hint="pass a `to` unit of the same dimension",
            )
        if target.offset and parser.arith:
            raise InvalidInput(
                "a computed value in K may be a difference; convert a single temperature "
                "with `convert`",
                hint="a result in °C or °F is only given for one temperature; ask for K, "
                "or convert a single temperature with `convert`",
            )
        converted = convert(
            Num(result.value, result.exact),
            source,
            target,
            [],
            limits,
            None,
            check_zero=not parser.arith,
        )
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
