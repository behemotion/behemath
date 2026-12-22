"""Written results and the rule that judges them (spec 6 B).

A written result is right when it equals the computed value exactly, or when it is a rounding of
it: the value lies within half a unit of the result's last written decimal place (inclusive, so
either rounding of a tie is right) and the written number keeps enough of the value: at least
`MIN_DIGITS` significant digits after `=`, at least `MIN_DIGITS_APPROX` after an approximation
mark (`≈`, `~`, `около`, `about`, ...; owner decision B). A periodic decimal (`0,(3)`) is exact
and compared exactly. A result with a scale word is read both ways: operands
in units, or operands already in the scale. A `%` result (or one in percentage points, `п.п.`)
is read both ways too: the expression as a ratio (× 100), or already in percent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal

from behemath.kernel.errors import InvalidInput
from behemath.kernel.expr.tree import Binary, Call, Node, Number, Unary
from behemath.kernel.numbers import (
    SPACES,
    Locale,
    Num,
    Rounding,
    canonical,
    render,
    round_places,
    scan_number,
)
from behemath.kernel.trace import Trace

Reading = Literal["plain", "percent", "units", "scaled", "equation"]
# What the expression shows about a `%` result: `%` operands ("marked"), a literal 100
# ("hundred"), both, or nothing.
Evidence = Literal["marked", "hundred", "both", "none"]

_DIGITS = "0123456789"
_HUNDRED = Fraction(100)

MIN_DIGITS = 2  # significant digits a rounding written after `=` must keep
MIN_DIGITS_APPROX = 1  # ... and after an approximation mark
COARSE = "rounding too coarse"  # the `reason` of a result rejected for that
APPROX_MARKS = ("≈", "~")
# Words that mark a written result as approximate (before the result, after `=` if any).
APPROX_WORDS = frozenset(
    {
        "около", "примерно", "приблизительно", "порядка",
        "təxminən", "təqribən",
        "шамамен", "шамасы", "жуық",
        "about", "approximately", "approx", "roughly", "around", "circa", "ca",
    }
)  # fmt: skip


def is_approx_word(word: str) -> bool:
    return word.lower().rstrip(".") in APPROX_WORDS


def split_approx(text: str) -> tuple[bool, str]:
    """A claimed result with its leading approximation mark or word taken off."""
    body = text.strip()
    if body[:1] in APPROX_MARKS:
        return True, body[1:].strip()
    head, _, rest = body.partition(" ")
    if rest and is_approx_word(head):
        return True, rest.strip()
    return False, body


# Scale words (spec 5.2, extended by the checker's ruling 8): (form, scale, any ending allowed).
# A form with `True` matches the stem followed by any letters (`тысячи`, `миллионов`,
# `миллионға`); the others must not be followed by a letter.
_SCALE_FORMS: tuple[tuple[str, int, bool], ...] = (
    ("thousands", 10**3, False),
    ("thousand", 10**3, False),
    ("millions", 10**6, False),
    ("million", 10**6, False),
    ("billions", 10**9, False),
    ("billion", 10**9, False),
    ("миллиард", 10**9, True),
    ("milyard", 10**9, True),
    ("миллион", 10**6, True),
    ("milyon", 10**6, True),
    ("тысяч", 10**3, True),
    ("млрд", 10**9, False),
    ("mlrd", 10**9, False),
    ("тыс", 10**3, False),
    ("мың", 10**3, True),
    ("млн", 10**6, False),
    ("mln", 10**6, False),
    ("bn", 10**9, False),
    ("k", 10**3, False),
)
# Read in locale az only: elsewhere `min` is minutes. The endings are listed, not free: `minut`
# and `minimum` are other words, and `mini` is left out because it is also a prefix.
_AZ_THOUSAND = ("min", "minə", "mində", "mindən", "minin", "minlik", "mindir")
_AZ_SCALE_FORMS: tuple[tuple[str, int, bool], ...] = (
    *_SCALE_FORMS,
    *((form, 10**3, False) for form in _AZ_THOUSAND),
)
_PERCENT_FORMS: tuple[tuple[str, bool], ...] = (
    ("процент", True),
    ("percent", False),
    ("пайыз", True),
    ("faiz", True),
    ("pct", False),
)
# Percentage points after a number: read as a percent result in points (ruling 2 of fix 2).
_POINT_FORMS = ("п.п.", "п. п.", "p.p.", "пп", "pp")
_POINT_WORDS: tuple[tuple[str, str], ...] = (
    ("процентн", "пункт"),
    ("пайыздық", "тармақ"),
    ("faiz", "bənd"),
    ("percentage", "point"),
)
# Number words behemath does not model: a number followed by one of them cannot be judged.
_UNMODELLED = (
    "полтор",
    "дюжин",
    "десят",
    "сотн",
    "сотен",
    "трлн",
    "триллион",
    "trillion",
    "hundred",
    "dozen",
    "тыщ",
    "жүз",
    "trilyon",
    "yüz",
)


@dataclass(frozen=True)
class Written:
    """A result as its author wrote it."""

    number: Fraction  # signed, as written, before the scale word and `%`
    places: int  # decimal places written
    scale: int = 1
    scale_word: str = ""  # as written, e.g. "тыс", "тыс.", "thousand"
    scale_gap: str = ""  # the space between the number and the scale word, as written
    percent: bool = False
    percent_gap: str = ""  # the space between the number and `%`, as written
    # the author's notation, kept for a suggestion; not part of the value
    percent_word: str = field(default="", compare=False)  # `процентов`; "" for `%`
    mark: str = field(default="", compare=False)  # the decimal mark written, "" if none
    group: str = field(default="", compare=False)  # the grouping character written
    minus: str = field(default="", compare=False)  # the minus character the author uses
    period: str = ""  # the repeating digits of a periodic decimal (`0,(3)`): exact
    points: bool = False  # a percent result written in percentage points (`3 п.п.`)
    currency: str = field(default="", compare=False)  # a currency sign written before it
    approx: bool = False  # written after an approximation mark (`≈ 0,3`, `около 0,3`)

    @property
    def digits_needed(self) -> int:
        return MIN_DIGITS_APPROX if self.approx else MIN_DIGITS

    @property
    def claimed(self) -> Fraction:
        """What the text states: a quantity, or percentage points for a `%` result."""
        return self.number * self.scale

    @property
    def tolerance(self) -> Fraction:
        """Half a unit of the last written place, in the units of `claimed`; none for a
        periodic decimal."""
        if self.period:
            return Fraction(0)
        return Fraction(self.scale, 2 * 10**self.places)

    def suffix(self) -> str:
        if self.percent:
            return f"{self.percent_gap}{self.percent_word or '%'}"
        if self.scale_word:
            return f"{self.scale_gap}{self.scale_word}"
        return ""


@dataclass(frozen=True)
class Suffix:
    scale: int
    word: str
    gap: str
    percent: bool
    percent_gap: str
    end: int
    percent_word: str = ""
    doubt: str = ""  # a number word behemath does not model follows the number
    points: bool = False  # the percent is written as percentage points (`п.п.`, `pp`)


def _letters_end(text: str, pos: int) -> int:
    while pos < len(text) and text[pos].isalpha():
        pos += 1
    return pos


def _match_form(text: str, start: int, form: str, any_ending: bool) -> int | None:
    """The end of `form` at `start` (case-insensitive), or None."""
    stop = start + len(form)
    if text[start:stop].lower() != form:
        return None
    if any_ending:
        return _letters_end(text, stop)
    if stop < len(text) and text[stop].isalpha():
        return None
    return stop


def _points_end(text: str, start: int) -> int | None:
    """The end of a percentage-point unit at `start` (`п.п.`, `пп`, `pp`, `процентных
    пункта`, `пайыздық тармақ`, `percentage points`), or None."""
    lowered = text[start : start + 24].lower()
    for form in _POINT_FORMS:
        stop = start + len(form)
        if lowered.startswith(form) and (form.endswith(".") or not text[stop : stop + 1].isalpha()):
            return stop
    for first, second in _POINT_WORDS:
        if not lowered.startswith(first):
            continue
        gap = _letters_end(text, start + len(first))
        if text[gap : gap + 1] not in tuple(SPACES):
            continue
        if text[gap + 1 : gap + 1 + len(second)].lower() == second:
            return _letters_end(text, gap + 1 + len(second))
    return None


def read_suffix(text: str, pos: int, locale: Locale = "en") -> Suffix:
    """After a number: an optional scale word (one space allowed before it), then an optional
    `%` or percent word (directly, or after one space). A number word behemath does not model
    (`полтора`, `дюжины`) is reported in `doubt`. In locale az `min` is a scale word."""
    forms = _AZ_SCALE_FORMS if locale == "az" else _SCALE_FORMS
    scale, word, gap, end = 1, "", "", pos
    start = pos + 1 if pos < len(text) and text[pos] in SPACES else pos
    if not text[start : start + 1].isalpha() and text[start : start + 1] != "%":
        return Suffix(1, "", "", False, "", pos)  # nothing can follow: the common case
    for form, value, any_ending in forms if text[start].isalpha() else ():
        stop = _match_form(text, start, form, any_ending)
        if stop is not None:
            scale, word, gap, end = value, text[start:stop], text[pos:start], stop
            break
    percent, percent_gap, percent_word = False, "", ""
    points: int | None = None
    if text[end : end + 1] == "%":
        percent, end = True, end + 1
    elif text[end : end + 1] in tuple(SPACES) and text[end + 1 : end + 2] == "%":
        percent, percent_gap, end = True, text[end], end + 2
    else:
        after = end + 1 if text[end : end + 1] in tuple(SPACES) else end
        points = _points_end(text, after) if text[after : after + 1].isalpha() else None
        if points is not None:
            percent, percent_gap, percent_word = True, text[end:after], text[after:points]
            end = points
        alpha = text[after : after + 1].isalpha()
        for form, any_ending in _PERCENT_FORMS if points is None and alpha else ():
            stop = _match_form(text, after, form, any_ending)
            if stop is not None:
                percent, percent_gap, percent_word = True, text[end:after], text[after:stop]
                end = stop
                break
    doubt = ""
    if not percent and scale == 1:
        after = start
        lowered = text[after : after + 8].lower()
        if after < len(text) and text[after].isalpha() and lowered.startswith(_UNMODELLED):
            doubt = (
                f"`{text[after : _letters_end(text, after)]}` is a number word behemath "
                "does not model"
            )
    return Suffix(
        scale, word, gap, percent, percent_gap, end, percent_word, doubt, points is not None
    )


def decimal_places(body: str, locale: Locale) -> int:
    """Digits after the decimal mark in a number body as `scan_number` read it."""
    marks = "." if locale == "en" else ".,"
    mark = max(body.rfind(m) for m in marks)
    return 0 if mark < 0 else len(body) - mark - 1


def notation(body: str, locale: Locale) -> tuple[str, str]:
    """The decimal mark and the grouping character a number body is written with."""
    marks = "." if locale == "en" else ".,"
    at = max(body.rfind(m) for m in marks)
    mark = body[at] if at >= 0 else ""
    whole = body if at < 0 else body[:at]
    group = ""
    for ch in whole:
        if ch not in _DIGITS:
            group = ch
            break
    return mark, group


def parse_claim(text: str, locale: Locale) -> Written:
    """A whole string that is one written result: sign, number, scale word or `%`."""
    refusal = InvalidInput(
        f"not a written result: {text!r}",
        hint="write the result as the text states it, e.g. `446 400`, `430 thousand`, `12,5%`",
    )
    body = text.strip()
    negative = body[:1] in ("-", "−")
    minus = body[:1] if negative else ""
    if body[:1] in ("+", "-", "−"):
        body = body[1:]
    if not body or body[0] not in _DIGITS:
        raise refusal
    number, end = scan_number(body, 0, locale)
    suffix = read_suffix(body, end, locale)
    stop = suffix.end
    if suffix.word and not suffix.percent and body[stop : stop + 1] == ".":
        stop += 1  # `430 тыс.`: the abbreviation's dot
    if suffix.doubt:
        raise InvalidInput(suffix.doubt, hint="write the result in digits")
    if stop != len(body):
        raise refusal
    if suffix.percent and suffix.word:
        raise InvalidInput(
            "a result cannot carry both a scale word and `%`",
            hint="write either `5 млн` or `5%`",
        )
    places = decimal_places(body[:end], locale)
    mark, group = notation(body[:end], locale)
    return Written(
        -number if negative else number,
        places,
        suffix.scale,
        body[suffix.end - len(suffix.word) : stop] if suffix.word else "",
        suffix.gap,
        suffix.percent,
        suffix.percent_gap,
        suffix.percent_word,
        mark,
        group,
        minus,
        points=suffix.points,
    )


def multiplies_by_100(node: Node) -> bool:
    """Whether the top-level product of `node` has the literal factor 100 (a hint, used only to
    choose between two percent readings that both fit or both miss equally)."""
    while isinstance(node, Binary) and node.op in "*/":
        if node.op == "*" and _is_hundred(node.right):
            return True
        node = node.left
    return _is_hundred(node)


def has_hundred(node: Node) -> bool:
    """Whether the literal 100 appears anywhere in `node`."""
    stack = [node]
    while stack:
        current = stack.pop()
        if _is_hundred(current):
            return True
        if isinstance(current, Binary):
            stack.extend((current.left, current.right))
        elif isinstance(current, Unary):
            stack.append(current.operand)
        elif isinstance(current, Call):
            stack.extend(current.args)
    return False


def _is_hundred(node: Node) -> bool:
    return isinstance(node, Number) and node.value == _HUNDRED


@dataclass(frozen=True)
class Verdict:
    right: bool
    reading: Reading
    claimed: Fraction  # what the text states, in the comparison units
    correct: Num  # the computed value in the same units
    tolerance: Fraction
    suggested: str | None  # the correct value in the written form; only when wrong
    assumed: str | None = None  # a reading that is not the default one, said in words
    reason: str | None = None  # why a result within the tolerance is wrong (`COARSE`)


POINTS = "the expression is read as already in percentage points"
RATIO = "the expression is read as a ratio and multiplied by 100"


def fixed(value: Fraction, places: int, rounding: Rounding) -> str:
    """`value` rounded to `places` and written with exactly that many decimals (`2,0`)."""
    text = canonical(round_places(value, places, rounding))
    if places == 0:
        return text
    whole, _, fraction = text.partition(".")
    return f"{whole}.{fraction.ljust(places, '0')}"


def styled(canonical_text: str, written: Written, locale: Locale) -> str:
    """A canonical number in the author's notation: the same decimal mark, grouping character
    and minus character; the locale's where the author wrote none."""
    negative = canonical_text.startswith("-")
    whole, _, fraction = canonical_text.removeprefix("-").partition(".")
    default_group, default_mark = (",", ".") if locale == "en" else (" ", ",")
    digits_written = len(str(abs(written.number.numerator // written.number.denominator)))
    if written.group:
        group = written.group
    elif digits_written >= 4:
        group = ""  # the author writes long numbers without grouping
    else:
        group = default_group
    mark = written.mark or default_mark
    groups: list[str] = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    text = group.join(groups)
    if fraction:
        text = f"{text}{mark}{fraction}"
    if negative:
        text = (written.minus or "-") + text
    return text


def periodic(value: Fraction, max_period: int = 6, max_prefix: int = 12) -> str | None:
    """`value` as a canonical decimal with its period in parentheses (`0.(3)`, `0.1(6)`), when
    the period has at most `max_period` digits; a terminating value has no parentheses."""
    sign = "-" if value < 0 else ""
    whole, rest = divmod(abs(value.numerator), value.denominator)
    digits: list[str] = []
    seen: dict[int, int] = {}
    while rest and len(digits) <= max_prefix + max_period:
        if rest in seen:
            start = seen[rest]
            if len(digits) - start > max_period:
                return None
            return f"{sign}{whole}.{''.join(digits[:start])}({''.join(digits[start:])})"
        seen[rest] = len(digits)
        digit, rest = divmod(rest * 10, value.denominator)
        digits.append(str(digit))
    if rest:
        return None
    return f"{sign}{whole}.{''.join(digits)}" if digits else f"{sign}{whole}"


def _with_currency(number: str, written: Written) -> str:
    if not written.currency:
        return number
    if written.minus and number.startswith(written.minus):
        return written.minus + written.currency + number[len(written.minus) :]
    if number.startswith("-"):
        return "-" + written.currency + number[1:]
    return written.currency + number


def _lead(value: Fraction) -> int:
    """floor(log10(|value|)) for a value that is not 0: the place of its first digit."""
    n, d = abs(value.numerator), value.denominator
    k = len(str(n)) - len(str(d))
    return k - 1 if (10**k * d > n if k >= 0 else d > n * 10**-k) else k


def significant(number: Fraction, places: int) -> int:
    """The significant digits of a number written with `places` decimals (`0,01`: 1, `200`: 3,
    `0`: 0)."""
    if number == 0:
        return 0
    return max(_lead(number) + places + 1, 0)


def keeps_enough(quantity: Fraction, written: Written) -> bool:
    """Rule (2) of decision B: the written number keeps enough significant digits, or it is
    the value exactly."""
    if written.period or written.number == quantity:
        return True
    return significant(written.number, written.places) >= written.digits_needed


def places_needed(quantity: Fraction, written: Written, rounding: Rounding) -> int:
    """The fewest places, at least the written ones, at which `quantity` rounded is the value
    exactly or keeps the significant digits the written mark needs."""
    need = written.digits_needed
    if quantity == 0:
        return written.places
    target = max(written.places, need - 1 - _lead(quantity))
    for places in range(written.places, target + 1):
        shown = round_places(quantity, places, rounding)
        if shown == quantity or significant(shown, places) >= need:
            return places
    return target


def _suggest(quantity: Fraction, written: Written, locale: Locale, rounding: Rounding) -> str:
    if written.period:
        shown = periodic(quantity)
        if shown is None:
            return "≈" + styled(fixed(quantity, 6, rounding), written, locale) + written.suffix()
        return _with_currency(styled(shown, written, locale), written) + written.suffix()
    places = places_needed(quantity, written, rounding)
    number = styled(fixed(quantity, places, rounding), written, locale)
    return _with_currency(number, written) + written.suffix()


def _percent(value: Num, written: Written, evidence: Evidence) -> tuple[Num, str | None]:
    """The percent reading of `value` that fits `written`, or the nearer one. The natural
    reading is the ratio × 100 unless the expression writes a literal 100 (then it is already
    in percent); the other reading is taken, and named, only when the natural one misses. With
    no evidence the as-written reading that fits alone is a guess the caller refuses."""
    ratio = Num(value.value * 100, value.exact)
    if written.points and evidence == "none":
        evidence = "hundred"  # `45 − 42,8 = 2,2 п.п.`: the unit says the operands are percents
    if evidence == "hundred":
        natural, other, note = value, ratio, RATIO
    else:
        natural, other, note = ratio, value, POINTS
    tolerance = written.tolerance
    natural_off = abs(natural.value - written.claimed)
    other_off = abs(other.value - written.claimed)
    named = note if evidence in ("marked", "hundred") else None
    if natural_off <= tolerance:
        return natural, None
    if other_off <= tolerance:
        return (other, named) if evidence != "none" else (natural, None)
    return (natural, None) if natural_off <= other_off else (other, named)


def points_would_fit(value: Num, written: Written) -> bool:
    """Whether a `%` result read as percentage points fits (used to refuse a guess)."""
    return written.percent and abs(value.value - written.claimed) <= written.tolerance


def ratio_fits(value: Num, written: Written) -> bool:
    """Whether a `%` result read as the ratio × 100 fits."""
    return written.percent and abs(value.value * 100 - written.claimed) <= written.tolerance


def judge(
    value: Num,
    written: Written,
    locale: Locale,
    rounding: Rounding,
    *,
    evidence: Evidence,
    trace: Trace | None,
) -> Verdict:
    """Compare a computed value with a written result (spec 6 B)."""
    reading: Reading
    correct = value
    assumed: str | None = None
    half = Fraction(1, 2 * 10**written.places)
    if written.percent:
        reading = "percent"
        correct, assumed = _percent(value, written, evidence)
        if correct is not value and trace is not None:
            trace.add("multiply", [value, Num(_HUNDRED)], correct, note="ratio to percent")
        in_written_units = correct.value
    elif written.scale == 1:
        reading = "plain"
        in_written_units = value.value
    else:
        scale = written.scale
        as_units = abs(value.value - written.claimed) / scale  # distance in scale units
        as_scaled = abs(value.value - written.number)
        if as_units > half and as_scaled > half:  # neither fits: the nearer magnitude, so a
            as_units = abs(abs(value.value) - abs(written.claimed)) / scale  # sign slip keeps
            as_scaled = abs(abs(value.value) - abs(written.number))  # its scale (fix-2 I3)
        if as_units <= half or (as_scaled > half and as_units <= as_scaled):
            reading = "units"
            in_written_units = value.value / scale
        else:
            reading = "scaled"
            correct = Num(value.value * scale, value.exact)
            in_written_units = value.value
            if trace is not None:
                trace.add(
                    "multiply",
                    [value, Num(Fraction(scale))],
                    correct,
                    note=f"the operands are read as already in `{written.scale_word}`",
                )
    claimed, tolerance = written.claimed, written.tolerance
    right = abs(correct.value - claimed) <= tolerance
    exactly = correct.exact and correct.value == claimed
    reason = None
    if right and not exactly and not keeps_enough(in_written_units, written):
        right, reason = False, COARSE
    if trace is not None:
        note = f"allowed difference {canonical(tolerance)}"
        if reason is not None:
            note += f"; {reason}: fewer than {written.digits_needed} significant digits kept"
        trace.add("compare", [correct, Num(claimed)], "right" if right else "wrong", note=note)
    suggested = None if right else _suggest(in_written_units, written, locale, rounding)
    return Verdict(right, reading, claimed, correct, tolerance, suggested, assumed, reason)


_COARSE_SENTENCE: dict[str, str] = {
    "en": "{written} is rounded too coarsely",
    "ru": "{written} — слишком грубое округление",
    "kk": "{written} — тым өрескел дөңгелектеу",
    "az": "{written} — həddən artıq kobud yuvarlaqlaşdırma",
}

# locales whose sentence puts the two numbers side by side (`{correct}, {written} емес`): a comma
# decimal there must not sit next to the comma between them, so a `;` takes its place
_NUMBER_FIRST = frozenset({"kk", "az"})

_TEMPLATES: dict[str, tuple[str, str]] = {
    "en": ("{expression} {eq} {correct}, not {written}", "; write {suggested}"),
    "ru": ("{expression} {eq} {correct}, а не {written}", "; следует писать {suggested}"),
    "kk": ("{expression} {eq} {correct}, {written} емес", "; {suggested} деп жазыңыз"),
    "az": ("{expression} {eq} {correct}, {written} deyil", "; {suggested} yazın"),
}


def correction(
    expression: str,
    written_text: str,
    written: Written,
    verdict: Verdict,
    locale: Locale,
    rounding: Rounding,
) -> str:
    """One correction sentence in `locale` for a wrong result."""
    quantity = verdict.correct.value
    if verdict.reading in ("units", "scaled"):
        quantity = quantity / written.scale
    shown = render(Num(quantity, verdict.correct.exact), locale, None, rounding)
    number, exact = shown.value, shown.exact
    repeating = periodic(quantity) if written.period and verdict.correct.exact else None
    if repeating is not None:
        number, exact = repeating, True
    correct = styled(number, written, locale) + written.suffix()  # the author's notation
    head, tail = _TEMPLATES[locale]
    if verdict.reason == COARSE:
        coarse = _COARSE_SENTENCE[locale].format(written=written_text)
        sentence = f"{expression} {'=' if exact else '≈'} {correct}; {coarse}"
        if verdict.suggested is not None:
            sentence += tail.format(suggested=verdict.suggested)
        return sentence if sentence.endswith(".") else sentence + "."
    if locale in _NUMBER_FIRST and ("," in correct or "," in written_text):
        head = head.replace("}, {", "}; {")  # a comma decimal must not sit next to a comma
    sentence = head.format(
        expression=expression, eq="=" if exact else "≈", correct=correct, written=written_text
    )
    if verdict.suggested is not None and verdict.suggested != correct:
        sentence += tail.format(suggested=verdict.suggested)
    return sentence if sentence.endswith(".") else sentence + "."


_LINK: dict[str, str] = {
    "en": "{written} = {correct}, not {expression}",
    "ru": "{written} = {correct}, а не {expression}",
    "kk": "{written} = {correct}, {expression} емес",
    "az": "{written} = {correct}, {expression} deyil",
}


def link_correction(
    link: str,
    expression: str,
    written_text: str,
    written: Written,
    verdict: Verdict,
    locale: Locale,
) -> str:
    """The correction of a chain link whose left side is one number: `4 ≠ 5.` between two
    numbers, `2 × 101 = 202, а не 200.` when the right side is the calculation."""
    if link == "numbers":
        return f"{expression} ≠ {written_text}."
    shown = render(Num(verdict.claimed), locale, None, "half_up")
    head = _LINK[locale]
    if locale in _NUMBER_FIRST and ("," in shown.formatted or "," in expression):
        head = head.replace("}, {", "}; {")
    sentence = head.format(
        written=written_text, correct=shown.formatted, expression=expression
    ).replace(" = ", " = " if shown.exact else " ≈ ", 1)
    return sentence if sentence.endswith(".") else sentence + "."
