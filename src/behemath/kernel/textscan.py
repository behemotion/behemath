"""The free-text lexer of `check` (spec 6 B, 5.2.1).

One left-to-right pass with a bounded look-ahead at each position, so the time is linear in the
text. It reads only what a stated calculation can hold: numbers (with a scale word, a percent
sign or word, a glued unit, a superscript power), the operators `+ − × · ⋅ ∙ / ÷ ^`, a hyphen as
minus or sign, a dash as a possible minus, a standalone `x`/`х` between operands, parentheses
and `=`, `≈`, `~`. Words are WORD tokens (names, units, function names). Markdown emphasis and
currency signs are skipped, links and e-mail addresses are skipped whole. Dates, times, list
numbering, version numbers and digits inside names never become numbers. What may be an
operator but cannot be read with certainty (` : `, `**` between digits, an unknown mathematical
sign) is kept as a token that makes the calculation around it unchecked.

Before reading, soft hyphens and zero-width characters are dropped, and the characters that
group digits (any space-class character, `'`, `’`) are read as one grouping space; token offsets
are always offsets into the text as given.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, replace
from enum import Enum
from fractions import Fraction

from behemath.kernel.claims import Written, decimal_places, notation, read_suffix
from behemath.kernel.errors import InvalidInput
from behemath.kernel.numbers import SPACES, Locale, scan_number


class Kind(Enum):
    NUM = "NUM"  # a readable number
    BAD = "BAD"  # a number that cannot be read without guessing (an ambiguous comma)
    OP = "OP"  # + - * / ^, or an operator that cannot be read (`message` says why)
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    EQ = "EQ"  # = ≈ ~
    WORD = "WORD"
    RANGE = "RANGE"  # a dash or hyphen between digits with no space
    LABEL = "LABEL"  # digits that are not a number: a date, a time, a list number, a version
    BREAK = "BREAK"  # punctuation and anything else that ends a calculation
    NL = "NL"  # line breaks (`lines` of them)
    ODD = "ODD"  # a mathematical sign behemath does not read (`±`, `≠`)
    ROOT = "ROOT"  # `√` before an operand
    SEP = "SEP"  # `;` or `, ` between the arguments of a function call


@dataclass(frozen=True)
class TextToken:
    kind: Kind
    start: int
    end: int
    op: str = ""  # OP only: one of + - * / ^
    value: Fraction | None = None  # NUM only: the operand value (number × scale, / 100 for %)
    written: Written | None = None  # NUM only: the number as written (unsigned)
    first_group: Fraction | None = None  # NUM only: the digits before a grouping space
    ranged: bool = False  # NUM only: one end of a range such as `10–15`
    message: str = ""  # BAD: why; OP: why the operator cannot be read
    hint: str | None = None  # BAD, OP
    doubt: str = ""  # NUM: why a calculation using this number cannot be judged
    rest: Fraction | None = None  # NUM: the value without its first digit group
    exponent: int | None = None  # NUM: a superscript power (`5²`)
    unit: bool = False  # NUM: a unit is glued to it; WORD: a known unit
    dash: bool = False  # OP: an en or em dash read as a minus
    infix: bool = False  # OP: a dash with spaces around it (never a sign)
    lines: int = 0  # NL: how many line breaks
    suffix: str = ""  # NUM: unknown letters glued to it (`5G`): judged only when shared
    bang: bool = False  # NUM: a `!` follows (a factorial, or punctuation after a result)
    display: str = ""  # how the token is shown in an expression, when not as written
    currency: str = ""  # NUM: the currency sign written directly before it


DIGITS = "0123456789"
BLANKS = SPACES + "\t"
CURRENCY = "$€£₽₸₼¥"
# soft hyphen, zero-width characters, and the invisible marks of text direction
IGNORABLE = "\u00ad\u200b\u200c\u200d\u2060\ufeff\u200e\u200f\u202a\u202b\u202c\u202d\u202e"
GROUPING = SPACES + "\u2007'’"  # characters that group digits (figure space, apostrophes)
MAX_FACTORIAL = 1000
MAX_E = 1000  # the largest exponent of a number in e-notation
_GENITIVE = (
    *("ның", "нің", "дың", "дің", "тың", "тің"),  # kk `250 000-ның 12 %-ы`
    *("in", "ın", "un", "ün", "nin", "nın", "nun", "nün"),  # az `250 000-in 12 %-i`
)
_POSSESSIVE = ("ы", "і", "сы", "сі", "i", "ı", "u", "ü", "si", "sı", "su", "sü")
TIMES = "xXхХ"  # Latin x, X and Cyrillic х, Х
SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_OPERATORS = {
    "+": "+",
    "−": "-",
    "*": "*",
    "×": "*",
    "·": "*",
    "⋅": "*",
    "∙": "*",
    "∗": "*",
    "/": "/",
    "∕": "/",
    "÷": "/",
    "^": "^",
}
_DASHES = "–—"  # en dash, em dash
_WHITESPACE = BLANKS + "\n\r"
# Units recognised glued to a number (`5кг`) or as a word between a result and `(`.
UNITS = frozenset(
    {
        "тн", "тонн", "тонна", "тонны", "тонне", "тонну",
        "кг", "г", "т", "ц", "м", "км", "см", "мм", "дм", "га", "л", "мл", "ч", "мин", "с",
        "сек", "сут", "шт", "руб", "тг", "тнг", "коп", "м²", "м³", "км²", "см²", "см³",
        "квт", "мвт", "гкал", "кал", "ккал", "кв", "куб", "чел", "ед", "дн", "мес", "лет",
        "kg", "g", "t", "m", "km", "cm", "mm", "ha", "l", "ml", "h", "hr", "hrs", "min", "s",
        "sec", "pcs", "pc", "kw", "kwh", "mw", "mwh", "lb", "lbs", "oz", "ft", "usd", "eur",
        "kzt", "rub", "m²", "m³", "km²", "°", "°c", "°f",
        "ton", "kq", "sm", "dəq", "san", "saat", "gün", "ədəd", "manat", "azn", "qəp", "kvt",
    }
)  # fmt: skip
_COMPOUND = "compound scale"
_COMPOUND_HINT = "write the number in one form, e.g. `2,1 млн` or `2 100 000`"


def _run(text: str, pos: int, chars: str) -> int:
    """The end of the run of `chars` starting at `pos`."""
    while pos < len(text) and text[pos] in chars:
        pos += 1
    return pos


def _digits(text: str, pos: int) -> int:
    return _run(text, pos, DIGITS)


def _special_end(text: str, pos: int, line_start: bool) -> int | None:
    """If the digits at `pos` start a list number, a time or a date, the end of it."""
    size = len(text)
    first = _digits(text, pos)
    count = first - pos
    if (
        line_start
        and count <= 3
        and text[first : first + 1] in (".", ")")
        and (first + 1 == size or text[first + 1] in BLANKS)
    ):
        return first + 1  # list numbering: `1.` or `2)` at the start of a line
    if text[first : first + 1] == ":" and text[first + 1 : first + 2] in tuple(DIGITS):
        end = first
        while text[end : end + 1] == ":" and text[end + 1 : end + 2] in tuple(DIGITS):
            end = _digits(text, end + 1)
        return end  # a time `10:30` or `10:30:15`, a ratio `3:1`
    if count in (1, 2):
        for mark in "./":
            if text[first : first + 1] != mark:
                continue
            second = _digits(text, first + 1)
            if not 1 <= second - first - 1 <= 2 or text[second : second + 1] != mark:
                continue
            third = _digits(text, second + 1)
            if third - second - 1 in (2, 4):
                return third  # a date `14.12.2026`, `14/12/26`
    return None


def _word_end(text: str, pos: int) -> int:
    """A word: letters, digits and `_`, joined by `-`, `'` or `.` to more of them (`Ту-154`,
    `v1.2.3`), or by `/` between letters (`км/ч`, `т/м³`); an abbreviation's final dot
    (`руб.`) belongs to it."""
    size = len(text)
    end = pos
    while end < size:
        ch = text[end]
        nxt = text[end + 1] if end + 1 < size else ""
        joined = ch in "-'." and nxt.isalnum()
        joined = joined or (ch == "/" and nxt.isalpha() and end > pos and text[end - 1].isalpha())
        if not (ch.isalnum() or ch == "_" or joined):
            break
        end += 1
    if text[end : end + 1] == ".":
        end += 1
    return end


def _next_visible(text: str, pos: int) -> str:
    pos = _run(text, pos, BLANKS)
    return text[pos : pos + 1]


def _previous_visible(text: str, pos: int) -> str:
    pos -= 1
    while pos >= 0 and text[pos] in BLANKS:
        pos -= 1
    return text[pos] if pos >= 0 else ""


def _times_follows(text: str, pos: int) -> bool:
    """Whether the `x`/`х` at `pos` stands alone and a digit or `(` comes next."""
    if text[pos] not in TIMES:
        return False
    after = text[pos + 1 : pos + 2]
    if after and (after.isalpha() or after == "_"):
        return False
    following = _run(text, pos + 1, BLANKS + CURRENCY)  # `3x $20`
    return text[following : following + 1] != "" and (
        text[following] in DIGITS or text[following] == "("
    )


def _is_times(text: str, pos: int, previous: TextToken | None) -> bool:
    """A standalone `x`/`х` after an operand and before a digit or `(` multiplies."""
    if previous is None or previous.kind not in (Kind.NUM, Kind.RPAREN):
        return False
    return _times_follows(text, pos)


def _bad_end(text: str, pos: int) -> int:
    """The end of an unreadable number: digits, commas, dots and single grouping spaces."""
    end = pos
    size = len(text)
    while end < size:
        ch = text[end]
        digit_next = text[end + 1 : end + 2] in tuple(DIGITS)
        if ch in DIGITS or (ch in ",." + SPACES and digit_next):
            end += 1
        else:
            break
    return end


def _is_unit(word: str) -> bool:
    return word.lower().rstrip(".") in UNITS


def _superscript(text: str, pos: int) -> tuple[int | None, int]:
    end = _run(text, pos, SUPERSCRIPTS)
    if end == pos:
        return None, pos
    return int("".join(str(SUPERSCRIPTS.index(ch)) for ch in text[pos:end])), end


def _periodic(text: str, end: int, body: str, locale: Locale) -> tuple[int, str] | None:
    """A period in parentheses after a decimal (`0,(6)`, `0.1(6)`): its end and its digits."""
    marks = "." if locale == "en" else ".,"
    start = end
    if text[end : end + 1] in tuple(marks) and text[end + 1 : end + 2] == "(":
        if any(m in body for m in marks):
            return None  # `1,5,(3)`
        start = end + 1
    elif text[end : end + 1] != "(" or not any(m in body for m in marks):
        return None
    stop = _digits(text, start + 1)
    if not 1 <= stop - start - 1 <= 12 or text[stop : stop + 1] != ")":
        return None
    return stop + 1, text[start + 1 : stop]


def _e_notation(text: str, end: int) -> tuple[int, int] | None:
    """`3,2e5`, `1.5E-3`: the end and the exponent; None when no exponent follows."""
    if text[end : end + 1] not in ("e", "E"):
        return None
    at = end + 1
    sign = 1
    if text[at : at + 1] in ("+", "-", "−"):
        sign = -1 if text[at] != "+" else 1
        at += 1
    stop = _digits(text, at)
    if (
        stop == at
        or stop - at > 6
        or (stop < len(text) and (text[stop].isalpha() or text[stop] == "_"))
    ):
        return None
    return stop, sign * int(text[at:stop])


def _number(
    text: str, pos: int, locale: Locale, raw: str, in_call: bool = False
) -> tuple[TextToken, int]:
    """The token for the number starting at the digit `text[pos]`, and where it ends. `raw` is
    the text before grouping characters were made plain spaces (for the author's notation)."""
    size = len(text)
    try:
        number, end = scan_number(text, pos, locale, in_call=in_call)
    except InvalidInput as exc:
        end = _bad_end(text, pos)
        return TextToken(Kind.BAD, pos, end, message=exc.message, hint=exc.hint), end
    body_end = end
    places = decimal_places(text[pos:end], locale)
    period = ""
    doubt = ""
    periodic = _periodic(text, end, text[pos:end], locale)
    if periodic is not None:
        end, period = periodic
        shift = 10**places
        repeat = Fraction(int(period), (10 ** len(period) - 1) * shift)
        number = number + repeat
    elif text[end : end + 1] in (".", ",") and text[end + 1 : end + 2] in tuple(DIGITS):
        end = _run(text, end, DIGITS + ",.")  # `1.2.3`: a version, not a number
        return TextToken(Kind.LABEL, pos, end), end
    else:
        exponent_e = _e_notation(text, end)
        if exponent_e is not None:
            end, power = exponent_e
            if abs(power) > MAX_E:
                doubt = "the exponent of the number is too large"
            else:
                number = number * Fraction(10) ** power
                places = max(0, places - power)
    bang = False
    if text[end : end + 1] == "!" and text[end + 1 : end + 2] != "=":
        bang, end = True, end + 1
    scale_word = ""
    suffix = read_suffix(text, end, locale)
    stop = suffix.end
    scale = suffix.scale
    if suffix.word:
        scale_word = suffix.word
    abbreviated = suffix.word and not suffix.percent and text[stop : stop + 1] == "."
    if abbreviated and text[stop + 1 : stop + 2] not in tuple(DIGITS):
        stop += 1  # `5 тыс.`: the abbreviation's dot
        scale_word += "."
    if suffix.doubt:
        doubt = suffix.doubt
    if suffix.percent and text[stop : stop + 1] == "-":
        letters = _letters(text, stop + 1)
        if text[stop + 1 : letters].lower() in _POSSESSIVE:
            stop = letters  # kk `12 %-ы`
    unit = False
    glued_suffix = ""
    after = text[stop : stop + 1]
    if after == "M" and stop == end and not text[stop + 1 : stop + 2].isalpha():
        # `1.2M`: million in English, or after a currency sign; elsewhere a guess
        stop += 1
        if locale == "en" or text[pos - 1 : pos] in tuple(CURRENCY):
            scale, scale_word = 10**6, "M"
        else:
            doubt = "`M` after a number may mean million or a unit"
        after = text[stop : stop + 1]
    elif after == "°":
        stop = (
            _run(text, stop + 1, "CFcf") if text[stop + 1 : stop + 2] in tuple("CFcf") else stop + 1
        )
        unit, after = True, text[stop : stop + 1]
    genitive = after == "-" and _genitive_end(text, stop) is not None
    glued = after.isalpha() or (after == "_" and not text.startswith("__", stop))
    glued = glued or (
        after == "-" and stop + 1 < size and text[stop + 1].isalpha() and not genitive
    )
    if glued and not _times_follows(text, stop):
        word_end = _word_end(text, stop)
        if after.isalpha() and text[stop:word_end].rstrip(".") in UNITS:  # case as listed
            unit, stop = True, word_end  # `5кг`, `446 400т`: the number, its unit ignored
        elif after.isalpha() and text[stop:word_end].isalpha():
            glued_suffix, stop = text[stop:word_end], word_end  # `5G`, `3D`: unit or name?
        else:
            word_end = _word_end(text, pos)
            return TextToken(Kind.WORD, pos, word_end), word_end  # `20-й`, `5_a`
    if text[stop : stop + 1] == "/" and text[stop + 1 : stop + 2].isalpha():
        word_end = _word_end(text, stop + 1)
        if _is_unit(text[stop + 1 : word_end]):
            unit, stop = True, word_end  # `$4/kg`: a price per unit
    exponent, stop = _superscript(text, stop)
    first = _digits(text, pos)
    first_group: Fraction | None = None
    rest: Fraction | None = None
    multiplier = Fraction(scale) / (100 if suffix.percent else 1)
    if first < body_end and text[first] in SPACES and not period:
        first_group = Fraction(int(text[pos:first]))
        try:
            rest_number, rest_end = scan_number(text, first + 1, locale)
        except InvalidInput:
            rest_end = -1
        if rest_end == body_end:
            rest = rest_number * multiplier
    if suffix.word:
        compound = _compound_end(text, stop, locale)
        if compound > stop:
            doubt, stop = _COMPOUND, compound
    mark, group = notation(raw[pos:body_end], locale)
    written = Written(
        number,
        places,
        scale,
        scale_word,
        suffix.gap,
        suffix.percent,
        suffix.percent_gap,
        suffix.percent_word,
        mark,
        group,
        period=period,
        points=suffix.points,
    )
    token = TextToken(
        Kind.NUM,
        pos,
        stop,
        value=number * multiplier,
        written=written,
        first_group=first_group,
        doubt=doubt,
        rest=rest,
        exponent=exponent,
        unit=unit,
        suffix=glued_suffix,
        bang=bang,
    )
    return token, stop


def _letters(text: str, pos: int) -> int:
    while pos < len(text) and text[pos].isalpha():
        pos += 1
    return pos


def _genitive_end(text: str, pos: int) -> int | None:
    """The end of a kk or az genitive ending (`-ның`, `-in`) at `pos`, or None."""
    if text[pos : pos + 1] != "-":
        return None
    stop = _letters(text, pos + 1)
    return stop if text[pos + 1 : stop].lower() in _GENITIVE else None


def factorial(value: Fraction) -> Fraction | None:
    """`n!` for a whole n up to MAX_FACTORIAL; None otherwise."""
    if value.denominator != 1 or not 0 <= value <= MAX_FACTORIAL:
        return None
    return Fraction(math.factorial(int(value)))


def _compound_end(text: str, stop: int, locale: Locale) -> int:
    """After a number with a scale word: further numbers directly after it make one compound
    quantity (`2 млн 100 тыс`, `2 тыс. 500`); the end of the last of them, or `stop`."""
    end = stop
    while True:
        after = _run(text, end, BLANKS)
        if after == end or text[after : after + 1] not in tuple(DIGITS):
            return end
        try:
            _, number_end = scan_number(text, after, locale)
        except InvalidInput:
            return end
        suffix = read_suffix(text, number_end, locale)
        end = suffix.end
        if (
            suffix.word
            and text[end : end + 1] == "."
            and text[end + 1 : end + 2] not in tuple(DIGITS)
        ):
            end += 1
        if not suffix.word:
            return end


def _hyphen(text: str, pos: int) -> Kind | str:
    """A hyphen is a minus with blanks on both sides, a sign before a digit or `(` when no
    letter, digit or `)` precedes it, a range between digits; otherwise it ends a
    calculation."""
    before = text[pos - 1] if pos > 0 else "\n"
    after = text[pos + 1 : pos + 2]
    if before in BLANKS and after != "" and after in BLANKS:
        return "-"
    if after != "" and (after in DIGITS or after == "("):
        if before in DIGITS and after != "(":
            return Kind.RANGE
        if not before.isalnum() and before != ")":
            return "-"
    return Kind.BREAK


def _dash(text: str, pos: int) -> TextToken:
    """An en or em dash: with spaces around it a possible minus between operands; glued to a
    following digit or `(` after no letter or digit, a possible sign; otherwise a range or a
    separator."""
    before = text[pos - 1] if pos > 0 else "\n"
    after = text[pos + 1 : pos + 2]
    if before in _WHITESPACE and after != "" and after in BLANKS:
        return TextToken(Kind.OP, pos, pos + 1, op="-", dash=True, infix=True)
    if after != "" and (after in DIGITS or after == "(") and not before.isalnum() and before != ")":
        return TextToken(Kind.OP, pos, pos + 1, op="-", dash=True)
    return TextToken(Kind.RANGE, pos, pos + 1)


def _between_operands(text: str, pos: int, end: int) -> bool:
    before = _previous_visible(text, pos)
    after = _next_visible(text, end)
    return (
        before != ""
        and (before in DIGITS or before == ")")
        and after != ""
        and (after in DIGITS or after == "(")
    )


def _skipped(text: str) -> dict[int, int]:
    """Links (`scheme://…`, `www.…`) and e-mail addresses: start -> end, each up to the next
    whitespace. One pass: each run of non-space characters is examined at most once."""
    regions: dict[int, int] = {}
    size = len(text)
    searched = 0
    markers = ("://", "www.", "@")
    found = [text.find(m) for m in markers]  # the next occurrence of each marker
    while searched < size:
        for index, marker in enumerate(markers):
            if 0 <= found[index] < searched:
                found[index] = text.find(marker, searched)
        hits = [i for i in found if i >= 0]
        if not hits:
            break
        hit = min(hits)
        start = hit
        while start > 0 and text[start - 1] not in _WHITESPACE:
            start -= 1
        end = hit
        while end < size and text[end] not in _WHITESPACE:
            end += 1
        run = text[start:end]
        begin = -1
        scheme = run.find("://")
        if scheme > 0 and run[scheme - 1].isalpha():
            begin = scheme - 1
            while begin > 0 and (run[begin - 1].isalnum() or run[begin - 1] in "+.-"):
                begin -= 1
        elif (www := run.find("www.")) >= 0 and (www == 0 or not run[www - 1].isalnum()):
            begin = www
        elif (
            (at := run.find("@")) > 0
            and run[at - 1].isalnum()
            and run[at + 1 : at + 2].isalnum()
            and "." in run[at + 1 :]
        ):
            begin = at - 1
            while begin > 0 and (run[begin - 1].isalnum() or run[begin - 1] in "._%+-"):
                begin -= 1
        if begin >= 0:
            stop = len(run)
            while stop > begin and run[stop - 1] in ".,;:!?)»\"'":
                stop -= 1
            regions[start + begin] = start + stop
        searched = end + 1
    return regions


def _prepare(text: str) -> tuple[str, str, list[int] | None]:
    """The text the scanner reads (ignorable characters dropped, digit grouping made plain
    spaces), the same text with the grouping as written, and where each character of it stands
    in `text` (None when nothing was dropped)."""
    where: list[int] | None = None
    clean = text
    if any(ch in text for ch in IGNORABLE):
        where = [i for i, ch in enumerate(text) if ch not in IGNORABLE]
        clean = "".join(text[i] for i in where)
        where.append(len(text))
    if not any(ch in clean for ch in GROUPING if ch != " "):
        return clean, clean, where
    chars = list(clean)
    size = len(clean)
    for i, ch in enumerate(clean):
        if (
            ch in GROUPING
            and ch != " "
            and i > 0
            and clean[i - 1] in DIGITS
            and i + 4 <= size
            and clean[i + 1 : i + 4].isdigit()
            and clean[i + 1 : i + 4].isascii()
            and (i + 4 == size or clean[i + 4] not in DIGITS)
        ):
            chars[i] = " "
    return "".join(chars), clean, where


def _calls(text: str) -> dict[int, bool]:
    """Each `(` that opens a function call (a word glued to it): whether `;` separates its
    arguments. One pass over the text."""
    calls: dict[int, bool] = {}
    stack: list[int] = []
    for pos, ch in enumerate(text):
        if ch == "(":
            stack.append(pos)
            if pos > 0 and (text[pos - 1].isalpha() or text[pos - 1] in DIGITS + "_"):
                start = pos - 1
                while start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
                    start -= 1
                if text[start].isalpha():
                    calls[pos] = False
        elif ch == ")" and stack:
            stack.pop()
        elif ch == ";" and stack and stack[-1] in calls:
            calls[stack[-1]] = True
        elif ch == "\n":
            stack.clear()
    return calls


def _emoji(ch: str) -> bool:
    return unicodedata.category(ch) in ("So", "Sk") and ch not in "^`"


def scan_text(text: str, locale: Locale) -> list[TextToken]:
    """Split free text into tokens. Ranged numbers are marked; nothing is evaluated. Offsets
    are into `text` as given."""
    read, raw, where = _prepare(text)
    tokens = _scan(read, raw, locale)
    if where is None:
        return tokens
    out: list[TextToken] = []
    for token in tokens:
        start = where[token.start]
        end = where[token.end - 1] + 1 if token.end > token.start else start
        out.append(replace(token, start=start, end=end))
    return out


def _scan(text: str, raw: str, locale: Locale) -> list[TextToken]:
    tokens: list[TextToken] = []
    size = len(text)
    pos = 0
    line_start = True
    push = tokens.append
    skipped = _skipped(text)
    calls = _calls(text)
    open_calls: list[bool | None] = []  # per open `(`: None, or a call and whether `;` is used
    braces: list[str] = []  # LaTeX `\frac{…}{…}` groups
    while pos < size:
        ch = text[pos]
        previous = tokens[-1] if tokens else None
        if pos in skipped:
            push(TextToken(Kind.BREAK, pos, skipped[pos]))
            pos = skipped[pos]
            line_start = False
            continue
        if ch in "\n\r":
            end, lines = pos, 0
            while end < size and text[end] in _WHITESPACE:
                if text[end] == "\n" or (text[end] == "\r" and text[end + 1 : end + 2] != "\n"):
                    lines += 1
                end += 1
            push(TextToken(Kind.NL, pos, end, lines=lines))
            pos = end
            line_start = True
            open_calls.clear()
            continue
        if ch in BLANKS:
            pos += 1
            continue
        if ch in CURRENCY:
            pos += 1
            if pos < size and text[pos] in DIGITS:
                token, pos = _number(text, pos, locale, raw, _in_call(open_calls))
                push(replace(token, currency=ch) if token.kind is Kind.NUM else token)
                line_start = False
            continue
        if ch == "*" and line_start and text[pos + 1 : pos + 2] in tuple(BLANKS):
            pos += 1  # a markdown bullet
            continue
        if ch == "*" and text.startswith("**", pos):
            end = _run(text, pos, "*")
            if end - pos == 2 and _ambiguous_power(text, pos, end):
                push(
                    TextToken(
                        Kind.OP,
                        pos,
                        end,
                        op="^",
                        message="`**` is ambiguous",
                        hint="write a power as `^`, or a product as `×`",
                    )
                )
            pos = end  # otherwise markdown emphasis
            continue
        if ch == "_" and text.startswith("__", pos):
            pos = _run(text, pos, "_")
            continue
        if ch == "~" and text.startswith("~~", pos):
            pos = _run(text, pos, "~")  # strikethrough
            continue
        at_line_start, line_start = line_start, False
        if ch in DIGITS:
            special = _special_end(text, pos, at_line_start)
            if special is not None:
                push(TextToken(Kind.LABEL, pos, special))
                pos = special
                continue
            token, pos = _number(text, pos, locale, raw, _in_call(open_calls))
            push(token)
            genitive = _genitive_end(text, pos) if token.kind is Kind.NUM else None
            if genitive is not None and _next_visible(text, genitive) in tuple(DIGITS):
                push(TextToken(Kind.OP, pos, genitive, op="*"))  # kk `250 000-ның 12 %-ы`
                pos = genitive
        elif ch in TIMES and _is_times(text, pos, previous):
            push(TextToken(Kind.OP, pos, pos + 1, op="*"))
            pos += 1
        elif ch.isalpha():
            end = _word_end(text, pos)
            if _percent_of(text, pos, end, previous):
                push(TextToken(Kind.OP, pos, end, op="*"))  # `20 % от 150`, `20% of 150`
            else:
                push(TextToken(Kind.WORD, pos, end, unit=_is_unit(text[pos:end])))
            pos = end
        elif ch == "\\" and text[pos + 1 : pos + 2].isalpha():
            pos = _latex(text, pos, tokens, braces)
        elif ch == "-":
            meaning = _hyphen(text, pos)
            if isinstance(meaning, Kind):
                push(TextToken(meaning, pos, pos + 1))
            else:
                push(TextToken(Kind.OP, pos, pos + 1, op=meaning))
            pos += 1
        elif ch in _OPERATORS:
            push(TextToken(Kind.OP, pos, pos + 1, op=_OPERATORS[ch]))
            pos += 1
        elif ch in _DASHES:
            push(_dash(text, pos))
            pos += 1
        elif ch == "(":
            open_calls.append(calls.get(pos))
            push(TextToken(Kind.LPAREN, pos, pos + 1))
            pos += 1
        elif ch == ")":
            if open_calls:
                open_calls.pop()
            exponent, end = _superscript(text, pos + 1)
            push(TextToken(Kind.RPAREN, pos, end, exponent=exponent))  # `(2 · 3)²`
            pos = end
        elif ch in "=≈~":
            push(TextToken(Kind.EQ, pos, pos + 1))
            pos += 1
        elif ch == "√":
            push(TextToken(Kind.ROOT, pos, pos + 1))
            pos += 1
        elif (ch == ";" or (ch == "," and text[pos + 1 : pos + 2] in tuple(BLANKS))) and (
            open_calls and open_calls[-1] is not None
        ):
            push(TextToken(Kind.SEP, pos, pos + 1))
            pos += 1
        elif ch == ":" and _spaced(text, pos) and _between_operands(text, pos, pos + 1):
            push(
                TextToken(
                    Kind.OP,
                    pos,
                    pos + 1,
                    op="/",
                    message="`:` is ambiguous; write ÷ or /",
                    hint="`:` may be a division, a ratio or a time",
                )
            )
            pos += 1
        elif ch == "}" and braces:
            pos = _close_brace(text, pos, tokens, braces)
        elif ch != "|" and unicodedata.category(ch) == "Sm":
            push(TextToken(Kind.ODD, pos, pos + 1))
            pos += 1
        elif _emoji(ch):
            end = pos + 1
            while end < size and (
                _emoji(text[end]) or unicodedata.category(text[end]) in ("Mn", "Me")
            ):
                end += 1
            push(TextToken(Kind.WORD, pos, end, unit=True))  # read like a unit word
            pos = end
        else:
            push(TextToken(Kind.BREAK, pos, pos + 1))
            pos += 1
    for index, token in enumerate(tokens):
        if token.kind is Kind.OP and token.op == "*" and _genitive_end(text, token.start):
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            form = following.written if following is not None else None
            if form is None or not form.percent:
                tokens[index] = TextToken(Kind.WORD, token.start, token.end)
        if token.kind is not Kind.RANGE or index == 0 or index + 1 == len(tokens):
            continue
        left, right = tokens[index - 1], tokens[index + 1]
        if left.kind is Kind.NUM and right.kind is Kind.NUM:
            tokens[index - 1] = replace(left, ranged=True)
            tokens[index + 1] = replace(right, ranged=True)
    return tokens


def _in_call(open_calls: list[bool | None]) -> bool:
    """Inside a call whose arguments are not separated by `;`, a comma between digits is
    ambiguous (spec 5.2.1)."""
    return bool(open_calls) and open_calls[-1] is False


_LATEX_OPS = {"times": "*", "cdot": "*", "div": "/"}


def _latex(text: str, pos: int, tokens: list[TextToken], braces: list[str]) -> int:
    """A LaTeX command: `\\times`, `\\cdot`, `\\div` are operators, `\\frac{a}{b}` is a
    quotient; any other command ends a calculation."""
    end = _letters(text, pos + 1)
    name = text[pos + 1 : end]
    if name in _LATEX_OPS:
        tokens.append(TextToken(Kind.OP, pos, end, op=_LATEX_OPS[name], display=_LATEX_OPS[name]))
        return end
    if name == "frac" and text[end : end + 1] == "{":
        tokens.append(TextToken(Kind.LPAREN, pos, end, display="("))
        tokens.append(TextToken(Kind.LPAREN, end, end + 1, display="("))
        braces.append("numerator")
        return end + 1
    tokens.append(TextToken(Kind.BREAK, pos, end))
    return end


def _close_brace(text: str, pos: int, tokens: list[TextToken], braces: list[str]) -> int:
    part = braces.pop()
    tokens.append(TextToken(Kind.RPAREN, pos, pos + 1, display=")"))
    if part == "numerator" and text[pos + 1 : pos + 2] == "{":
        tokens.append(TextToken(Kind.OP, pos + 1, pos + 1, op="/", display="/"))
        tokens.append(TextToken(Kind.LPAREN, pos + 1, pos + 2, display="("))
        braces.append("denominator")
        return pos + 2
    if part == "denominator":
        tokens.append(TextToken(Kind.RPAREN, pos + 1, pos + 1, display=")"))
    return pos + 1


def _ambiguous_power(text: str, pos: int, end: int) -> bool:
    """`**` between a digit and a digit, glued (`2**3`) or with spaces on both sides (`2 ** 10`,
    which is no markdown emphasis either)."""
    before = text[pos - 1 : pos]
    after = text[end : end + 1]
    if before in tuple(DIGITS + ")") and after in tuple(DIGITS + "("):
        return True
    return before in tuple(BLANKS) and after in tuple(BLANKS) and _between_operands(text, pos, end)


def _percent_of(text: str, pos: int, end: int, previous: TextToken | None) -> bool:
    """`от` / `of` right after a percent and before a number: the percent of that number."""
    if text[pos:end].lower() not in ("от", "of"):
        return False
    if previous is None or previous.kind is not Kind.NUM or previous.written is None:
        return False
    following = _next_visible(text, end)
    return previous.written.percent and following != "" and following in DIGITS


def _spaced(text: str, pos: int) -> bool:
    """Blanks on both sides of the character at `pos` (` : `, not `п. 3.2: 400`)."""
    return text[pos - 1 : pos] in tuple(BLANKS) and text[pos + 1 : pos + 2] in tuple(BLANKS)
