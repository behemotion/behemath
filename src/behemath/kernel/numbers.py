"""Exact numbers: parsing, rounding, canonical and locale output (spec 5).

Only `Fraction` and `int` are used; there is no floating point anywhere.
"""

from __future__ import annotations

import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

if hasattr(sys, "set_int_max_str_digits"):
    # Computed values may legitimately have up to 100 000 digits (the tool's digit limit),
    # and `canonical` converts them with str(); lift the interpreter's 4300-digit cap.
    sys.set_int_max_str_digits(0)

from behemath.kernel.errors import InvalidInput

Locale = Literal["ru", "kk", "az", "en"]
Rounding = Literal["half_up", "half_even"]

SCALES: Mapping[str, int] = {
    "тыс": 10**3,
    "мың": 10**3,
    "thousand": 10**3,
    "k": 10**3,
    "млн": 10**6,
    "million": 10**6,
    "mln": 10**6,
    "milyon": 10**6,
    "млрд": 10**9,
    "billion": 10**9,
    "bn": 10**9,
    "mlrd": 10**9,
    "milyard": 10**9,
}

# space, no-break space, thin space, narrow no-break space
SPACES = "    "

_DIGITS = "0123456789"
MAX_DIGITS = 2000
MAX_E = 1000  # the largest exponent of a number in e-notation


@dataclass(frozen=True)
class Num:
    value: Fraction
    exact: bool = True


@dataclass(frozen=True)
class Rendered:
    value: str
    exact: bool
    formatted: str


def _digits_at(text: str, pos: int) -> int:
    """The end offset of the run of digits starting at `pos`."""
    end = pos
    while end < len(text) and text[end] in _DIGITS:
        end += 1
    if end - pos > MAX_DIGITS:
        raise InvalidInput("number is too long", hint=f"at most {MAX_DIGITS} digits")
    return end


def _ambiguous_comma(locale: Locale) -> InvalidInput:
    if locale == "en":
        hint = (
            "in locale en a comma groups thousands (`1,385`); "
            "write a decimal as `1.5`, or pass locale ru"
        )
    else:
        hint = "a number has one decimal mark; separate list items with `;` or a comma and a space"
    return InvalidInput("ambiguous comma", hint=hint)


def _in_call_comma() -> InvalidInput:
    return InvalidInput(
        "ambiguous comma in a function call",
        hint=(
            "separate arguments with `;` or with a comma and a space: `max(1, 5)`; "
            "write a decimal as `1.5`"
        ),
    )


def scan_number(
    text: str, pos: int, locale: Locale, *, in_call: bool = False
) -> tuple[Fraction, int]:
    """Read a number starting at the digit `text[pos]`; return its value and end offset."""
    end = _digits_at(text, pos)
    digits = text[pos:end]
    first_run = len(digits)
    may_group = first_run <= 3 and not digits.startswith("0")
    group_mark: str | None = None
    while end < len(text):
        mark = text[end]
        group_end = _digits_at(text, end + 1)
        if mark == "," and group_end > end + 1:
            if in_call:
                raise _in_call_comma()
            if locale != "en":
                break  # the decimal mark
        elif mark not in SPACES:
            break
        if group_mark is not None and mark != group_mark:
            break
        if not may_group or group_end - (end + 1) != 3:
            break
        group_mark = mark
        digits += text[end + 1 : group_end]
        end = group_end
    value = Fraction(int(digits))
    decimal_marks = "." if locale == "en" else ".,"
    if end < len(text) and text[end] in decimal_marks:
        frac_end = _digits_at(text, end + 1)
        if frac_end > end + 1:
            value += Fraction(int(text[end + 1 : frac_end]), 10 ** (frac_end - end - 1))
            end = frac_end
    if text[end : end + 1] == "," and text[end + 1 : end + 2] in tuple(_DIGITS):
        raise _in_call_comma() if in_call else _ambiguous_comma(locale)
    return value, end


_SCALE_WORDS = sorted(SCALES, key=len, reverse=True)


def scan_suffix(text: str, pos: int, declared: Collection[str] = ()) -> tuple[Fraction, int]:
    """Read an optional scale word and an optional `%` after a number."""
    multiplier = Fraction(1)
    end = pos
    start = pos + 1 if pos < len(text) and text[pos] in SPACES else pos
    for word in _SCALE_WORDS:
        stop = start + len(word)
        if text[start:stop].lower() != word:
            continue
        if stop < len(text) and text[stop].isalpha():
            continue
        if word in declared or text[start:stop] in declared:
            break  # a declared name wins, in the case it was declared in (`K`, `Млн`)
        multiplier = Fraction(SCALES[word])
        end = stop
        break
    if end < len(text) and text[end] == "%":
        multiplier /= 100
        end += 1
    return multiplier, end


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


def parse_number(text: str, locale: Locale, *, exponent: bool = True) -> Num:
    """Parse a whole string that is one number literal with an optional sign; with `exponent`,
    the literal may carry e-notation (`1e3`, `2.5E-4`) before a scale word or `%`."""
    refusal = InvalidInput(
        f"not a number: {text!r}",
        hint=("write a number like 1385.1 or `1 385,1` (ru), optionally with a scale word or %"),
    )
    body = text.strip()
    negative = False
    if body[:1] in ("+", "-", "−"):
        negative = body[0] != "+"
        body = body[1:]
    if not body or body[0] not in _DIGITS:
        raise refusal
    value, end = scan_number(body, 0, locale)
    if exponent:
        try:
            found = scan_exponent(body, end)
        except InvalidInput:
            raise refusal from None
        if found is not None:
            value *= Fraction(10) ** found[0]
            end = found[1]
    multiplier, end = scan_suffix(body, end)
    if end != len(body):
        raise refusal
    value *= multiplier
    return Num(-value if negative else value, True)


def _strip_twos_and_fives(denominator: int) -> tuple[int, int, int]:
    """`(rest, twos, fives)` with `denominator == rest * 2**twos * 5**fives`, near-linear time."""
    twos = (denominator & -denominator).bit_length() - 1
    rest = denominator >> twos
    blocks: list[int] = [5]  # 5, 5^2, 5^4, ... up to the first that no longer fits
    while blocks[-1] * blocks[-1] <= rest:
        blocks.append(blocks[-1] * blocks[-1])
    fives = 0
    for exponent in range(len(blocks) - 1, -1, -1):
        quotient, remainder = divmod(rest, blocks[exponent])
        while remainder == 0:
            rest = quotient
            fives += 1 << exponent
            quotient, remainder = divmod(rest, blocks[exponent])
    return rest, twos, fives


def is_terminating(value: Fraction) -> bool:
    return _strip_twos_and_fives(value.denominator)[0] == 1


def round_places(value: Fraction, places: int, rounding: Rounding) -> Fraction:
    """Round to `places` decimal places (negative: tens, hundreds, ...)."""
    scale = Fraction(10) ** places
    scaled = abs(value) * scale
    quotient, remainder = divmod(scaled.numerator, scaled.denominator)
    twice = 2 * remainder
    if twice > scaled.denominator or (
        twice == scaled.denominator and (rounding == "half_up" or quotient % 2 == 1)
    ):
        quotient += 1
    result = Fraction(quotient) / scale
    return -result if value < 0 else result


def round_significant(value: Fraction, digits: int, rounding: Rounding) -> Fraction:
    """Round to `digits` significant digits."""
    if value == 0:
        return Fraction(0)
    magnitude = abs(value)
    exponent = len(str(magnitude.numerator)) - len(str(magnitude.denominator))
    while Fraction(10) ** exponent > magnitude:
        exponent -= 1
    while Fraction(10) ** (exponent + 1) <= magnitude:
        exponent += 1
    return round_places(value, digits - 1 - exponent, rounding)


def _expansion(value: Fraction, twos: int, fives: int) -> str:
    """The plain decimal text of a terminating value whose denominator is 2^twos * 5^fives."""
    places = max(twos, fives)
    # numerator * 10^places / denominator == numerator * 2^(places-twos) * 5^(places-fives)
    scaled = abs(value.numerator) * (1 << (places - twos)) * 5 ** (places - fives)
    text = str(scaled).rjust(places + 1, "0")
    whole, fraction = text[: len(text) - places], text[len(text) - places :]
    sign = "-" if value < 0 else ""
    return f"{sign}{whole}.{fraction}" if fraction else f"{sign}{whole}"


def canonical(value: Fraction) -> str:
    """The plain decimal text of a terminating value: no exponent, no grouping."""
    rest, twos, fives = _strip_twos_and_fives(value.denominator)
    if rest != 1:
        raise ValueError(f"{value} is not a terminating decimal")
    return _expansion(value, twos, fives)


def localized(canonical_text: str, locale: Locale) -> str:
    """Group the integer part by threes and use the locale's decimal mark."""
    sign = "-" if canonical_text.startswith("-") else ""
    whole, _, fraction = canonical_text.removeprefix("-").partition(".")
    groups: list[str] = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    group_mark, decimal_mark = (",", ".") if locale == "en" else (" ", ",")
    result = sign + group_mark.join(groups)
    return f"{result}{decimal_mark}{fraction}" if fraction else result


def render(
    num: Num,
    locale: Locale,
    places: int | None,
    rounding: Rounding,
    default_places: int = 6,
    localize: bool = True,
) -> Rendered:
    parts: tuple[int, int, int] | None = None
    if places is None:
        parts = _strip_twos_and_fives(num.value.denominator)
        if num.exact and parts[0] == 1:
            rounded, exact = num.value, True
        else:
            rounded, exact = round_places(num.value, default_places, rounding), False
    else:
        rounded = round_places(num.value, places, rounding)
        exact = num.exact and rounded == num.value
    if parts is not None and rounded is num.value:
        text = _expansion(rounded, parts[1], parts[2])  # the split is already known
    else:
        text = canonical(rounded)
    return Rendered(text, exact, localized(text, locale) if localize else text)
