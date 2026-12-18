"""Reading rows: field paths, keys, numeric cells and the record of skipped cells (spec 6 C)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Final

from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.expr.evaluate import check_size
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Locale, Num, canonical, parse_number, scan_number
from behemath.kernel.trace import Trace

Row = Mapping[str, object]

CELLS_PER_ROW: Final = 4  # cells read per call may be at most CELLS_PER_ROW × max_rows
_KEY_EXPONENT: Final = 1000  # a numeric key is at most about this many digits long
_EXAMPLE_CHARS: Final = 40
_CELL_DIGITS: Final = 1000  # a table cell has at most this many significant digits ...
_TEN_POWER: Final = 10**_CELL_DIGITS  # ... and lies within 10^±1000
_CELL_BITS: Final = 6700  # numerator and denominator of a cell stay below this many bits
_NAMES_SHOWN: Final = 10
_NUMERIC_RUN: Final = re.compile(r"[\s+\-−]*[0-9][0-9\s.,\u00a0\u202f]*")

Guard = Callable[[int], None]
"""Called with the number of figures the result will hold, once that is known and before
they are computed, so an oversized result is refused before it is built."""


def clip(text: str, limit: int = _EXAMPLE_CHARS) -> str:
    """A user value quoted in an error: cut to `limit` characters with `…`."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def name_list(names: Sequence[str], limit: int = _NAMES_SHOWN) -> str:
    """Field names for a hint: the first `limit`, each cut, then `… and N more`."""
    shown = ", ".join(clip(name) for name in names[:limit])
    more = len(names) - limit
    return f"{shown}, … and {more} more" if more > 0 else shown


def reject_repeats(names: Sequence[str]) -> None:
    """A field named twice in one list is a mistake, not a double count."""
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise InvalidInput(
                f"field `{clip(name)}` is listed twice", hint="name each field once in the list"
            )
        seen.add(name)


class _Missing:
    __slots__ = ()

    def __repr__(self) -> str:
        return "MISSING"


MISSING: Final = _Missing()


def lookup(row: Row, path: str) -> object:
    """The cell at `path`; a literal key wins over a dotted path; `MISSING` when absent."""
    if path in row:
        return row[path]
    node: object = row
    for part in path.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return MISSING
        node = node[part]
    return node


def check_rows(tables: Mapping[str, Sequence[Row]], limits: Limits) -> None:
    """Every table has a row and at most `max_rows` rows; the limit holds per table, so `diff`
    compares two full tables."""
    for name, rows in tables.items():
        if not rows:
            raise InvalidInput(f"`{name}` is empty", hint="pass at least one row")
    for name, rows in tables.items():
        if len(rows) > limits.max_rows:
            where = f" in `{name}`" if len(tables) > 1 else ""
            per = " per table" if len(tables) > 1 else ""
            raise LimitExceeded(
                "too many rows",
                hint=f"{len(rows)} rows given{where}; the limit is {limits.max_rows}{per}",
            )


def check_cells(cells: int, limits: Limits) -> None:
    """The call reads at most `CELLS_PER_ROW × max_rows` cells."""
    limit = CELLS_PER_ROW * limits.max_rows
    if cells > limit:
        raise LimitExceeded(
            "too many cells",
            hint=f"{cells} cells to read; the limit is {limit} ({CELLS_PER_ROW} × max_rows)",
        )


def require_field(rows: Sequence[Row], path: str, name: str = "rows") -> None:
    """A field that no row has is a mistake, not an empty result."""
    if any(lookup(row, path) is not MISSING for row in rows):
        return
    keys = list(rows[0]) if rows else []
    raise InvalidInput(
        f"field `{clip(path)}` is in no row of `{name}`",
        hint=f"fields of the first row: {name_list(keys)}"
        if keys
        else "the first row has no fields",
    )


def _number_key(value: float | Decimal) -> str | None:
    number = Decimal(repr(value)) if isinstance(value, float) else value
    if not number.is_finite() or abs(number.adjusted()) > _KEY_EXPONENT:
        return None
    return canonical(Fraction(number))


def _resolve(raw: object, path: str, row: int, name: str) -> object:
    """The value a key cell stands for (an object: its `name`, else `title`, else `id`)."""
    where = f"`{name}[{row}].{clip(path)}`"
    if raw is MISSING or raw is None:
        raise InvalidInput(
            f"`{name}[{row}]` has no value in `{clip(path)}`",
            hint="give every row a value in that field, or leave the row out",
        )
    if isinstance(raw, Mapping):
        for candidate in ("name", "title", "id"):
            if raw.get(candidate) is not None:
                return raw[candidate]
        raise InvalidInput(
            f"{where} is an object without name, title or id",
            hint=f"point the field at a plain value, e.g. `{clip(path)}.code`",
        )
    return raw


def _text_of(value: object, where: str) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float | Decimal):
        text = _number_key(value)
        if text is not None:
            return text
    raise InvalidInput(f"{where} is not a key", hint="a key is a string, a number or a boolean")


def key_text(raw: object, path: str, row: int, name: str = "rows") -> str:
    """A date or label value as text (spec 6 C: an object is keyed by its `name`, else
    `title`, else `id`)."""
    value = _resolve(raw, path, row, name)
    return _text_of(value, f"`{name}[{row}].{clip(path)}`")


def _plain_number(text: str, locale: Locale) -> Fraction | None:
    """`text` as a number when it is written as a plain one: an optional minus, then `0` or a
    non-zero digit first (no redundant leading zeros, no `+`, no scale word, no `%`, no
    spaces around it)."""
    body = text
    if not body or len(body) > _CELL_DIGITS + 100:
        return None
    negative = body[0] in "-−"
    if negative:
        body = body[1:]
    if not body or body[0] not in "0123456789":
        return None
    if body[0] == "0" and body[1:2].isdigit():
        return None
    try:
        value, end = scan_number(body, 0, locale)
    except (InvalidInput, ValueError):
        return None
    if end != len(body):
        return None
    return -value if negative else value


def key_id(
    raw: object, path: str, row: int, locale: Locale, name: str = "rows"
) -> tuple[tuple[str, str], str]:
    """What identifies a group or join key, and the text to show for it (as written).

    A number, or a string written as a plain number in `locale` (`_plain_number`), is
    identified by its canonical form (`1.5` ≡ `"1.50"`); a boolean is its own kind and never
    equals a string; any other string, such as `"007"` or `"+7"`, is identified exactly as
    written.
    """
    value = _resolve(raw, path, row, name)
    text = _text_of(value, f"`{name}[{row}].{clip(path)}`")
    if isinstance(value, bool):
        return ("b", text), text
    if isinstance(value, str):
        number = _plain_number(value, locale)
        if number is not None:
            return ("s", canonical(number)), text
    return ("s", text), text


def _too_large() -> LimitExceeded:
    return LimitExceeded(
        "a cell is too large for a table",
        hint=f"table cells are limited to {_CELL_DIGITS} digits; "
        "use calculate for one large number",
    )


def _check_cell(value: Fraction) -> None:
    """A cell lies within 10^±1000 and has about 1000 digits at most."""
    top, bottom = abs(value.numerator), value.denominator
    if top.bit_length() > _CELL_BITS or bottom.bit_length() > _CELL_BITS:
        raise _too_large()
    if top.bit_length() <= 3321 and bottom.bit_length() <= 3321:
        return  # below 2^3322 < 10^1000 and above 2^-3322 > 10^-1000
    if top >= bottom * _TEN_POWER or (top and top * _TEN_POWER < bottom):
        raise _too_large()


def _check_text(text: str) -> None:
    """Refuse a numeric-looking string far too long to be a table cell, without parsing it."""
    match = _NUMERIC_RUN.match(text)
    if match is None:
        return
    digits = "".join(c for c in match.group() if c.isdigit())
    if len(digits.lstrip("0")) > _CELL_DIGITS or len(digits) > 3 * _CELL_DIGITS:
        raise _too_large()


def _has_exponent(text: str, locale: Locale) -> bool:
    """A string `parse_number` reads is in e-notation when it is not a number without it."""
    try:
        parse_number(text, locale, exponent=False)
    except (InvalidInput, ValueError):
        return True
    return False


def read_number(raw: object, locale: Locale, limits: Limits) -> Fraction | str:
    """A numeric cell as a `Fraction`, or the reason it is skipped.

    A cell beyond 1000 digits or 10^±1000 is refused for the whole call, not skipped; a string
    in e-notation (`"1e1000"`) beyond that range is skipped as "not a number".
    """
    if raw is MISSING:
        return "missing"
    if raw is None:
        return "null"
    if isinstance(raw, bool):
        return "not a number"
    value: Fraction
    if isinstance(raw, int):
        if raw.bit_length() > _CELL_BITS:
            raise _too_large()
        value = Fraction(raw)
    elif isinstance(raw, float | Decimal):
        number = Decimal(repr(raw)) if isinstance(raw, float) else raw
        if not number.is_finite():
            return "not a number"
        if number.is_zero():
            return Fraction(0)
        digits = number.as_tuple().digits
        if abs(number.adjusted()) > _CELL_DIGITS or len(digits) > 3 * _CELL_DIGITS:
            raise _too_large()
        value = Fraction(number)
    elif isinstance(raw, str):
        if not raw.strip():
            return "empty"
        _check_text(raw)
        try:
            value = parse_number(raw, locale).value
        except InvalidInput as exc:
            return "ambiguous" if exc.message == "ambiguous comma" else "not a number"
        except ValueError:
            return "not a number"
        if _has_exponent(raw, locale):
            # before 0.1.4 a cell in e-notation was text and was skipped; one beyond what a
            # cell holds still is, and never fails the table
            try:
                _check_cell(value)
                check_size(value, limits)
            except LimitExceeded:
                return "not a number"
    else:
        return "not a number"
    _check_cell(value)
    check_size(value, limits)
    return value


def _example(raw: object) -> str | None:
    if raw is MISSING or raw is None:
        return None
    if isinstance(raw, str):
        return clip(raw)
    if isinstance(raw, bool):
        return "true" if raw else "false"
    if isinstance(raw, Mapping):
        return "{…}"
    if isinstance(raw, list):
        return "[…]"
    return str(raw)


@dataclass(frozen=True)
class SkipExample:
    row: int
    reason: str
    value: str | None


@dataclass
class FieldSkips:
    count: int = 0
    reasons: dict[str, int] = field(default_factory=dict)
    first: SkipExample | None = None


class SkipLog:
    """Skipped cells per field label, in the order they were first met."""

    def __init__(self) -> None:
        self.fields: dict[str, FieldSkips] = {}

    def add(self, label: str, row: int, reason: str, raw: object) -> None:
        skips = self.fields.setdefault(label, FieldSkips())
        skips.count += 1
        skips.reasons[reason] = skips.reasons.get(reason, 0) + 1
        if skips.first is None:
            skips.first = SkipExample(row, reason, _example(raw))

    def count(self, label: str) -> int:
        skips = self.fields.get(label)
        return 0 if skips is None else skips.count

    def note(self, label: str) -> str:
        skips = self.fields[label]
        reasons = ", ".join(f"{reason} ({n})" for reason, n in skips.reasons.items())
        noun = "row" if skips.count == 1 else "rows"
        return f"{skips.count} {noun} skipped: `{clip(label)}` is {reasons}"


def numeric_column(
    rows: Sequence[Row],
    path: str,
    locale: Locale,
    limits: Limits,
    skips: SkipLog,
    label: str | None = None,
) -> list[Fraction | None]:
    """The numeric cells of `path`, one per row; a skipped cell is `None` and is logged."""
    shown = label or path
    column: list[Fraction | None] = []
    for index, row in enumerate(rows):
        raw = lookup(row, path)
        got = read_number(raw, locale, limits)
        if isinstance(got, str):
            skips.add(shown, index, got, raw)
            column.append(None)
        else:
            column.append(got)
    return column


def require_numbers(column: Sequence[Fraction | None], label: str, skips: SkipLog) -> None:
    """A column with no number at all cannot be computed on."""
    if all(value is None for value in column):
        raise InvalidInput(
            f"`{clip(label)}` has no number in any row",
            hint=skips.note(label) if skips.count(label) else "the rows hold no value there",
        )


def trace_input(trace: Trace | None, counts: Mapping[str, int], skips: SkipLog) -> None:
    """The first stages of every table trace: rows read, then cells skipped per field."""
    if trace is None:
        return
    for name, count in counts.items():
        trace.add("read", [name], Num(Fraction(count)), note=f"{count} rows read from `{name}`")
    for label, skipped in skips.fields.items():
        trace.add("skip", [label], Num(Fraction(skipped.count)), note=skips.note(label))
