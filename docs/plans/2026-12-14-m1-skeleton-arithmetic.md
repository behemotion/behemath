# behemath M1 (skeleton + arithmetic) Implementation Plan

> **For agentic workers:** use skill `executing-plans` (subagent mode recommended, or inline mode) to implement this plan task by task — or, when continuing in a fresh session, first use `handoff` with target `self` to write a resume document, then resume with `act` on it. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a working `behemath` CLI and `behemath-mcp` stdio server that serve area A (seven arithmetic verbs) and `health`, with exact numbers, the step trace, limits and a local CI script.

**Architecture:** a pure kernel (numbers, expression tokenizer/parser/evaluator, trace, arithmetic) under `src/behemath/kernel/`; an operation layer (`operations/` + `catalogue.py` + `run.py`) that turns one catalogue entry into a validated call returning one JSON document and an exit code; two thin surfaces (`cli.py`, `mcp_surface.py`) generated from the catalogue and both calling `run.execute`, so they cannot disagree.

**Tech Stack:** Python 3.12, uv, hatchling, pydantic 2, beheaxi 0.2.3 (Typer underneath), FastMCP 4 (extra `mcp`), `fractions.Fraction` + `decimal`, ruff, mypy strict, import-linter, pytest.

**Spec:** `docs/specs/2026-12-14-behemath-design.md` — executors read both. This plan covers milestone M1 of § 11. Later milestones get their own plans, in the order M5 (symbolic), M2, M3, M4, M6: the owner named the equation engine as the priority, and § 11 allows a plan per milestone.

## Global Constraints

- Python ≥ 3.12; package name `behemath`; initial version `0.1.0`; later bumps are patch only.
- Dependencies: `beheaxi>=0.2.3,<0.3`, `pydantic>=2.8,<3`, `sympy`; extra `mcp`: `fastmcp>=4.1.2,<5`. No pandas, NumPy or pint.
- No binary floats anywhere in a computation. Values are `fractions.Fraction`; operations that leave the rationals run in `decimal` at 50 significant digits.
- Input text never reaches `eval`, `exec`, `sympify` or `parse_expr`.
- The kernel does no I/O and imports neither surface; `import-linter` enforces it.
- Every computed number in a result is a canonical string: digits, `.` as decimal mark, leading `-`, no grouping, no exponent (`"446400"`, `"0.3"`).
- Default `places` is 6 for a headline value and 4 for table cells; rounding mode `half_up` (default) or `half_even`.
- When a token could mean two things, refuse with `invalid_input` and a hint that says how to write it. Never pick a reading silently.
- Error codes and CLI exits: `invalid_input` 11, `math_error` 12, `limit_exceeded` 13; schema problems are usage errors (exit 2, beheaxi envelope on stderr).
- Limits (defaults): expression length 2 000 characters; exponent magnitude 10 000; digits in any intermediate value 100 000; input document 10 MB; at most 200 trace steps.
- MCP tool name is `behemath_<verb>` with hyphens as underscores; server name `behemath`; stdio only; all tools read-only. Pinned: `calculate`, `check`, `aggregate`, `convert`, `health` (only `calculate` and `health` exist in M1).
- Every CLI argument is a named option; none is positional.
- All numbers in tests and examples are invented. Nothing is copied from an earlier in-house implementation.
- SymPy is not imported on the `calculate` path.
- Commits on the work branch are plain `git commit` with a conventional message and **no agent attribution line**; landing on `main` goes through `land-clean`.

## Review Focus

- A JSON number argument that arrives as a float (MCP) must not leak float error: `{"part": 0.1, "whole": 0.3}` gives exactly `33.333333`, and `calculate` with `vars: {"a": 0.1, "b": 0.2}` on `a + b` gives `"0.3"` exact. (Task 5)
- A negative number as an option value: `behemath percent-apply --base -200 --percent -10 --json` works and is not read as a flag. (Task 6)
- A huge power must be refused before it is computed: `9^9^9` and `2^100000` return `limit_exceeded` in well under a second. (Task 4)
- Deep nesting (`((((…1…))))` 5 000 deep, or 1 999 unary minuses) returns `limit_exceeded` or a value, never a Python `RecursionError` traceback. (Task 3)
- An ambiguous comma is refused, not guessed: `max(1,5)` in any locale, and `1,5` in `en`. (Task 2, Task 3)

---

## File structure

| File | Responsibility |
|---|---|
| `pyproject.toml`, `.python-version`, `uv.lock` | package, tools, contracts |
| `scripts/ci.sh` | every check, in order; the definition of "CI passes" |
| `src/behemath/__init__.py` | `__version__` from package metadata |
| `src/behemath/__main__.py` | `python -m behemath` |
| `src/behemath/kernel/errors.py` | the three domain errors |
| `src/behemath/kernel/limits.py` | `Limits` dataclass |
| `src/behemath/kernel/numbers.py` | `Num`, number scanning/parsing, rounding, canonical and locale output |
| `src/behemath/kernel/trace.py` | `Trace`, `Step` |
| `src/behemath/kernel/expr/tokens.py` | tokenizer |
| `src/behemath/kernel/expr/tree.py` | node types |
| `src/behemath/kernel/expr/parser.py` | parser |
| `src/behemath/kernel/expr/evaluate.py` | exact evaluator with trace |
| `src/behemath/kernel/arith.py` | percent, shares, rounding helpers of area A |
| `src/behemath/config.py` | `Settings`, `load_settings` |
| `src/behemath/operations/common.py` | `CommonArgs`, `Number`, `Call` context, output base models |
| `src/behemath/operations/arith.py` | input/output models and handlers of the seven A verbs |
| `src/behemath/operations/health.py` | `health` |
| `src/behemath/catalogue.py` | `Operation`, `OPERATIONS`, `OPERATION` |
| `src/behemath/run.py` | `execute`, `SchemaError` |
| `src/behemath/cli.py` | `BeheaxiApp` built from the catalogue |
| `src/behemath/mcp_surface.py` | FastMCP server built from the catalogue |
| `src/behemath/mcp_main.py` | `behemath-mcp` entry point |
| `tests/…` | one test module per source module, plus `test_parity.py` |

---

### Task 1: Package skeleton, errors, limits, config, CI script

**Files:**
- Create: `pyproject.toml`, `.python-version`, `scripts/ci.sh`, `src/behemath/__init__.py`, `src/behemath/__main__.py`, `src/behemath/kernel/__init__.py`, `src/behemath/kernel/errors.py`, `src/behemath/kernel/limits.py`, `src/behemath/config.py`
- Test: `tests/__init__.py`, `tests/test_package.py`, `tests/test_config.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `behemath.__version__: str`
  - `behemath.kernel.errors`: `BehemathError(message: str, hint: str | None = None)` with class attributes `code: str`, `exit_code: int` and instance attributes `message`, `hint`; subclasses `InvalidInput` (`"invalid_input"`, 11), `MathError` (`"math_error"`, 12), `LimitExceeded` (`"limit_exceeded"`, 13).
  - `behemath.kernel.limits.Limits` — frozen dataclass: `max_expression_chars=2000`, `max_text_chars=200_000`, `max_exponent=10_000`, `max_digits=100_000`, `max_rows=50_000`, `max_input_bytes=10_000_000`, `time_limit_s=10.0`, `worker_memory_mb=1024`, `max_depth=200`.
  - `behemath.config`: `Settings(locale: Literal["ru","kk","en"]="en", limits: Limits=Limits())` frozen dataclass; `ConfigError(ValueError)`; `load_settings(env: Mapping[str, str] | None = None, config_path: Path | None = None) -> Settings`.

`load_settings` rules: precedence defaults < config file < env. The file is flat TOML at `config_path`, else `$BEHEMATH_CONFIG`, else `$XDG_CONFIG_HOME/behemath/config.toml`, else `~/.config/behemath/config.toml`; a missing file is fine. Keys: `locale` and every `Limits` field name. Env: `BEHEMATH_LOCALE` and `BEHEMATH_<FIELD NAME UPPERCASED>` (`BEHEMATH_MAX_EXPONENT`, `BEHEMATH_TIME_LIMIT_S`, …). An unknown file key, an unknown locale, a non-numeric or non-positive limit raises `ConfigError` naming the key. `env=None` means `os.environ`.

- [ ] **Step 1: Write `pyproject.toml`**

```toml
[project]
name = "behemath"
version = "0.1.0"
description = "Exact math for agents: the computation layer of the BEHEMOTION harness."
readme = "README.md"
requires-python = ">=3.12"
dependencies = [
    "beheaxi>=0.2.3,<0.3",
    "pydantic>=2.8,<3",
    "sympy>=1.13,<2",
]

[project.scripts]
behemath = "behemath.cli:main"
behemath-mcp = "behemath.mcp_main:main"

[project.optional-dependencies]
mcp = [
    "anyio>=4,<5",
    "fastmcp>=4.1.2,<5",
    "mcp-types>=2,<3",
]

[build-system]
requires = ["hatchling>=1.27"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/behemath"]

[tool.uv.sources]
beheaxi = { git = "https://github.com/behemotion/beheaxi", tag = "v0.2.3" }

[dependency-groups]
dev = [
    "behemath[mcp]",
    "pytest>=8",
    "pytest-cov>=5",
    "ruff>=0.6",
    "mypy>=1.11",
    "import-linter>=2.1",
]

[tool.ruff]
line-length = 100
target-version = "py312"
src = ["src", "tests"]
extend-exclude = ["docs"]

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "SIM", "RUF"]
# RUF001-003: the grammar and its tests hold Cyrillic and typographic characters on purpose
ignore = ["RUF001", "RUF002", "RUF003"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["E501"]

[tool.mypy]
python_version = "3.12"
strict = true
files = ["src/behemath"]
plugins = ["pydantic.mypy"]

[[tool.mypy.overrides]]
module = ["beheaxi", "beheaxi.*", "sympy", "sympy.*"]
ignore_missing_imports = true

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"

[tool.importlinter]
root_package = "behemath"
include_external_packages = true

[[tool.importlinter.contracts]]
name = "kernel is pure (spec 10)"
type = "forbidden"
source_modules = ["behemath.kernel"]
forbidden_modules = [
    "os", "subprocess", "pathlib", "time", "random", "socket", "shutil", "tempfile",
    "urllib", "http", "pydantic", "beheaxi", "fastmcp",
    "behemath.config", "behemath.operations", "behemath.catalogue", "behemath.run",
    "behemath.cli", "behemath.mcp_surface", "behemath.mcp_main",
]

[[tool.importlinter.contracts]]
name = "layers (spec 10)"
type = "layers"
layers = [
    "behemath.cli | behemath.mcp_surface",
    "behemath.run",
    "behemath.catalogue",
    "behemath.operations",
    "behemath.config",
    "behemath.kernel",
]
```

`.python-version` holds `3.12`.

- [ ] **Step 2: Write the failing tests**

`tests/test_package.py`:

```python
from importlib.metadata import version

import pytest

import behemath
from behemath.kernel.errors import BehemathError, InvalidInput, LimitExceeded, MathError
from behemath.kernel.limits import Limits


def test_version_comes_from_metadata() -> None:
    assert behemath.__version__ == version("behemath") == "0.1.0"


@pytest.mark.parametrize(
    ("cls", "code", "exit_code"),
    [(InvalidInput, "invalid_input", 11), (MathError, "math_error", 12), (LimitExceeded, "limit_exceeded", 13)],
)
def test_domain_errors(cls: type[BehemathError], code: str, exit_code: int) -> None:
    err = cls("division by zero", hint="the divisor is 0")
    assert (err.code, err.exit_code, err.message, err.hint) == (code, exit_code, "division by zero", "the divisor is 0")
    assert str(err) == "division by zero"
    assert cls("x").hint is None


def test_limit_defaults() -> None:
    limits = Limits()
    assert (limits.max_expression_chars, limits.max_exponent, limits.max_digits) == (2000, 10_000, 100_000)
    assert (limits.max_rows, limits.max_input_bytes, limits.time_limit_s) == (50_000, 10_000_000, 10.0)
    assert (limits.max_text_chars, limits.worker_memory_mb, limits.max_depth) == (200_000, 1024, 200)
```

`tests/test_config.py`:

```python
from pathlib import Path

import pytest

from behemath.config import ConfigError, Settings, load_settings


def test_defaults(tmp_path: Path) -> None:
    assert load_settings(env={}, config_path=tmp_path / "none.toml") == Settings()
    assert Settings().locale == "en"


def test_file_then_env(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('locale = "ru"\nmax_exponent = 50\nmax_rows = 7\n')
    settings = load_settings(env={"BEHEMATH_MAX_EXPONENT": "60"}, config_path=path)
    assert settings.locale == "ru"
    assert settings.limits.max_exponent == 60
    assert settings.limits.max_rows == 7


def test_env_names_the_config_file(tmp_path: Path) -> None:
    path = tmp_path / "elsewhere.toml"
    path.write_text('locale = "kk"\n')
    assert load_settings(env={"BEHEMATH_CONFIG": str(path)}).locale == "kk"


def test_xdg_config_home(tmp_path: Path) -> None:
    (tmp_path / "behemath").mkdir()
    (tmp_path / "behemath" / "config.toml").write_text("time_limit_s = 2.5\n")
    assert load_settings(env={"XDG_CONFIG_HOME": str(tmp_path)}).limits.time_limit_s == 2.5


@pytest.mark.parametrize(
    ("env", "word"),
    [
        ({"BEHEMATH_LOCALE": "de"}, "locale"),
        ({"BEHEMATH_MAX_DIGITS": "many"}, "max_digits"),
        ({"BEHEMATH_MAX_ROWS": "0"}, "max_rows"),
        ({"BEHEMATH_TIME_LIMIT_S": "-1"}, "time_limit_s"),
    ],
)
def test_bad_env_names_the_key(env: dict[str, str], word: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=word):
        load_settings(env=env, config_path=tmp_path / "none.toml")


def test_unknown_file_key(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("max_expresion_chars = 5\n")
    with pytest.raises(ConfigError, match="max_expresion_chars"):
        load_settings(env={}, config_path=path)
```

- [ ] **Step 3: Run them and see them fail**

Run: `uv sync && uv run pytest tests/test_package.py tests/test_config.py`
Expected: FAIL (`ModuleNotFoundError: behemath.kernel` or import errors).

- [ ] **Step 4: Implement**

`src/behemath/__init__.py`:

```python
"""behemath: exact math for agents."""

from importlib.metadata import version

__version__ = version("behemath")
```

`src/behemath/__main__.py`:

```python
from .cli import main

main()
```

(`cli.py` arrives in Task 6; until then nothing imports `__main__`.)

`src/behemath/kernel/errors.py`:

```python
"""The three failures a caller can be told about (spec 8.1)."""

from __future__ import annotations

from typing import ClassVar


class BehemathError(Exception):
    code: ClassVar[str] = "internal"
    exit_code: ClassVar[int] = 1

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class InvalidInput(BehemathError):
    code = "invalid_input"
    exit_code = 11


class MathError(BehemathError):
    code = "math_error"
    exit_code = 12


class LimitExceeded(BehemathError):
    code = "limit_exceeded"
    exit_code = 13
```

`src/behemath/kernel/limits.py`: the frozen dataclass with the fields and defaults listed under Produces.

`src/behemath/config.py`: `Settings`, `ConfigError`, `load_settings` per the rules above (use `tomllib`, `dataclasses.fields(Limits)` to enumerate keys; `time_limit_s` parses as `float`, the rest as `int`; every limit must be `> 0`).

- [ ] **Step 5: Write `scripts/ci.sh`**

```bash
#!/usr/bin/env bash
# Every check behemath has, in order. "CI passes" means this script exits 0 (spec 10).
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy
uv run lint-imports
uv run pytest
if uv run python -c "import behemath.cli" 2>/dev/null; then
    uv run beheaxi conformance behemath
fi
```

`chmod +x scripts/ci.sh`. The `if` guard is removed in Task 6, when the CLI exists.

- [ ] **Step 6: Run everything**

Run: `uv lock && bash scripts/ci.sh`
Expected: ruff, mypy and lint-imports clean; all tests pass.

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml .python-version uv.lock scripts src tests
git commit -m "feat: package skeleton, domain errors, limits and settings"
```

---

### Task 2: Numbers — parse, round, canonical and locale output

**Files:**
- Create: `src/behemath/kernel/numbers.py`
- Test: `tests/kernel/__init__.py`, `tests/kernel/test_numbers.py`

**Interfaces:**
- Consumes: `InvalidInput` (Task 1).
- Produces (all in `behemath.kernel.numbers`):
  - `Locale = Literal["ru", "kk", "en"]`, `Rounding = Literal["half_up", "half_even"]`
  - `@dataclass(frozen=True) class Num: value: Fraction; exact: bool = True`
  - `SCALES: Mapping[str, int]` — `тыс мың thousand k` → 10³; `млн million mln` → 10⁶; `млрд billion bn` → 10⁹.
  - `SPACES = "    "` (space, NBSP, thin space, narrow NBSP).
  - `scan_number(text: str, pos: int, locale: Locale, *, in_call: bool = False) -> tuple[Fraction, int]` — `text[pos]` is a digit; reads digits, grouping and one decimal mark; returns the value and the end offset. Raises `InvalidInput` for an ambiguous comma.
  - `scan_suffix(text: str, pos: int, declared: Collection[str] = ()) -> tuple[Fraction, int]` — after a number: an optional scale word, then an optional `%`; returns the multiplier (`Fraction(1)` if none) and the new offset.
  - `parse_number(text: str, locale: Locale) -> Num` — a whole string that is one number literal with an optional sign.
  - `is_terminating(value: Fraction) -> bool`
  - `round_places(value: Fraction, places: int, rounding: Rounding) -> Fraction`
  - `round_significant(value: Fraction, digits: int, rounding: Rounding) -> Fraction`
  - `canonical(value: Fraction) -> str` — `value` must be terminating (else `ValueError`).
  - `localized(canonical_text: str, locale: Locale) -> str`
  - `@dataclass(frozen=True) class Rendered: value: str; exact: bool; formatted: str`
  - `render(num: Num, locale: Locale, places: int | None, rounding: Rounding, default_places: int = 6) -> Rendered`

**Scanning rules (spec 5.2, 5.2.1).** `scan_number` reads a first run of digits. Then, repeatedly, a *group*: a grouping character followed by exactly three digits that are not followed by a fourth digit — allowed only while the first run has one to three digits. Grouping characters: any of `SPACES` in every locale; `,` in `en` only. Then at most one decimal part: a decimal mark followed by at least one digit. Decimal marks: `.` in every locale; `,` in `ru`/`kk`.

Comma handling, checked when a `,` directly follows the digits read so far and a digit directly follows the comma:
- `in_call` is true → `InvalidInput("ambiguous comma in a function call", hint="separate arguments with `;` or with a comma and a space: `max(1, 5)`; write a decimal as `1.5`")` in every locale.
- `en`, not exactly three digits after it → `InvalidInput("ambiguous comma", hint="in locale en a comma groups thousands (`1,385`); write a decimal as `1.5`, or pass locale ru")`.
- `en`, exactly three digits → a group. `ru`/`kk` → the decimal mark.

A comma followed by anything but a digit is not part of the number (the tokenizer sees it).

`scan_suffix`: skips at most one character of `SPACES`, then matches the longest key of `SCALES` (case-insensitive) that is followed by a non-letter or the end of the text, unless that word is in `declared`; if nothing matched, the skipped space is not consumed. Then a `%` directly after (no space) divides by 100.

`parse_number`: strips outer whitespace; an optional `+`, `-` or `−`; `scan_number`; `scan_suffix`; the whole string must be consumed, else `InvalidInput(f"not a number: {text!r}", hint="write a number like 1385.1 or `1 385,1` (ru), optionally with a scale word or %")`. An empty string and exponent notation (`1e5`) are refused the same way.

**Output rules (spec 5.3).** `canonical`: no exponent, no grouping, `-` for negatives, never `-0`, no trailing zeros, no trailing `.`. `round_places` and `round_significant` round half away from zero for `half_up` and half to even for `half_even`. `localized`: `ru`/`kk` group the integer part by threes with a plain space and use `,` as the decimal mark; `en` groups with `,` and uses `.`; the fraction part is never grouped. `render`:
- `places is None`, `num.exact` and terminating → the whole value, `exact=True`.
- `places is None` otherwise → rounded to `default_places`, `exact=False`.
- `places` given → rounded to `places`; `exact = num.exact and rounded == num.value`.

- [ ] **Step 1: Write the failing tests** (`tests/kernel/test_numbers.py`)

```python
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput
from behemath.kernel.numbers import (
    Num,
    canonical,
    is_terminating,
    localized,
    parse_number,
    render,
    round_places,
    round_significant,
    scan_number,
    scan_suffix,
)


@pytest.mark.parametrize(
    ("text", "locale", "value"),
    [
        ("1385.1", "en", F(13851, 10)),
        ("1,385.1", "en", F(13851, 10)),
        ("12,345,678", "en", F(12345678)),
        ("1 385.1", "en", F(13851, 10)),
        ("1 385,1", "ru", F(13851, 10)),
        ("1 385,1", "ru", F(13851, 10)),
        ("1 385,1", "kk", F(13851, 10)),
        ("12 345 678", "ru", F(12345678)),
        ("0,1", "ru", F(1, 10)),
        ("0.1", "ru", F(1, 10)),
        ("1,385", "ru", F(1385, 1000)),
        ("-3", "en", F(-3)),
        ("−3,5", "ru", F(-7, 2)),
        ("+7", "en", F(7)),
        ("5 тыс", "ru", F(5000)),
        ("5тыс", "ru", F(5000)),
        ("2,5 млн", "ru", F(2_500_000)),
        ("3 млрд", "ru", F(3_000_000_000)),
        ("4 мың", "kk", F(4000)),
        ("7k", "en", F(7000)),
        ("7 K", "en", F(7000)),
        ("1.5 million", "en", F(1_500_000)),
        ("2 mln", "en", F(2_000_000)),
        ("2 bn", "en", F(2_000_000_000)),
        ("50%", "en", F(1, 2)),
        ("12,5%", "ru", F(1, 8)),
        ("  42  ", "en", F(42)),
    ],
)
def test_parse_number(text: str, locale: str, value: F) -> None:
    assert parse_number(text, locale) == Num(value, True)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "locale"),
    [
        ("", "en"),
        ("abc", "en"),
        ("1e5", "en"),
        ("1,5", "en"),  # not three digits after an en comma
        ("1,38", "en"),
        ("1,3855", "en"),
        ("1.2.3", "en"),
        (".5", "en"),
        ("5 apples", "en"),
        ("1234 567", "ru"),  # a four-digit group cannot be followed by a grouped one
        ("12 34", "ru"),
        ("5 %", "en"),  # the percent sign must touch the number
        ("--5", "en"),
    ],
)
def test_parse_number_refuses(text: str, locale: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        parse_number(text, locale)  # type: ignore[arg-type]
    assert caught.value.hint


def test_scan_number_stops_where_the_number_ends() -> None:
    assert scan_number("12 345 + 1", 0, "ru") == (F(12345), 6)
    assert scan_number("x = 1,5; 2", 4, "ru") == (F(3, 2), 7)
    assert scan_number("1, 5", 0, "ru") == (F(1), 1)  # comma + space is a separator
    assert scan_number("1, 5", 0, "en") == (F(1), 1)
    assert scan_number("7 2", 0, "ru") == (F(7), 1)  # one digit after the space: not a group
    assert scan_number("1 3856", 0, "ru") == (F(1), 1)  # four digits after the space


@pytest.mark.parametrize("locale", ["ru", "kk", "en"])
def test_comma_between_digits_in_a_call_is_refused(locale: str) -> None:
    with pytest.raises(InvalidInput, match="ambiguous comma") as caught:
        scan_number("1,5", 0, locale, in_call=True)  # type: ignore[arg-type]
    assert "max(1, 5)" in (caught.value.hint or "")
    with pytest.raises(InvalidInput, match="ambiguous comma"):
        scan_number("1,500", 0, locale, in_call=True)  # type: ignore[arg-type]


def test_scan_suffix() -> None:
    assert scan_suffix("5 тыс + 1", 1) == (F(1000), 5)
    assert scan_suffix("5 + 1", 1) == (F(1), 1)  # the space is not consumed
    assert scan_suffix("5k", 1) == (F(1000), 2)
    assert scan_suffix("5 km", 1) == (F(1), 1)  # `km` is not a scale word
    assert scan_suffix("5 k", 1, declared={"k"}) == (F(1), 1)
    assert scan_suffix("5%", 1) == (F(1, 100), 2)
    assert scan_suffix("5 млн%", 1) == (F(10_000), 6)


def test_is_terminating() -> None:
    assert is_terminating(F(3, 8)) and is_terminating(F(7)) and is_terminating(F(1, 20))
    assert not is_terminating(F(1, 3)) and not is_terminating(F(5, 14))


@pytest.mark.parametrize(
    ("value", "places", "mode", "out"),
    [
        (F(5, 2), 0, "half_up", F(3)),
        (F(-5, 2), 0, "half_up", F(-3)),
        (F(5, 2), 0, "half_even", F(2)),
        (F(7, 2), 0, "half_even", F(4)),
        (F(1, 3), 4, "half_up", F(3333, 10000)),
        (F(2, 3), 4, "half_up", F(6667, 10000)),
        (F(1005, 1000), 2, "half_up", F(101, 100)),
        (F(1005, 1000), 2, "half_even", F(100, 100)),
        (F(1234), 0, "half_up", F(1234)),
    ],
)
def test_round_places(value: F, places: int, mode: str, out: F) -> None:
    assert round_places(value, places, mode) == out  # type: ignore[arg-type]


def test_round_significant() -> None:
    assert round_significant(F(123456), 2, "half_up") == F(120000)
    assert round_significant(F(125, 100000), 2, "half_up") == F(13, 10000)
    assert round_significant(F(125, 100000), 2, "half_even") == F(12, 10000)
    assert round_significant(F(-987), 1, "half_up") == F(-1000)
    assert round_significant(F(0), 3, "half_up") == F(0)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (F(446400), "446400"),
        (F(3, 10), "0.3"),
        (F(-7, 2), "-3.5"),
        (F(0), "0"),
        (F(-0), "0"),
        (F(1, 8), "0.125"),
        (F(10**30), "1" + "0" * 30),
        (F(1, 10**12), "0.000000000001"),
    ],
)
def test_canonical(value: F, text: str) -> None:
    assert canonical(value) == text


def test_canonical_refuses_a_repeating_decimal() -> None:
    with pytest.raises(ValueError):
        canonical(F(1, 3))


@pytest.mark.parametrize(
    ("text", "locale", "out"),
    [
        ("446400", "ru", "446 400"),
        ("446400", "en", "446,400"),
        ("1385.1", "ru", "1 385,1"),
        ("1385.1", "kk", "1 385,1"),
        ("1385.1", "en", "1,385.1"),
        ("-1234567.891234", "en", "-1,234,567.891234"),
        ("999", "ru", "999"),
        ("0.5", "ru", "0,5"),
        ("-0.5", "en", "-0.5"),
    ],
)
def test_localized(text: str, locale: str, out: str) -> None:
    assert localized(text, locale) == out  # type: ignore[arg-type]


def test_render() -> None:
    r = render(Num(F(446400)), "ru", None, "half_up")
    assert (r.value, r.exact, r.formatted) == ("446400", True, "446 400")
    r = render(Num(F(1, 3)), "en", None, "half_up")
    assert (r.value, r.exact) == ("0.333333", False)
    r = render(Num(F(1, 3)), "en", None, "half_up", default_places=4)
    assert r.value == "0.3333"
    r = render(Num(F(13851, 10)), "en", 0, "half_up")
    assert (r.value, r.exact, r.formatted) == ("1385", False, "1,385")
    r = render(Num(F(13851, 10)), "en", 3, "half_up")
    assert (r.value, r.exact) == ("1385.1", True)  # no digit was dropped
    r = render(Num(F(2), exact=False), "en", None, "half_up")
    assert (r.value, r.exact) == ("2", False)  # an inexact computation stays inexact
```

- [ ] **Step 2: Run and see them fail**

Run: `uv run pytest tests/kernel/test_numbers.py`
Expected: FAIL (`ModuleNotFoundError: behemath.kernel.numbers`).

- [ ] **Step 3: Implement `numbers.py`** per the rules above. Notes: `is_terminating` — strip factors of 2 and 5 from the denominator and compare with 1. `round_places` — work on integers: `scaled = value * 10**places`; take `divmod(scaled.numerator, scaled.denominator)` and compare twice the remainder with the denominator. `canonical` — `sign`, then `divmod` the absolute numerator scaled to a power-of-ten denominator; never go through `float` or `str(Decimal)` with an exponent. `round_significant` — find the decimal exponent of the leading digit by integer comparison (not `log10`), then call `round_places` with `digits - 1 - exponent` (a negative `places` rounds to tens, hundreds, …; `round_places` must accept that).

- [ ] **Step 4: Run and see them pass**

Run: `uv run pytest tests/kernel/test_numbers.py && uv run ruff check && uv run mypy && uv run lint-imports`
Expected: PASS, all clean.

- [ ] **Step 5: Commit**

```bash
git add src/behemath/kernel/numbers.py tests/kernel
git commit -m "feat(kernel): exact number parsing, rounding and output forms"
```

---

### Task 3: Expression tokenizer and parser

**Files:**
- Create: `src/behemath/kernel/expr/__init__.py`, `src/behemath/kernel/expr/tokens.py`, `src/behemath/kernel/expr/tree.py`, `src/behemath/kernel/expr/parser.py`
- Test: `tests/kernel/test_tokens.py`, `tests/kernel/test_parser.py`

**Interfaces:**
- Consumes: `scan_number`, `scan_suffix`, `SPACES`, `Locale` (Task 2); `InvalidInput`, `LimitExceeded`, `Limits` (Task 1).
- Produces:
  - `tokens.Kind` — `Enum`: `NUM`, `NAME`, `OP`, `LPAREN`, `RPAREN`, `SEP`, `EQ`, `END`.
  - `tokens.Token` — frozen dataclass `kind: Kind; text: str; pos: int; end: int; value: Fraction | None = None`. `text` of an `OP` is one of `+ - * / ^`.
  - `tokens.tokenize(text: str, locale: Locale, *, declared: Collection[str] = (), symbolic: bool = False) -> list[Token]` — always ends with an `END` token.
  - `tree` — frozen dataclasses, each with `pos: int` and `end: int` (offsets into the source): `Number(value: Fraction)`, `Name(name: str)`, `Unary(op: str, operand: Node)`, `Binary(op: str, left: Node, right: Node)`, `Call(name: str, args: tuple[Node, ...])`, `Equation(left: Node, right: Node)`; `Node = Number | Name | Unary | Binary | Call`.
  - `parser.parse_expression(text: str, locale: Locale, limits: Limits, *, declared: Collection[str] = (), symbolic: bool = False) -> Node`
  - `parser.parse_equation(text: str, locale: Locale, limits: Limits, *, declared: Collection[str] = ()) -> Equation` (always symbolic; used from M5, built and tested now).

**Tokenizer rules.**
- Whitespace (`SPACES`, tab, newline) between tokens is skipped.
- A digit starts a number: `scan_number(..., in_call=<inside any function call's parentheses>)`, then `scan_suffix(..., declared)` unless `symbolic` (in symbolic mode letters after a number are a symbol, § 5.2.1). The token's `value` is number × multiplier.
- "Inside a function call": keep a stack; an `LPAREN` pushes `True` when the previous token is a `NAME`, else `False`; `in_call` is `any(stack)`.
- Operators: `+`; `-` and `−` → `-`; `*`, `×`, `·` → `*`; `/`, `÷` → `/`; `^` and `**` → `^`.
- `(`, `)`; `;` → `SEP`; `,` → `SEP` (a comma that `scan_number` did not take); `=` → `EQ`.
- A name starts with a letter (any Unicode letter) or `_` and continues with letters, digits and `_`.
- **The multiplication `x`.** Not in symbolic mode, and when neither `x` nor `х` is in `declared`: if the previous token ends an operand (`NUM`, `RPAREN`, or a `NAME`) and the current character is Latin `x`/`X` or Cyrillic `х`/`Х` and the next character is not a letter or `_`, emit `OP "*"` for that single character. So `620x24`, `620 х 24` and `(2+3) x 4` multiply, and `2x` followed by `y` is `2`, then the name `xy`.
- Any other character → `InvalidInput(f"unexpected character {ch!r} at position {pos + 1}", hint="allowed: numbers, names, + - * / ^ ( ) and ; between function arguments")`. A `.` at the start of a number gets the hint `"write 0.5, not .5"`.

**Grammar** (lowest to highest precedence):

```
equation   := expression "=" expression
expression := term (("+" | "-") term)*
term       := unary (("*" | "/") unary)*            # in symbolic mode also implicit: see below
unary      := ("-" | "+") unary | power
power      := atom ("^" unary)?                      # right-associative; -2^2 = -(2^2); 2^-1 is allowed
atom       := NUM | NAME | NAME "(" args ")" | "(" expression ")"
args       := expression (SEP expression)*
```

- Implicit multiplication, symbolic mode only, handled in the `term` loop: when the last token consumed was a `NUM` and the next token is a `NAME` or `LPAREN`, the loop multiplies by the next `unary`, exactly as if `*` stood there (`2x`, `2(x + 1)`; `2x^2` is `2 * (x^2)`; `-2x` is `(-2) * x`; `6 / 2x` is `(6 / 2) * x`).
- Nesting depth (parentheses, calls, unary chains, right-nested powers) over `limits.max_depth` → `LimitExceeded("expression is nested too deeply", hint=f"at most {limits.max_depth} levels")`. The parser counts depth itself and raises before Python's recursion limit can be reached; `max_depth` 200 is safe on the default limit.
- `len(text) > limits.max_expression_chars` → `LimitExceeded("expression is too long", hint=f"{len(text)} characters, the limit is {limits.max_expression_chars}")`, checked before tokenizing.
- Errors are `InvalidInput` with a 1-based position and a hint: empty text (`"empty expression"`); an operator where an operand is expected (`"an operand is missing"`); two operands in a row (`"an operator is missing between `2` and `3`"`, hint mentions writing `*`); unbalanced parentheses; `EQ` in `parse_expression` (`hint="pass one expression, not an equation"`); a `SEP` outside a call; `parse_equation` without `=` or with two.

- [ ] **Step 1: Write the failing tests**

`tests/kernel/test_tokens.py`:

```python
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput
from behemath.kernel.expr.tokens import Kind, tokenize


def kinds(text: str, locale: str = "en", **kw: object) -> list[tuple[str, object]]:
    out: list[tuple[str, object]] = []
    for t in tokenize(text, locale, **kw)[:-1]:  # type: ignore[arg-type]
        out.append((t.kind.name, t.value if t.kind is Kind.NUM else t.text))
    return out


def test_ends_with_end() -> None:
    assert tokenize("1", "en")[-1].kind is Kind.END


def test_operator_spellings() -> None:
    assert kinds("620 × 24 · 30 ÷ 2 − 1 ** 2 ^ 3") == [
        ("NUM", F(620)), ("OP", "*"), ("NUM", F(24)), ("OP", "*"), ("NUM", F(30)), ("OP", "/"),
        ("NUM", F(2)), ("OP", "-"), ("NUM", F(1)), ("OP", "^"), ("NUM", F(2)), ("OP", "^"), ("NUM", F(3)),
    ]


@pytest.mark.parametrize("text", ["620x24", "620 x 24", "620 х 24", "620Х24", "620 X 24"])
def test_x_between_operands_multiplies(text: str) -> None:
    assert kinds(text) == [("NUM", F(620)), ("OP", "*"), ("NUM", F(24))]


def test_x_after_a_parenthesis_and_before_one() -> None:
    assert kinds("(2+3) x (4)")[5] == ("OP", "*")


def test_declared_x_is_a_name() -> None:
    assert kinds("2 * x", declared={"x"}) == [("NUM", F(2)), ("OP", "*"), ("NAME", "x")]
    assert ("NAME", "x") in kinds("3 x 4", declared={"x"})


def test_x_is_a_symbol_in_symbolic_mode() -> None:
    assert kinds("2x + 1", symbolic=True) == [("NUM", F(2)), ("NAME", "x"), ("OP", "+"), ("NUM", F(1))]
    assert kinds("5k", symbolic=True) == [("NUM", F(5)), ("NAME", "k")]


def test_names_and_scale_words() -> None:
    assert kinds("price * 5 тыс", "ru") == [("NAME", "price"), ("OP", "*"), ("NUM", F(5000))]
    assert kinds("тыс + 1", "ru")[0] == ("NAME", "тыс")  # not after a number: an ordinary name
    assert kinds("50% * 80") == [("NUM", F(1, 2)), ("OP", "*"), ("NUM", F(80))]


def test_separators() -> None:
    assert kinds("max(1; 5)") == [
        ("NAME", "max"), ("LPAREN", "("), ("NUM", F(1)), ("SEP", ";"), ("NUM", F(5)), ("RPAREN", ")"),
    ]
    assert kinds("max(1, 5)")[3] == ("SEP", ",")


def test_comma_in_a_call_is_refused() -> None:
    for locale in ("ru", "en"):
        with pytest.raises(InvalidInput, match="ambiguous comma"):
            tokenize("max(1,5)", locale)  # type: ignore[arg-type]
    with pytest.raises(InvalidInput, match="ambiguous comma"):
        tokenize("max((1,5); 2)", "ru")  # nested parentheses are still inside the call


def test_decimal_comma_outside_a_call() -> None:
    assert kinds("(1,5 + 2,5) * 2", "ru") == [
        ("LPAREN", "("), ("NUM", F(3, 2)), ("OP", "+"), ("NUM", F(5, 2)), ("RPAREN", ")"),
        ("OP", "*"), ("NUM", F(2)),
    ]


def test_positions() -> None:
    tokens = tokenize("12 + abc", "en")
    assert [(t.pos, t.end) for t in tokens[:-1]] == [(0, 2), (3, 4), (5, 8)]


@pytest.mark.parametrize("text", ["2 $ 3", "2 # 3", ".5 + 1", "a ! b", "2 & 3"])
def test_unexpected_character(text: str) -> None:
    with pytest.raises(InvalidInput, match="unexpected character") as caught:
        tokenize(text, "en")
    assert caught.value.hint
```

`tests/kernel/test_parser.py`:

```python
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded
from behemath.kernel.expr.parser import parse_equation, parse_expression
from behemath.kernel.expr.tree import Binary, Call, Equation, Name, Node, Number, Unary
from behemath.kernel.limits import Limits

L = Limits()


def show(node: Node) -> str:
    """A fully parenthesised rendering, so precedence is visible."""
    match node:
        case Number(value=v):
            return str(v)
        case Name(name=n):
            return n
        case Unary(op=op, operand=x):
            return f"({op}{show(x)})"
        case Binary(op=op, left=a, right=b):
            return f"({show(a)}{op}{show(b)})"
        case Call(name=n, args=args):
            return f"{n}[{';'.join(show(a) for a in args)}]"
    raise AssertionError(node)


def p(text: str, **kw: object) -> str:
    return show(parse_expression(text, "en", L, **kw))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "tree"),
    [
        ("1 + 2 * 3", "(1+(2*3))"),
        ("(1 + 2) * 3", "((1+2)*3)"),
        ("8 / 4 / 2", "((8/4)/2)"),
        ("8 - 4 - 2", "((8-4)-2)"),
        ("2 ^ 3 ^ 2", "(2^(3^2))"),
        ("-2 ^ 2", "(-(2^2))"),
        ("2 ^ -1", "(2^(-1))"),
        ("-3 + 5", "((-3)+5)"),
        ("--3", "(-(-3))"),
        ("+3", "(+3)"),
        ("2 * -3", "(2*(-3))"),
        ("620 x 24 x 30", "((620*24)*30)"),
        ("sqrt(16) + 1", "(sqrt[16]+1)"),
        ("max(1; 2; 3)", "max[1;2;3]"),
        ("max(1, 2)", "max[1;2]"),
        ("round(10 / 3; 2)", "round[(10/3);2]"),
        ("pi * r ^ 2", "(pi*(r^2))"),
    ],
)
def test_precedence(text: str, tree: str) -> None:
    assert p(text) == tree


def test_number_values_and_spans() -> None:
    node = parse_expression("1.5 + 20", "en", L)
    assert isinstance(node, Binary) and isinstance(node.left, Number)
    assert node.left.value == F(3, 2) and (node.left.pos, node.left.end) == (0, 3)
    assert (node.pos, node.end) == (0, 8)
    inner = parse_expression("2 * (b - 4)", "en", L)
    assert isinstance(inner, Binary) and (inner.right.pos, inner.right.end) == (5, 10)


@pytest.mark.parametrize(
    ("text", "tree"),
    [
        ("2x", "(2*x)"),
        ("2x^2", "(2*(x^2))"),
        ("2(x + 1)", "(2*(x+1))"),
        ("3x + 2y", "((3*x)+(2*y))"),
        ("ab", "ab"),
        ("x * y", "(x*y)"),
        ("-2x", "((-2)*x)"),
        ("x^2y", "((x^2)*y)"),
        ("6 / 2x", "((6/2)*x)"),
    ],
)
def test_implicit_multiplication_in_symbolic_mode(text: str, tree: str) -> None:
    assert p(text, symbolic=True) == tree


def test_no_implicit_multiplication_outside_symbolic_mode() -> None:
    with pytest.raises(InvalidInput, match="operator is missing"):
        parse_expression("2 (3 + 1)", "en", L)
    with pytest.raises(InvalidInput, match="operator is missing"):
        parse_expression("2 3", "en", L)
    with pytest.raises(InvalidInput, match="operator is missing"):
        parse_expression("x y", "en", L, symbolic=True)  # only number-then-symbol is implicit


@pytest.mark.parametrize(
    "text",
    ["", "   ", "1 +", "* 2", "(1 + 2", "1 + 2)", "max(1; )", "max()", "1 ; 2", "1 = 1", "()", "2 ^"],
)
def test_syntax_errors(text: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        parse_expression(text, "en", L)
    assert caught.value.hint


def test_equation() -> None:
    eq = parse_equation("2x + 1 = 7", "en", L)
    assert isinstance(eq, Equation)
    assert (show(eq.left), show(eq.right)) == ("((2*x)+1)", "7")
    for bad in ("2x + 1", "1 = 2 = 3", "= 2", "x ="):
        with pytest.raises(InvalidInput):
            parse_equation(bad, "en", L)


def test_length_limit() -> None:
    with pytest.raises(LimitExceeded, match="too long"):
        parse_expression("1+" * 1000 + "1", "en", L)
    assert parse_expression("1+" * 999 + "1", "en", L) is not None


@pytest.mark.parametrize(
    "text",
    ["(" * 5000 + "1" + ")" * 5000, "-" * 1999 + "1", "2^" * 900 + "2", "abs(" * 400 + "1" + ")" * 400],
)
def test_deep_nesting_is_a_limit_not_a_crash(text: str) -> None:
    big = Limits(max_expression_chars=100_000)
    with pytest.raises(LimitExceeded, match="nested too deeply"):
        parse_expression(text, "en", big)


def test_long_flat_expressions_are_fine() -> None:
    node = parse_expression("+".join(["1"] * 900), "en", L)  # 899 additions, left-nested
    assert isinstance(node, Binary)
```

- [ ] **Step 2: Run and see them fail**

Run: `uv run pytest tests/kernel/test_tokens.py tests/kernel/test_parser.py`
Expected: FAIL (`ModuleNotFoundError: behemath.kernel.expr`).

- [ ] **Step 3: Implement** `tokens.py`, `tree.py`, `parser.py` per the rules. The parser is recursive descent with a depth counter incremented on every recursive entry into `unary`, `atom`-with-parentheses and the right side of `^`. The `expression` and `term` loops are iterative, so a long flat chain builds a left-nested tree without recursion in the parser. (The evaluator of Task 4 must then walk left-nested chains iteratively too.)

- [ ] **Step 4: Run and see them pass**

Run: `uv run pytest tests/kernel && uv run ruff check && uv run mypy && uv run lint-imports`
Expected: PASS, all clean.

- [ ] **Step 5: Commit**

```bash
git add src/behemath/kernel/expr tests/kernel
git commit -m "feat(kernel): expression tokenizer and parser"
```

---

### Task 4: Trace and the exact evaluator

**Files:**
- Create: `src/behemath/kernel/trace.py`, `src/behemath/kernel/expr/evaluate.py`
- Test: `tests/kernel/test_trace.py`, `tests/kernel/test_evaluate.py`

**Interfaces:**
- Consumes: `Num`, `round_places`, `Rounding` (Task 2); tree nodes, `parse_expression` (Task 3); errors and `Limits` (Task 1).
- Produces:
  - `trace.Step` — dataclass `op: str; inputs: tuple[Num | str, ...]; result: Num | str; note: str | None = None`.
  - `trace.Trace` — `MAX_STEPS = 200`; `steps: list[Step]`; `truncated: bool`; `add(op: str, inputs: Sequence[Num | str], result: Num | str, note: str | None = None) -> None` (past 200 it records nothing and sets `truncated`).
  - `evaluate.PRECISION = 50`
  - `evaluate.FUNCTIONS: frozenset[str]` = `sqrt abs min max round floor ceil ln log10 exp`; `evaluate.CONSTANTS: frozenset[str]` = `pi e`.
  - `evaluate.evaluate(node: Node, source: str, variables: Mapping[str, Num], limits: Limits, rounding: Rounding = "half_up", trace: Trace | None = None) -> Num`
  - `evaluate.check_size(value: Fraction, limits: Limits) -> None` — raises `LimitExceeded("a value has too many digits", hint=…)` when numerator or denominator exceeds `limits.max_digits` decimal digits (compare `bit_length()` with `max_digits * 3.33`, no string conversion).
  - `evaluate.to_decimal(value: Fraction) -> Decimal` and `evaluate.from_decimal(value: Decimal) -> Fraction` under a 50-digit context (used by later milestones).

**Evaluation rules.**
- `+ - * /` on `Fraction`; the result is exact when both operands are. After every operation call `check_size`.
- `/` by zero → `MathError("division by zero", hint=…)`. The hint quotes the divisor's source text (`source[node.pos:node.end]`); when the divisor contains names it adds their values: ``the divisor `b - 4` is 0 for b = 4``. A literal divisor gives ``the divisor `0` is 0``.
- `^` with an integer exponent: exact rational power. Before computing: `abs(exponent) > limits.max_exponent` → `LimitExceeded("exponent is too large", hint=f"the limit is {limits.max_exponent}")`; and when `base.numerator.bit_length() * abs(exponent)` or the same for the denominator exceeds `max_digits * 3.33` → the `check_size` error, raised **before** the power is computed. `0 ^ negative` → `MathError("division by zero", hint="0 cannot be raised to a negative power")`. `0 ^ 0` is `1`.
- `^` with a non-integer exponent: `base > 0` → `exp(ln(base) × exponent)` in decimal, inexact; `base == 0` → `0` (exponent > 0) or the division-by-zero error; `base < 0` → `MathError("a negative number has no real fractional power", hint=…)`. When the exponent is an exact rational `p/q` and both the numerator and denominator of the base are perfect `q`-th powers, the result is exact (`8 ^ (1/3)` is `2`, `(9/4) ^ 0.5` is `3/2`); use integer root finding.
- An inexact operand makes the result inexact.
- Functions: `sqrt(x)` (negative → `MathError`; perfect squares exact, else decimal, inexact); `abs(x)`; `min(a; b; …)`/`max` (one or more arguments); `round(x)` or `round(x; n)` with integer `n` (uses the `rounding` argument; the result keeps the `exact` flag of its input, because rounding is what the caller asked for); `floor(x)`, `ceil(x)`; `ln(x)`, `log10(x)` (`x <= 0` → `MathError`; `ln(1)` and exact powers of ten for `log10` are exact, else inexact); `exp(x)` (`exp(0)` is exact `1`; `x` over `limits.max_digits * 2.31` → the `check_size` error before computing). A wrong argument count → `InvalidInput(f"{name} takes {n} argument(s), got {m}", hint=…)`.
- Names resolve in this order: `variables`, then (as a call) a function, then the constants `pi` and `e` (50 digits, inexact). An unknown name → `InvalidInput(f"unknown name `{name}`", hint="pass its value in vars, or use one of: " + the sorted function and constant names)`. A function name used without parentheses, or a variable called like a function, is refused with a hint.
- The decimal context: `decimal.Context(prec=PRECISION + 10, Emax=999_999_999, Emin=-999_999_999)` for the computation, then round the result to `PRECISION` significant digits. Decimal exceptions (`Overflow`, `InvalidOperation`) become `LimitExceeded` or `MathError`; none escapes.
- **Walk iteratively over left-nested `Binary` chains** (collect the left spine in a loop) so that `"1+1+…+1"` with 900 terms does not recurse 900 deep.

**Trace rules (spec 7).** When `trace` is given: one step per operation applied, in evaluation order. `op` vocabulary: `add`, `subtract`, `multiply`, `divide`, `power`, `negate`, and the function names. A unary minus on a number literal is folded into the literal and makes no step (`-3 + 5` is one `add` step with inputs `-3` and `5`); on anything else it is a `negate` step. Unary plus makes no step. Variables and constants are substituted without a step. An expression with no operation at all (`5`, `pi`, a single variable) records one step `value` with the value as its only input and its result. Inputs and results are `Num`.

- [ ] **Step 1: Write the failing tests**

`tests/kernel/test_trace.py`:

```python
from fractions import Fraction as F

from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace


def test_add_and_truncate() -> None:
    trace = Trace()
    for i in range(205):
        trace.add("add", [Num(F(i)), Num(F(1))], Num(F(i + 1)))
    assert len(trace.steps) == Trace.MAX_STEPS == 200
    assert trace.truncated
    assert trace.steps[0].op == "add" and trace.steps[0].result == Num(F(1))
    assert trace.steps[0].note is None


def test_note_and_text_values() -> None:
    trace = Trace()
    trace.add("rows", ["12"], "9", note="3 rows skipped: `volume` is null")
    assert trace.steps[0].note == "3 rows skipped: `volume` is null"
    assert not trace.truncated
```

`tests/kernel/test_evaluate.py`:

```python
import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, LimitExceeded, MathError
from behemath.kernel.expr.evaluate import evaluate
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num, round_places
from behemath.kernel.trace import Trace

L = Limits()


def run(text: str, variables: dict[str, F] | None = None, trace: Trace | None = None, limits: Limits = L) -> Num:
    vs = {k: Num(v) for k, v in (variables or {}).items()}
    node = parse_expression(text, "en", limits, declared=set(vs))
    return evaluate(node, text, vs, limits, "half_up", trace)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("620 × 24 × 30", F(446400)),
        ("0.1 + 0.2", F(3, 10)),
        ("1 / 3 + 1 / 6", F(1, 2)),
        ("2 ^ 10", F(1024)),
        ("2 ^ -2", F(1, 4)),
        ("(2 / 3) ^ 3", F(8, 27)),
        ("-2 ^ 2", F(-4)),
        ("0 ^ 0", F(1)),
        ("10 - 4 - 3", F(3)),
        ("sqrt(16)", F(4)),
        ("sqrt(2.25)", F(3, 2)),
        ("8 ^ (1 / 3)", F(2)),
        ("(9 / 4) ^ 0.5", F(3, 2)),
        ("abs(-7.5)", F(15, 2)),
        ("min(3; 1; 2)", F(1)),
        ("max(3, 1, 2)", F(3)),
        ("round(2.5)", F(3)),
        ("round(10 / 3; 2)", F(333, 100)),
        ("round(1250; -2)", F(1300)),
        ("floor(-2.5)", F(-3)),
        ("ceil(-2.5)", F(-2)),
        ("ceil(2.1)", F(3)),
        ("ln(1)", F(0)),
        ("log10(1000)", F(3)),
        ("log10(0.01)", F(-2)),
        ("exp(0)", F(1)),
        ("50% * 80", F(40)),
    ],
)
def test_exact(text: str, value: F) -> None:
    assert run(text) == Num(value, True)


@pytest.mark.parametrize(
    ("text", "approx"),
    [
        ("sqrt(2)", "1.41421356237309504880"),
        ("pi", "3.14159265358979323846"),
        ("e", "2.71828182845904523536"),
        ("ln(2)", "0.69314718055994530942"),
        ("log10(2)", "0.30102999566398119521"),
        ("exp(1)", "2.71828182845904523536"),
        ("2 ^ 0.5", "1.41421356237309504880"),
        ("10 ^ -0.5", "0.31622776601683793320"),
    ],
)
def test_inexact_to_20_places(text: str, approx: str) -> None:
    got = run(text)
    assert not got.exact
    assert round_places(got.value, 20, "half_up") == F(approx)


def test_inexactness_spreads() -> None:
    got = run("sqrt(2) * sqrt(2)")
    assert not got.exact
    assert round_places(got.value, 30, "half_up") == F(2)
    assert run("sqrt(2) * 0").exact is False


def test_variables() -> None:
    assert run("a + b", {"a": F(1, 10), "b": F(2, 10)}) == Num(F(3, 10))
    assert run("price * qty", {"price": F(1999, 100), "qty": F(3)}) == Num(F(5997, 100))
    assert run("2 * x", {"x": F(21)}) == Num(F(42))  # a declared x is a variable


def test_division_by_zero_names_the_divisor() -> None:
    with pytest.raises(MathError, match="division by zero") as caught:
        run("10 / (b - 4)", {"b": F(4)})
    assert caught.value.hint == "the divisor `b - 4` is 0 for b = 4"
    with pytest.raises(MathError) as caught:
        run("1 / 0")
    assert caught.value.hint == "the divisor `0` is 0"
    with pytest.raises(MathError, match="division by zero"):
        run("0 ^ -1")


@pytest.mark.parametrize("text", ["sqrt(-1)", "ln(0)", "ln(-5)", "log10(0)", "(-8) ^ 0.5"])
def test_math_errors(text: str) -> None:
    with pytest.raises(MathError) as caught:
        run(text)
    assert caught.value.hint


@pytest.mark.parametrize(
    "text",
    ["y + 1", "sqrt(1; 2)", "sqrt()", "round(1; 2; 3)", "round(1; 0.5)", "foo(1)", "sqrt + 1", "min()"],
)
def test_invalid_input(text: str) -> None:
    with pytest.raises(InvalidInput) as caught:
        run(text)
    assert caught.value.hint


def test_unknown_name_hint_lists_what_exists() -> None:
    with pytest.raises(InvalidInput, match="unknown name `y`") as caught:
        run("y + 1")
    assert "vars" in (caught.value.hint or "") and "sqrt" in (caught.value.hint or "")


@pytest.mark.parametrize("text", ["9 ^ 9 ^ 9", "2 ^ 100000", "2 ^ 10001", "10 ^ 9999 ^ 2", "exp(1000000)", "(1 / 3) ^ 9000 ^ 2"])
def test_huge_powers_are_refused_fast(text: str) -> None:
    started = time.monotonic()
    with pytest.raises(LimitExceeded):
        run(text)
    assert time.monotonic() - started < 1.0


def test_digit_limit_on_ordinary_operations() -> None:
    small = Limits(max_digits=50)
    with pytest.raises(LimitExceeded, match="too many digits"):
        run("99999999999 ^ 9", limits=small)
    assert run("99999999999 ^ 4", limits=small).exact


def test_exponent_at_the_limit_is_allowed() -> None:
    assert run("2 ^ 10000").value == F(2**10000)


def test_long_flat_chain() -> None:
    assert run("+".join(["1"] * 900)) == Num(F(900))


def steps(text: str, variables: dict[str, F] | None = None) -> list[tuple[str, list[F], F]]:
    trace = Trace()
    run(text, variables, trace)
    out = []
    for s in trace.steps:
        assert isinstance(s.result, Num)
        out.append((s.op, [i.value for i in s.inputs if isinstance(i, Num)], s.result.value))
    return out


def test_trace_in_evaluation_order() -> None:
    assert steps("620 × 24 × 30") == [
        ("multiply", [F(620), F(24)], F(14880)),
        ("multiply", [F(14880), F(30)], F(446400)),
    ]
    assert steps("1 + 2 * 3") == [("multiply", [F(2), F(3)], F(6)), ("add", [F(1), F(6)], F(7))]
    assert steps("(10 - 4) / 3") == [("subtract", [F(10), F(4)], F(6)), ("divide", [F(6), F(3)], F(2))]


def test_trace_folds_a_literal_minus() -> None:
    assert steps("-3 + 5") == [("add", [F(-3), F(5)], F(2))]
    assert steps("-(1 + 2)") == [("add", [F(1), F(2)], F(3)), ("negate", [F(3)], F(-3))]


def test_trace_functions_and_variables() -> None:
    assert steps("sqrt(16) + a", {"a": F(1)}) == [("sqrt", [F(16)], F(4)), ("add", [F(4), F(1)], F(5))]
    assert steps("max(1; 2 ^ 3)") == [("power", [F(2), F(3)], F(8)), ("max", [F(1), F(8)], F(8))]


def test_trace_of_a_bare_value() -> None:
    assert steps("5") == [("value", [F(5)], F(5))]
    assert steps("a", {"a": F(7)}) == [("value", [F(7)], F(7))]
    assert steps("-5") == [("value", [F(-5)], F(-5))]


def test_no_trace_object_no_work() -> None:
    assert run("1 + 1", trace=None) == Num(F(2))
```

- [ ] **Step 2: Run and see them fail**

Run: `uv run pytest tests/kernel/test_trace.py tests/kernel/test_evaluate.py`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** `trace.py` and `evaluate.py` per the rules.

- [ ] **Step 4: Run and see them pass**

Run: `uv run pytest tests/kernel && uv run ruff check && uv run mypy && uv run lint-imports`
Expected: PASS, all clean.

- [ ] **Step 5: Commit**

```bash
git add src/behemath/kernel tests/kernel
git commit -m "feat(kernel): exact evaluator with step trace and size limits"
```

---

### Task 5: Operation layer — models, catalogue, `execute`, area A and `health`

**Files:**
- Create: `src/behemath/kernel/arith.py`, `src/behemath/operations/__init__.py`, `src/behemath/operations/common.py`, `src/behemath/operations/arith.py`, `src/behemath/operations/health.py`, `src/behemath/catalogue.py`, `src/behemath/run.py`
- Test: `tests/kernel/test_arith.py`, `tests/test_run.py`, `tests/test_operations_arith.py`, `tests/test_health.py`

**Interfaces:**
- Consumes: everything from Tasks 1 to 4.
- Produces:
  - `kernel.arith`:
    - `percent_of(part: Num, whole: Num, trace: Trace | None) -> Num`
    - `percent_change(old: Num, new: Num, trace: Trace | None) -> tuple[Num, Num]` — (difference, percent), steps in that order.
    - `percent_apply(base: Num, percent: Num, trace: Trace | None) -> tuple[Num, Num]` — (delta, value), steps in that order.
    - `shares(values: Sequence[Num], trace: Trace | None) -> tuple[Num, list[Num]]` — (total, percentages).
    - `balance(percentages: Sequence[Fraction], places: int) -> list[Fraction]` — largest remainder.
  - `operations.common`:
    - `Number` — an annotated `str` type for number arguments: accepts `str`, `int`, `float`, `Decimal` (not `bool`); a float becomes its shortest round-trip text written without an exponent (`format(Decimal(repr(x)), "f")`); NaN and infinities are refused. JSON schema: `{"anyOf": [{"type": "number"}, {"type": "string"}]}`.
    - `CommonArgs(BaseModel)` with `model_config = ConfigDict(extra="forbid", populate_by_name=True)` and fields `steps: bool = False`, `locale: Literal["ru","kk","en"] | None = None`, `places: int | None = Field(None, ge=0, le=1000)`, `rounding: Literal["half_up","half_even"] = "half_up"`, `numbers: Literal["string","json"] = "string"`.
    - `Call` — the per-call context: `settings: Settings`, `locale`, `places`, `rounding`, `numbers`, `trace: Trace | None`; methods `number(text: str, name: str) -> Num` (parses with the call's locale; on failure re-raises `InvalidInput` with the argument name prefixed: ``"`part`: not a number: 'abc'"``), `headline(num: Num, default_places: int = 6) -> dict[str, Any]` (`value`, `exact`, `formatted`), `cell(num: Num, default_places: int = 4) -> str | int | float`, `out(text: str) -> str | int | float` (a canonical string, or the JSON number when `numbers == "json"`: `int` if integral else `float`).
    - `Result(BaseModel)` — the output base: `ok: bool`, `error: ErrorInfo | None`, `steps: list[StepOut] | None`, `steps_truncated: bool | None`; `ErrorInfo(code, message, hint: str | None)`; `StepOut(n: int, op: str, inputs: list[str | int | float], result: str | int | float, note: str | None)`; `ValueResult(Result)` adds `value`, `exact`, `formatted` (all optional, absent on `ok: false`); `Headline(BaseModel)` with `value`, `exact`, `formatted`.
  - `catalogue`:
    - `@dataclass(frozen=True) class Operation: name: str; area: str; summary: str; input_model: type[CommonArgs]; output_model: type[Result]; handler: Callable[[Any, Call], dict[str, Any]]; example: dict[str, Any]; pinned: bool = False` with property `tool` → `"behemath_" + name.replace("-", "_")`.
    - `OPERATIONS: tuple[Operation, ...]` in catalogue order; `OPERATION: Mapping[str, Operation]` by name.
  - `run`:
    - `class SchemaError(Exception)` with `detail: str` — the arguments break the operation's schema.
    - `execute(name: str, raw: Mapping[str, Any], settings: Settings) -> tuple[dict[str, Any], int]` — the result document and the CLI exit code.
    - `exit_code_of(doc: Mapping[str, Any]) -> int`.

**`execute` contract.**
1. `OPERATION[name]`; `input_model.model_validate(dict(raw))`. A `pydantic.ValidationError` → `SchemaError` whose `detail` lists each problem as `"<field>: <message>"` joined by `"; "` (fields by their wire name; no input values echoed).
2. Build `Call` (`locale` = argument, else `settings.locale`; `trace = Trace()` only when `steps` is true).
3. Call the handler. A `BehemathError` → `{"ok": false, "error": {"code", "message", "hint"}}` (no `hint` key when it is `None`) and its `exit_code`. On success the handler's dict gets `"ok": True` as its first key and exit 0.
4. When `steps` is true (success only): `doc["steps"]` = the trace's steps as `{"n", "op", "inputs", "result"}` plus `"note"` when set. A step's numbers are written by `Call.step(num)`: the whole value when exact and terminating, else rounded to `max(places or 0, 6)` places. Then, if `doc` has a `"value"` and the last step's `result` differs from it, append a final step `{"op": "round", "inputs": [<that last result>], "result": doc["value"]}`, so the last step always equals the answer (spec 12). `steps_truncated: true` is added only when the trace was cut (and no `round` step is appended then).
5. Any other exception propagates (the surfaces report it as internal).
6. No trace object is created when `steps` is false.

**Area A verbs** (input fields beyond `CommonArgs`; `Number` unless noted):

| Verb | Input | Success document (after `ok`) |
|---|---|---|
| `calculate` | `expression: str`, `vars: dict[str, Number] = {}` | `value`, `exact`, `formatted` |
| `percent-of` | `part`, `whole` | `value`, `exact`, `formatted` — `part / whole × 100`; `whole` 0 → `math_error` |
| `percent-change` | `old`, `new` | `value` (the % change), `exact`, `formatted`, `difference: {value, exact, formatted}` — `(new − old) / abs(old) × 100`; `old` 0 → `math_error` with hint "a change from 0 has no percentage" |
| `percent-apply` | `base`, `percent` | `value` (`base × (1 + percent/100)`), `exact`, `formatted`, `delta: {value, exact, formatted}` |
| `shares` | `values: list[Number]` (min 1), `labels: list[str] \| None`, `balance: bool = False` | `total: {value, exact, formatted}`, `shares: [{label?, value, share_pct, exact}]`, `balanced: bool` |
| `round` | `value`, `significant: int \| None` (ge 1); uses common `places` | `value`, `exact`, `formatted` |
| `format` | `value` | `value`, `exact`, `formatted` |

Details:
- `calculate`: variable names must match `[^\W\d]\w*` and must not be a function or constant name, else `invalid_input`. Parse with `declared=set(vars)`; the expression length limit applies.
- `percent-of` trace: `divide` then `multiply` by 100. `percent-change` trace: `subtract` (the difference), `abs` only when `old` is negative, `divide`, `multiply`. `percent-apply` trace: `divide` (percent / 100), `multiply` (the delta), `add`.
- `shares`: a negative value → `invalid_input` ("shares need non-negative values", hint names the index and label); a zero total → `math_error`; `labels` of another length than `values` → `invalid_input`. `share_pct` uses table places (default 4). With `balance: true` the percentages are rounded by largest remainder at those places so they sum to exactly 100 (ties go to the earlier item), every item's `exact` reflects whether its written share equals the true one, and `balanced` is `true`. Trace: one `sum` step, then one `share` step per value; with balance, a final `balance` step with a note.
- `round`: `places` and `significant` together → `invalid_input` (hint: give one). Neither → 0 places. `exact` is `true` only when nothing was dropped. Trace: one `round` step.
- `format`: the value as given (rounded only if `places` is given). Trace: one `value` step.

`health` (no input beyond `CommonArgs`): `{"ok": true, "healthy": bool, "version": "0.1.0", "libraries": {"python": "3.12.x", "beheaxi": "…", "pydantic": "…", "sympy": "…", "fastmcp": "…" or absent}, "selftest": [{"area": "A", "case": "620 × 24 × 30", "ok": true}]}`. Library versions come from `importlib.metadata.version` (no library is imported for it; a missing one is left out). The self-test runs `execute("calculate", {"expression": "620 × 24 × 30"}, settings)` and checks for `"446400"`; `healthy` is true when every case passed. `health` lives outside the kernel because it reads package metadata. Because the catalogue imports `operations.health`, the self-test list is a module-level tuple of `(area, case, callable)` in `operations/health.py` that later milestones extend; `health` calls the kernel functions directly rather than `execute`, to avoid an import cycle with `run`.

Catalogue order and pins: `calculate` (pinned), `percent-of`, `percent-change`, `percent-apply`, `shares`, `round`, `format`, `health` (pinned). Summaries, one line each, written for a model choosing a tool, e.g. `calculate`: "Evaluate an arithmetic expression exactly (+ - * / ^, sqrt, ln, …); use it instead of computing yourself." Every `example` is a valid argument document for its operation (used by parity tests and docs).

- [ ] **Step 1: Write the failing tests**

`tests/kernel/test_arith.py`:

```python
from fractions import Fraction as F

import pytest

from behemath.kernel.arith import balance, percent_apply, percent_change, percent_of, shares
from behemath.kernel.errors import InvalidInput, MathError
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace


def n(x: int | str) -> Num:
    return Num(F(x))


def test_percent_of() -> None:
    assert percent_of(n(45), n(180), None) == n(25)
    assert percent_of(n(1), n(3), None) == Num(F(100, 3))
    with pytest.raises(MathError):
        percent_of(n(1), n(0), None)


def test_percent_change() -> None:
    assert percent_change(n(200), n(250), None) == (n(50), n(25))
    assert percent_change(n(250), n(200), None) == (n(-50), n(-20))
    assert percent_change(n(-200), n(-100), None) == (n(100), n(50))  # a rise from a negative base
    with pytest.raises(MathError) as caught:
        percent_change(n(0), n(5), None)
    assert "from 0" in (caught.value.hint or "")


def test_percent_apply() -> None:
    assert percent_apply(n(200), n(15), None) == (n(30), n(230))
    assert percent_apply(n(-200), n(-10), None) == (n(20), n(-180))


def test_shares() -> None:
    total, pcts = shares([n(1), n(1), n(2)], None)
    assert total == n(4) and pcts == [n(25), n(25), n(50)]
    with pytest.raises(MathError):
        shares([n(0), n(0)], None)
    with pytest.raises(InvalidInput):
        shares([n(5), n(-1)], None)


def test_balance_largest_remainder() -> None:
    thirds = [F(100, 3)] * 3
    assert balance(thirds, 2) == [F("33.34"), F("33.33"), F("33.33")]
    assert sum(balance(thirds, 0)) == 100
    assert balance([F(50), F(50)], 2) == [F(50), F(50)]
    sevenths = [F(100, 7)] * 7
    out = balance(sevenths, 1)
    assert sum(out) == 100 and out[:5] == [F("14.3")] * 5 and out[5:] == [F("14.2")] * 2


def test_traces() -> None:
    trace = Trace()
    percent_apply(n(200), n(15), trace)
    assert [s.op for s in trace.steps] == ["divide", "multiply", "add"]
    trace = Trace()
    percent_change(n(-200), n(-100), trace)
    assert [s.op for s in trace.steps] == ["subtract", "abs", "divide", "multiply"]
    trace = Trace()
    shares([n(1), n(3)], trace)
    assert [s.op for s in trace.steps] == ["sum", "share", "share"]
```

`tests/test_run.py`:

```python
import pytest

from behemath.catalogue import OPERATION, OPERATIONS
from behemath.config import Settings
from behemath.kernel.limits import Limits
from behemath.run import SchemaError, execute, exit_code_of

S = Settings()


def test_catalogue_shape() -> None:
    names = [op.name for op in OPERATIONS]
    assert names == ["calculate", "percent-of", "percent-change", "percent-apply", "shares", "round", "format", "health"]
    assert [op.name for op in OPERATIONS if op.pinned] == ["calculate", "health"]
    assert OPERATION["percent-of"].tool == "behemath_percent_of"
    for op in OPERATIONS:
        assert op.summary and not op.summary.endswith("\n") and len(op.summary) < 200


def test_success_document() -> None:
    doc, code = execute("calculate", {"expression": "620 × 24 × 30"}, S)
    assert (doc, code) == ({"ok": True, "value": "446400", "exact": True, "formatted": "446,400"}, 0)
    assert list(doc)[0] == "ok"
    assert "steps" not in doc


def test_locale_from_argument_then_settings() -> None:
    assert execute("calculate", {"expression": "620 * 720", "locale": "ru"}, S)[0]["formatted"] == "446 400"
    assert execute("calculate", {"expression": "1 385,1 * 2"}, Settings(locale="ru"))[0]["value"] == "2770.2"


@pytest.mark.parametrize(
    ("args", "code", "exit_code"),
    [
        ({"expression": "1 / 0"}, "math_error", 12),
        ({"expression": "1 +"}, "invalid_input", 11),
        ({"expression": "2 ^ 100000"}, "limit_exceeded", 13),
    ],
)
def test_domain_failures_are_data(args: dict[str, object], code: str, exit_code: int) -> None:
    doc, got = execute("calculate", args, S)
    assert got == exit_code == exit_code_of(doc)
    assert doc["ok"] is False and doc["error"]["code"] == code and doc["error"]["message"]
    assert set(doc) == {"ok", "error"}


def test_error_without_hint_has_no_hint_key() -> None:
    doc, _ = execute("calculate", {"expression": "1 / 0"}, S)
    assert doc["error"] == {"code": "math_error", "message": "division by zero", "hint": "the divisor `0` is 0"}


@pytest.mark.parametrize(
    ("args", "word"),
    [
        ({}, "expression"),
        ({"expression": 5}, "expression"),
        ({"expression": "1", "places": -1}, "places"),
        ({"expression": "1", "rounding": "up"}, "rounding"),
        ({"expression": "1", "locale": "de"}, "locale"),
        ({"expression": "1", "bogus": 1}, "bogus"),
        ({"expression": "1", "steps": "maybe"}, "steps"),
        ({"expression": "1", "vars": {"a": True}}, "vars"),
    ],
)
def test_schema_problems(args: dict[str, object], word: str) -> None:
    with pytest.raises(SchemaError) as caught:
        execute("calculate", args, S)
    assert word in caught.value.detail


def test_schema_error_does_not_echo_values() -> None:
    with pytest.raises(SchemaError) as caught:
        execute("calculate", {"expression": "1", "locale": "secret-value"}, S)
    assert "secret-value" not in caught.value.detail


def test_unknown_operation() -> None:
    with pytest.raises(KeyError):
        execute("nope", {}, S)


def test_steps() -> None:
    doc, _ = execute("calculate", {"expression": "620 × 24 × 30", "steps": True}, S)
    assert doc["steps"] == [
        {"n": 1, "op": "multiply", "inputs": ["620", "24"], "result": "14880"},
        {"n": 2, "op": "multiply", "inputs": ["14880", "30"], "result": "446400"},
    ]
    assert "steps_truncated" not in doc


def test_steps_end_at_the_answer_when_rounded() -> None:
    doc, _ = execute("calculate", {"expression": "10 / 3", "steps": True, "places": 2}, S)
    assert doc["value"] == "3.33" and doc["exact"] is False
    assert doc["steps"] == [
        {"n": 1, "op": "divide", "inputs": ["10", "3"], "result": "3.333333"},
        {"n": 2, "op": "round", "inputs": ["3.333333"], "result": "3.33"},
    ]


def test_steps_truncated() -> None:
    doc, _ = execute("calculate", {"expression": "+".join(["1"] * 250), "steps": True}, S)
    assert doc["value"] == "250" and len(doc["steps"]) == 200 and doc["steps_truncated"] is True


def test_numbers_json() -> None:
    doc, _ = execute("calculate", {"expression": "0.1 + 0.2", "numbers": "json", "steps": True}, S)
    assert doc["value"] == 0.3 and isinstance(doc["value"], float)
    assert doc["steps"][0] == {"n": 1, "op": "add", "inputs": [0.1, 0.2], "result": 0.3}
    doc, _ = execute("calculate", {"expression": "2 * 3", "numbers": "json"}, S)
    assert doc["value"] == 6 and isinstance(doc["value"], int)
    assert doc["formatted"] == "6"


def test_limits_come_from_settings() -> None:
    tight = Settings(limits=Limits(max_expression_chars=5))
    doc, code = execute("calculate", {"expression": "1 + 1 + 1"}, tight)
    assert code == 13 and doc["error"]["code"] == "limit_exceeded"


@pytest.mark.parametrize("op", OPERATIONS, ids=lambda op: op.name)
def test_every_example_runs_and_fits_its_output_model(op) -> None:  # type: ignore[no-untyped-def]
    doc, code = execute(op.name, {**op.example, "steps": True}, S)
    assert code == 0 and doc["ok"] is True
    op.output_model.model_validate(doc)
    if "value" in doc:
        assert doc["steps"][-1]["result"] == doc["value"]


@pytest.mark.parametrize("op", OPERATIONS, ids=lambda op: op.name)
def test_failures_fit_the_output_model(op) -> None:  # type: ignore[no-untyped-def]
    op.output_model.model_validate({"ok": False, "error": {"code": "math_error", "message": "m"}})
```

`tests/test_operations_arith.py`:

```python
import pytest

from behemath.config import Settings
from behemath.run import SchemaError, execute

S = Settings()


def ok(name: str, **args: object) -> dict[str, object]:
    doc, code = execute(name, args, S)
    assert code == 0, doc
    return doc


def fail(name: str, **args: object) -> tuple[str, dict[str, object]]:
    doc, code = execute(name, args, S)
    assert code != 0 and doc["ok"] is False
    return doc["error"]["code"], doc["error"]  # type: ignore[index,return-value]


# --- calculate ---------------------------------------------------------------------------


def test_calculate_acceptance_cases() -> None:
    assert ok("calculate", expression="0.1 + 0.2") == {"ok": True, "value": "0.3", "exact": True, "formatted": "0.3"}
    assert ok("calculate", expression="620 × 24 × 30")["value"] == "446400"


def test_calculate_inexact() -> None:
    doc = ok("calculate", expression="1 / 3")
    assert (doc["value"], doc["exact"]) == ("0.333333", False)
    doc = ok("calculate", expression="sqrt(2)", places=10)
    assert (doc["value"], doc["exact"]) == ("1.4142135624", False)
    doc = ok("calculate", expression="2 / 3", places=2, rounding="half_even")
    assert doc["value"] == "0.67"


def test_calculate_vars_as_json_numbers_and_strings() -> None:
    assert ok("calculate", expression="a + b", vars={"a": 0.1, "b": 0.2})["value"] == "0.3"
    assert ok("calculate", expression="a + b", vars={"a": 0.1, "b": 0.2})["exact"] is True
    assert ok("calculate", expression="price * qty", vars={"price": "1 385,1", "qty": 2}, locale="ru")["formatted"] == "2 770,2"
    assert ok("calculate", expression="x * 2", vars={"x": 21})["value"] == "42"


def test_calculate_ru_forms() -> None:
    doc = ok("calculate", expression="1 385,1 + 2,5 млн", locale="ru")
    assert (doc["value"], doc["formatted"]) == ("2501385.1", "2 501 385,1")


@pytest.mark.parametrize("name", ["sqrt", "pi", "2a", "a-b", ""])
def test_calculate_bad_variable_names(name: str) -> None:
    code, error = fail("calculate", expression="1", vars={name: 1})
    assert code == "invalid_input" and error["hint"]


def test_calculate_bad_variable_value() -> None:
    code, error = fail("calculate", expression="a", vars={"a": "abc"})
    assert code == "invalid_input" and "`vars.a`" in str(error["message"])


def test_calculate_ambiguous_comma_is_refused_with_a_way_out() -> None:
    code, error = fail("calculate", expression="max(1,5)")
    assert code == "invalid_input" and "max(1, 5)" in str(error["hint"])
    code, error = fail("calculate", expression="1,5 + 1")
    assert code == "invalid_input" and "locale" in str(error["hint"])


def test_float_arguments_do_not_leak_float_error() -> None:
    doc = ok("percent-of", part=0.1, whole=0.3)
    assert doc["value"] == "33.333333"
    assert ok("percent-apply", base=0.1, percent=200)["value"] == "0.3"
    assert ok("format", value=1e21)["value"] == "1000000000000000000000"
    assert ok("format", value=1.5e-7)["value"] == "0.00000015"


def test_nan_is_a_schema_problem() -> None:
    with pytest.raises(SchemaError):
        execute("format", {"value": float("nan")}, S)
    with pytest.raises(SchemaError):
        execute("format", {"value": True}, S)


# --- percent-* ---------------------------------------------------------------------------


def test_percent_of() -> None:
    assert ok("percent-of", part=45, whole=180) == {"ok": True, "value": "25", "exact": True, "formatted": "25"}
    assert ok("percent-of", part="45", whole="1 800", locale="ru")["value"] == "2.5"
    assert fail("percent-of", part=1, whole=0)[0] == "math_error"
    code, error = fail("percent-of", part="abc", whole=1)
    assert code == "invalid_input" and "`part`" in str(error["message"])


def test_percent_of_steps() -> None:
    doc = ok("percent-of", part=45, whole=180, steps=True)
    assert doc["steps"] == [
        {"n": 1, "op": "divide", "inputs": ["45", "180"], "result": "0.25"},
        {"n": 2, "op": "multiply", "inputs": ["0.25", "100"], "result": "25"},
    ]


def test_percent_change() -> None:
    doc = ok("percent-change", old=200, new=250)
    assert (doc["value"], doc["exact"]) == ("25", True)
    assert doc["difference"] == {"value": "50", "exact": True, "formatted": "50"}
    assert ok("percent-change", old=3, new=4)["value"] == "33.333333"
    assert fail("percent-change", old=0, new=4)[0] == "math_error"
    steps = ok("percent-change", old=200, new=250, steps=True)["steps"]
    assert [s["op"] for s in steps] == ["subtract", "divide", "multiply"]  # type: ignore[union-attr,index]
    assert steps[-1]["result"] == "25"  # type: ignore[index]


def test_percent_apply() -> None:
    doc = ok("percent-apply", base=200, percent=15)
    assert doc["value"] == "230" and doc["delta"] == {"value": "30", "exact": True, "formatted": "30"}
    assert ok("percent-apply", base="-200", percent="-10")["value"] == "-180"
    assert ok("percent-apply", base=1000, percent="12,5", locale="ru")["formatted"] == "1 125"


# --- shares ------------------------------------------------------------------------------


def test_shares() -> None:
    doc = ok("shares", values=[1, 1, 2], labels=["a", "b", "c"])
    assert doc["total"] == {"value": "4", "exact": True, "formatted": "4"}
    assert doc["shares"] == [
        {"label": "a", "value": "1", "share_pct": "25", "exact": True},
        {"label": "b", "value": "1", "share_pct": "25", "exact": True},
        {"label": "c", "value": "2", "share_pct": "50", "exact": True},
    ]
    assert doc["balanced"] is False


def test_shares_unbalanced_thirds_do_not_sum_to_100() -> None:
    doc = ok("shares", values=[1, 1, 1])
    assert [s["share_pct"] for s in doc["shares"]] == ["33.3333"] * 3  # type: ignore[union-attr]
    assert all(s["exact"] is False for s in doc["shares"])  # type: ignore[union-attr]
    assert "label" not in doc["shares"][0]  # type: ignore[index]


def test_shares_balanced() -> None:
    doc = ok("shares", values=[1, 1, 1], balance=True, places=2)
    assert [s["share_pct"] for s in doc["shares"]] == ["33.34", "33.33", "33.33"]  # type: ignore[union-attr]
    assert doc["balanced"] is True
    steps = ok("shares", values=[1, 1, 1], balance=True, places=2, steps=True)["steps"]
    assert [s["op"] for s in steps] == ["sum", "share", "share", "share", "balance"]  # type: ignore[union-attr]
    assert steps[-1]["note"]  # type: ignore[index]


def test_shares_failures() -> None:
    assert fail("shares", values=[0, 0])[0] == "math_error"
    code, error = fail("shares", values=[5, -1], labels=["a", "b"])
    assert code == "invalid_input" and "b" in str(error["hint"])
    assert fail("shares", values=[1, 2], labels=["a"])[0] == "invalid_input"
    with pytest.raises(SchemaError):
        execute("shares", {"values": []}, S)
    with pytest.raises(SchemaError):
        execute("shares", {"values": "1,2"}, S)


# --- round, format -----------------------------------------------------------------------


def test_round() -> None:
    assert ok("round", value="2.5") == {"ok": True, "value": "3", "exact": False, "formatted": "3"}
    assert ok("round", value="2.5", rounding="half_even")["value"] == "2"
    assert ok("round", value="1385.149", places=1)["value"] == "1385.1"
    assert ok("round", value="1385.1", places=3) == {"ok": True, "value": "1385.1", "exact": True, "formatted": "1,385.1"}
    assert ok("round", value=123456, significant=2)["value"] == "120000"
    assert ok("round", value="0.00125", significant=2)["value"] == "0.0013"
    code, error = fail("round", value=1, places=1, significant=1)
    assert code == "invalid_input" and error["hint"]
    with pytest.raises(SchemaError):
        execute("round", {"value": 1, "significant": 0}, S)
    assert ok("round", value="2.5", steps=True)["steps"] == [{"n": 1, "op": "round", "inputs": ["2.5"], "result": "3"}]


def test_format() -> None:
    assert ok("format", value="1385.1", locale="ru") == {"ok": True, "value": "1385.1", "exact": True, "formatted": "1 385,1"}
    assert ok("format", value="1 385,1", locale="kk")["formatted"] == "1 385,1"
    assert ok("format", value=446400)["formatted"] == "446,400"
    assert ok("format", value="5 тыс", locale="ru")["formatted"] == "5 000"
    assert ok("format", value="1234.5678", places=2)["formatted"] == "1,234.57"
    assert fail("format", value="12 apples")[0] == "invalid_input"
```

`tests/test_health.py`:

```python
import sys

from behemath import __version__
from behemath.config import Settings
from behemath.run import execute


def test_health() -> None:
    doc, code = execute("health", {}, Settings())
    assert code == 0 and doc["ok"] is True and doc["healthy"] is True
    assert doc["version"] == __version__
    assert doc["libraries"]["python"] == ".".join(map(str, sys.version_info[:3]))
    assert {"beheaxi", "pydantic", "sympy"} <= set(doc["libraries"])
    assert doc["selftest"] == [{"area": "A", "case": "620 × 24 × 30", "ok": True}]


def test_health_does_not_import_sympy() -> None:
    import subprocess

    code = (
        "import sys\n"
        "from behemath.config import Settings\n"
        "from behemath.run import execute\n"
        "execute('health', {}, Settings()); execute('calculate', {'expression': '1+1'}, Settings())\n"
        "assert 'sympy' not in sys.modules and 'fastmcp' not in sys.modules\n"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
```

- [ ] **Step 2: Run and see them fail**

Run: `uv run pytest tests/kernel/test_arith.py tests/test_run.py tests/test_operations_arith.py tests/test_health.py`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** the seven files per the contracts above. `Number` is built with `Annotated[str, BeforeValidator(...), WithJsonSchema({"anyOf": [{"type": "number"}, {"type": "string"}]})]`. Handlers are plain functions `def calculate(args: CalculateArgs, call: Call) -> dict[str, Any]`. Model field names equal wire names in M1 (no aliases are needed yet).

- [ ] **Step 4: Run and see them pass**

Run: `uv run pytest && uv run ruff check && uv run ruff format --check && uv run mypy && uv run lint-imports`
Expected: PASS, all clean.

- [ ] **Step 5: Commit**

```bash
git add src tests
git commit -m "feat: operation catalogue, execute, arithmetic verbs and health"
```

---

### Task 6: CLI

**Files:**
- Create: `src/behemath/cli.py`
- Modify: `scripts/ci.sh` (drop the `if` guard around conformance)
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `OPERATIONS`, `Operation` (Task 5); `execute`, `SchemaError` (Task 5); `load_settings`, `ConfigError` (Task 1); `beheaxi.BeheaxiApp`, `Status`, `UsageError`.
- Produces: `behemath.cli.app: BeheaxiApp`; `behemath.cli.main(argv: list[str] | None = None) -> None` (raises `SystemExit(code)`); `behemath.cli.cli_options(model: type[BaseModel]) -> list[tuple[str, type]]` (wire name and `str`/`int`/`bool` for every field that has a scalar form, in field order).

**Behaviour (spec 8.2).**
- One verb per catalogue entry, registered with `app.command(name=op.name, pinned=op.pinned)`. The verb function is generated: its signature has one keyword-only parameter per scalar field, each `Annotated[<type> | None, typer.Option("--<wire-name-with-hyphens>")]` with default `None`, plus `input: Annotated[str | None, typer.Option("--input")] = None`. Its docstring is the operation's summary. beheaxi reads `inspect.signature` and `typing.get_type_hints`, so set `__signature__`, `__annotations__`, `__name__` and `__doc__` on the function. A parameter whose wire name is a Python keyword gets a trailing underscore in its Python name (`for` → `for_`) and keeps the wire name in the option.
- A field is scalar when its JSON-schema property (by alias) is `string`, `number`, `integer`, `boolean`, or an `anyOf` containing one of those; `boolean` → `bool`, `integer` → `int`, everything else → `str`. Fields that are only arrays or objects (`vars`, `values`, `labels`) come through `--input`.
- The call document: start from `--input` (a file path, or `-` for stdin) parsed with `json.loads(text, parse_float=Decimal)`; then every option given on the command line overrides its key.
  - stdin that is a terminal → `UsageError("--input - needs piped input", detail="stdin is a terminal; pipe a JSON document or pass a file")`.
  - a missing or unreadable file, malformed JSON, or a document that is not an object → `UsageError` (exit 2).
  - a document larger than `limits.max_input_bytes` → the `limit_exceeded` document on stdout, exit 13 (read at most `max_input_bytes + 1` bytes).
- `SchemaError` → `UsageError("invalid arguments", detail=err.detail)`; `ConfigError` → `UsageError("invalid configuration", detail=str(err))`.
- Output: with `--json`, `app.emit(doc)` — the single document on stdout for success **and** for `ok: false`; then `raise SystemExit(code)` when the code is not 0.
- Human mode (no `--json`): on success print `formatted` when the document has one, else the document as indented JSON (`ensure_ascii=False`); with `--steps` follow it with a numbered list, one line per step: `1. multiply 620, 24 = 14880` (a note is appended in parentheses). On `ok: false` print `error: <message>` and, if present, `hint: <hint>` to stderr, nothing on stdout, and exit with the code.
- Dashboard: `@app.status()` returns `Status(state={"version": __version__, "operations": len(OPERATIONS), "locale": <settings locale>}, suggest=['behemath calculate --expression "620 × 24 × 30" --steps', "behemath describe --json"])`. A broken configuration must not break the dashboard or `describe`: report `locale: "invalid configuration"` there.
- `main` is `raise SystemExit(app.main(argv))`.

- [ ] **Step 1: Write the failing tests** (`tests/test_cli.py`)

```python
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from behemath.catalogue import OPERATIONS
from behemath.cli import app, cli_options
from behemath.catalogue import OPERATION


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in [n for n in os.environ if n.startswith("BEHEMATH_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = app.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_calculate_json(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, "calculate", "--expression", "620 × 24 × 30", "--json")
    assert code == 0 and err == ""
    assert json.loads(out) == {"ok": True, "value": "446400", "exact": True, "formatted": "446,400"}


def test_global_flag_position_and_steps(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "--json", "calculate", "--expression", "0.1 + 0.2", "--steps")
    doc = json.loads(out)
    assert code == 0 and doc["value"] == "0.3" and doc["steps"][0]["op"] == "add"


def test_an_expression_starting_with_minus(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "calculate", "--expression", "-3 + 5", "--json")
    assert code == 0 and json.loads(out)["value"] == "2"


def test_negative_option_values(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "percent-apply", "--base", "-200", "--percent", "-10", "--json")
    assert code == 0 and json.loads(out)["value"] == "-180"


def test_integer_and_enum_options(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "calculate", "--expression", "2 / 3", "--places", "2", "--rounding", "half_even", "--locale", "ru", "--json")
    assert code == 0 and json.loads(out) == {"ok": True, "value": "0.67", "exact": False, "formatted": "0,67"}


def test_locale_from_env(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEHEMATH_LOCALE", "ru")
    _, out, _ = run(capsys, "calculate", "--expression", "1 385,1 * 2", "--json")
    assert json.loads(out)["formatted"] == "2 770,2"


@pytest.mark.parametrize(
    ("argv", "exit_code", "code"),
    [
        (["calculate", "--expression", "1 / 0"], 12, "math_error"),
        (["calculate", "--expression", "1 +"], 11, "invalid_input"),
        (["calculate", "--expression", "2 ^ 100000"], 13, "limit_exceeded"),
    ],
)
def test_domain_failures_go_to_stdout(capsys: pytest.CaptureFixture[str], argv: list[str], exit_code: int, code: str) -> None:
    got, out, err = run(capsys, *argv, "--json")
    assert got == exit_code and err == ""
    doc = json.loads(out)
    assert doc["ok"] is False and doc["error"]["code"] == code


@pytest.mark.parametrize(
    "argv",
    [
        ["calculate"],  # the required argument is missing
        ["calculate", "--expression", "1", "--places", "-1"],
        ["calculate", "--expression", "1", "--places", "two"],
        ["calculate", "--expression", "1", "--rounding", "up"],
        ["calculate", "--expression", "1", "--bogus", "1"],
        ["calculate", "1 + 1"],  # no positional arguments
        ["nope"],
    ],
)
def test_usage_errors(capsys: pytest.CaptureFixture[str], argv: list[str]) -> None:
    code, out, err = run(capsys, *argv, "--json")
    assert code == 2 and out == ""
    envelope = json.loads(err)["error"]
    assert envelope["type"] == "usage" and envelope["code"] == 2


def test_missing_argument_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    _, _, err = run(capsys, "percent-of", "--part", "1", "--json")
    assert "whole" in json.loads(err)["error"]["detail"]


def test_input_file_and_option_override(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    doc = tmp_path / "in.json"
    doc.write_text(json.dumps({"expression": "a + b", "vars": {"a": 0.1, "b": 0.2}, "locale": "ru", "places": 1}))
    code, out, _ = run(capsys, "calculate", "--input", str(doc), "--json")
    assert code == 0 and json.loads(out)["value"] == "0.3" and json.loads(out)["exact"] is True
    code, out, _ = run(capsys, "calculate", "--input", str(doc), "--expression", "a * 10 + b", "--json")
    assert json.loads(out)["value"] == "1.2"


def test_input_keeps_json_numbers_exact(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    doc = tmp_path / "in.json"
    doc.write_text('{"values": [0.1, 0.2, 12345678901234567890.123], "balance": true}')
    code, out, _ = run(capsys, "shares", "--input", str(doc), "--json")
    assert code == 0 and json.loads(out)["total"]["value"] == "12345678901234567890.423"


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '"text"'])
def test_bad_input_documents(capsys: pytest.CaptureFixture[str], tmp_path: Path, content: str) -> None:
    doc = tmp_path / "in.json"
    doc.write_text(content)
    code, out, err = run(capsys, "calculate", "--input", str(doc), "--json")
    assert code == 2 and out == "" and json.loads(err)["error"]["type"] == "usage"


def test_missing_input_file(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code, _, err = run(capsys, "calculate", "--input", str(tmp_path / "absent.json"), "--json")
    assert code == 2 and "absent.json" in json.loads(err)["error"]["detail"]


def test_input_over_the_size_limit(capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEHEMATH_MAX_INPUT_BYTES", "20")
    doc = tmp_path / "in.json"
    doc.write_text(json.dumps({"expression": "1 + 1 + 1 + 1 + 1"}))
    code, out, _ = run(capsys, "calculate", "--input", str(doc), "--json")
    assert code == 13 and json.loads(out)["error"]["code"] == "limit_exceeded"


def test_bad_configuration_is_a_usage_error(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEHEMATH_LOCALE", "de")
    code, _, err = run(capsys, "calculate", "--expression", "1", "--json")
    assert code == 2 and "locale" in json.loads(err)["error"]["detail"]
    code, out, _ = run(capsys, "describe", "--json")
    assert code == 0 and json.loads(out)["tool"] == "behemath"
    code, out, _ = run(capsys, "--json")
    assert code == 0 and json.loads(out)["state"]["locale"] == "invalid configuration"


def test_human_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "calculate", "--expression", "620 × 24 × 30", "--steps", "--locale", "ru")
    assert code == 0
    assert out.splitlines() == ["446 400", "1. multiply 620, 24 = 14880", "2. multiply 14880, 30 = 446400"]
    code, out, err = run(capsys, "calculate", "--expression", "1 / 0")
    assert code == 12 and out == ""
    assert "error: division by zero" in err and "hint: the divisor `0` is 0" in err
    code, out, _ = run(capsys, "shares", "--input", "/dev/null")
    assert code == 2


def test_describe_manifest(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "describe", "--json")
    manifest = json.loads(out)
    assert code == 0 and manifest["tool"] == "behemath"
    verbs = {v["name"]: v for v in manifest["verbs"]}
    assert list(verbs) == [op.name for op in OPERATIONS]
    assert [name for name, v in verbs.items() if v["pinned"]] == ["calculate", "health"]
    assert not any(v["mutating"] for v in verbs.values())
    assert not any(a["required"] for v in verbs.values() for a in v["args"])  # every argument is an option
    args = {a["name"]: a["type"] for a in verbs["calculate"]["args"]}
    assert args == {
        "--expression": "string", "--steps": "boolean", "--locale": "string", "--places": "integer",
        "--rounding": "string", "--numbers": "string", "--input": "string",
    }
    assert "--values" not in {a["name"] for a in verbs["shares"]["args"]}
    assert "--balance" in {a["name"] for a in verbs["shares"]["args"]}


def test_cli_options() -> None:
    options = dict(cli_options(OPERATION["round"].input_model))
    assert options["value"] is str and options["significant"] is int and options["steps"] is bool
    assert "vars" not in dict(cli_options(OPERATION["calculate"].input_model))


def test_dashboard(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "--json")
    doc = json.loads(out)
    assert code == 0 and doc["state"]["operations"] == len(OPERATIONS) and doc["suggest"]


def binary(*argv: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("BEHEMATH_")}
    return subprocess.run(
        [sys.executable, "-m", "behemath", *argv], capture_output=True, text=True, check=False, env=env,
        input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
    )


def test_real_process_exit_codes_and_stdin() -> None:
    done = binary("calculate", "--input", "-", "--json", stdin='{"expression": "a * 2", "vars": {"a": 21}}')
    assert done.returncode == 0 and json.loads(done.stdout)["value"] == "42"
    assert binary("calculate", "--expression", "1 / 0", "--json").returncode == 12
    assert binary("calculate", "--json").returncode == 2


def test_cold_calculate_does_not_import_sympy() -> None:
    code = (
        "import sys\n"
        "from behemath.cli import app\n"
        "assert app.main(['calculate', '--expression', '1+1', '--json']) == 0\n"
        "assert 'sympy' not in sys.modules and 'fastmcp' not in sys.modules\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_conformance() -> None:
    from beheaxi.conformance.runner import run_conformance

    report = run_conformance([sys.executable, "-m", "behemath"])
    assert report.ok, [(c.name, c.detail) for c in report.failures]
```

- [ ] **Step 2: Run and see them fail**

Run: `uv run pytest tests/test_cli.py`
Expected: FAIL (`ModuleNotFoundError: behemath.cli`).

- [ ] **Step 3: Implement `cli.py`.** The verb generator, as proven in a spike against beheaxi 0.2.3 and Typer 0.29:

```python
def _verb(op: Operation) -> Callable[..., None]:
    options = cli_options(op.input_model)
    wire = {_py_name(name): name for name, _ in options}

    def verb(**given: Any) -> None:
        _run(op, wire, given)

    params = []
    annotations: dict[str, Any] = {}
    for name, kind in [*options, ("input", str)]:
        annotation = Annotated[Optional[kind], typer.Option("--" + name.replace("_", "-"))]  # noqa: UP045
        py = _py_name(name)
        params.append(inspect.Parameter(py, inspect.Parameter.KEYWORD_ONLY, default=None, annotation=annotation))
        annotations[py] = annotation
    verb.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
    verb.__annotations__ = annotations
    verb.__name__ = op.name.replace("-", "_")
    verb.__doc__ = op.summary
    return verb


def _py_name(wire: str) -> str:
    name = wire.replace("-", "_")
    return name + "_" if keyword.iskeyword(name) else name


for _op in OPERATIONS:
    app.command(name=_op.name, pinned=_op.pinned)(_verb(_op))
```

`Optional[kind]` is deliberate: Typer resolves the annotation at runtime and `kind | None` with a variable is not a valid annotation expression for it. If an operation ever has a field named `input`, registration must fail loudly (assert it).

- [ ] **Step 4: Drop the guard in `scripts/ci.sh`** so the last line is unconditional: `uv run beheaxi conformance behemath`.

- [ ] **Step 5: Run and see them pass**

Run: `bash scripts/ci.sh`
Expected: all checks pass; conformance prints every check as passed.

- [ ] **Step 6: Commit**

```bash
git add src/behemath/cli.py tests/test_cli.py scripts/ci.sh
git commit -m "feat(cli): beheaxi CLI generated from the operation catalogue"
```

---

### Task 7: MCP server and surface parity

**Files:**
- Create: `src/behemath/mcp_surface.py`, `src/behemath/mcp_main.py`
- Test: `tests/test_mcp.py`, `tests/test_parity.py`

**Interfaces:**
- Consumes: `OPERATIONS`, `execute`, `SchemaError`, `load_settings`, `Settings`; `fastmcp`, `mcp_types`.
- Produces: `mcp_surface.build_server(settings: Settings) -> FastMCP`; `mcp_surface.main(argv: Sequence[str] | None = None) -> None`; `mcp_main.main(argv: Sequence[str] | None = None) -> None`.

**Behaviour (spec 8.3).**
- `build_server` returns `FastMCP("behemath", instructions=…)` with one tool per operation. The instructions, one short paragraph: behemath computes; pass numbers, expressions and rows as arguments and copy the returned `value`/`formatted` into the answer; never compute yourself; `steps: true` returns how the answer was reached; a result with `exact: false` is rounded.
- Each tool is a `fastmcp.tools.base.Tool` subclass (the pattern behesid uses), proven in a spike against FastMCP 4.2:

```python
class OperationTool(Tool):
    _op: Operation = PrivateAttr()
    _settings: Settings = PrivateAttr()

    @classmethod
    def of(cls, op: Operation, settings: Settings) -> OperationTool:
        tool = cls(
            name=op.tool,
            title=f"behemath {op.name}",
            description=op.summary,
            parameters=op.input_model.model_json_schema(by_alias=True),
            output_schema=op.output_model.model_json_schema(by_alias=True, mode="serialization"),
            annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False),
            meta={"behemath": {"pinned": op.pinned, "area": op.area}},
        )
        tool._op, tool._settings = op, settings
        return tool

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        ...
```

- `run`: call `execute(op.name, arguments, settings)`. Success **and** `ok: false` documents return `ToolResult(content=[TextContent(type="text", text=json.dumps(doc, ensure_ascii=False))], structured_content=doc)` — a domain failure is data, not a tool error. `SchemaError` returns a tool error (`is_error=True`) whose text is the same envelope the CLI prints: `json.dumps(UsageError("invalid arguments", detail=err.detail).envelope(), ensure_ascii=False)`. Any other exception returns a tool error with the redacted internal envelope (`AxiError("Internal error", detail=type(exc).__name__).envelope()`), never a traceback.
- Request log: a FastMCP middleware (`fastmcp.server.middleware.Middleware`, `on_call_tool`) writes one JSON line to stderr per call with exactly the keys `time` (UTC ISO-8601, milliseconds, `Z`), `tool` (the name if it is one behemath serves, else `null`), `duration_ms`, `ok`, `code` (`null` on success, the error code on `ok: false`, `"usage"` for a schema error, `"internal"` otherwise). Never an argument value. A closed stderr loses the line, never the call.
- `mcp_surface.main`: `argparse` with only `--version`; loads settings (a `ConfigError` prints the usage envelope to stderr and exits 2); then `anyio.run(partial(server.run_stdio_async, show_banner=False))`. It opens no file and no socket.
- `mcp_main.main`: imports `mcp_surface` lazily; a `ModuleNotFoundError` for `fastmcp`, `mcp`, `mcp_types` or `anyio` prints `beheaxi.Unavailable("behemath-mcp needs the mcp extra", detail=f"install behemath[mcp]; {exc.name} is missing").envelope()` as JSON on stderr and exits 6.
- The tests below read client-side objects (`tool.input_schema`, `result.structured_content`, `result.is_error`). If FastMCP 4.2 names one of them differently, adapt the accessor in the test, never the asserted value.
- Output-schema note: the output models must serialise to schemas that accept both the success and the `ok: false` documents (FastMCP clients validate structured content against `output_schema`).

- [ ] **Step 1: Write the failing tests**

`tests/test_mcp.py`:

```python
import asyncio
import json
import sys
from typing import Any

import pytest
from fastmcp import Client

from behemath.catalogue import OPERATIONS
from behemath.config import Settings
from behemath.mcp_surface import build_server


def call(name: str, arguments: dict[str, Any], settings: Settings | None = None) -> Any:
    async def go() -> Any:
        async with Client(build_server(settings or Settings())) as client:
            return await client.call_tool(name, arguments, raise_on_error=False)

    return asyncio.run(go())


def tools() -> list[Any]:
    async def go() -> list[Any]:
        async with Client(build_server(Settings())) as client:
            return list(await client.list_tools())

    return asyncio.run(go())


def test_one_read_only_tool_per_operation() -> None:
    listed = {t.name: t for t in tools()}
    assert list(listed) == [op.tool for op in OPERATIONS]
    for op in OPERATIONS:
        tool = listed[op.tool]
        assert tool.description == op.summary
        assert tool.annotations.read_only_hint is True and tool.annotations.destructive_hint is False
        assert tool.output_schema and tool.input_schema["type"] == "object"
    assert listed["behemath_calculate"].input_schema["required"] == ["expression"]
    assert set(listed["behemath_percent_of"].input_schema["required"]) == {"part", "whole"}


def test_server_name() -> None:
    assert build_server(Settings()).name == "behemath"


def test_call() -> None:
    result = call("behemath_calculate", {"expression": "620 × 24 × 30", "steps": True, "locale": "ru"})
    assert result.is_error is False
    assert result.structured_content == {
        "ok": True, "value": "446400", "exact": True, "formatted": "446 400",
        "steps": [
            {"n": 1, "op": "multiply", "inputs": ["620", "24"], "result": "14880"},
            {"n": 2, "op": "multiply", "inputs": ["14880", "30"], "result": "446400"},
        ],
    }
    assert json.loads(result.content[0].text) == result.structured_content


def test_floats_arrive_without_float_error() -> None:
    assert call("behemath_calculate", {"expression": "a + b", "vars": {"a": 0.1, "b": 0.2}}).structured_content["value"] == "0.3"
    assert call("behemath_percent_of", {"part": 0.1, "whole": 0.3}).structured_content["value"] == "33.333333"


def test_a_domain_failure_is_data() -> None:
    result = call("behemath_calculate", {"expression": "1 / 0"})
    assert result.is_error is False
    assert result.structured_content == {
        "ok": False, "error": {"code": "math_error", "message": "division by zero", "hint": "the divisor `0` is 0"},
    }


@pytest.mark.parametrize("arguments", [{}, {"expression": "1", "places": -1}, {"expression": "1", "bogus": 1}])
def test_a_schema_problem_is_a_tool_error_with_the_cli_envelope(arguments: dict[str, Any]) -> None:
    result = call("behemath_calculate", arguments)
    assert result.is_error is True
    envelope = json.loads(result.content[0].text)["error"]
    assert envelope["type"] == "usage" and envelope["code"] == 2 and envelope["title"] == "invalid arguments"


def test_settings_reach_the_tools() -> None:
    assert call("behemath_format", {"value": 446400}, Settings(locale="ru")).structured_content["formatted"] == "446 400"


def test_request_log(capfd: pytest.CaptureFixture[str]) -> None:
    call("behemath_calculate", {"expression": "31337 + 1"})
    call("behemath_calculate", {"expression": "1 / 0"})
    call("behemath_calculate", {})
    lines = [json.loads(line) for line in capfd.readouterr().err.splitlines() if line.startswith("{")]
    assert [(line["tool"], line["ok"], line["code"]) for line in lines] == [
        ("behemath_calculate", True, None),
        ("behemath_calculate", False, "math_error"),
        ("behemath_calculate", False, "usage"),
    ]
    assert all(set(line) == {"time", "tool", "duration_ms", "ok", "code"} for line in lines)
    assert lines[0]["time"].endswith("Z") and isinstance(lines[0]["duration_ms"], int)
    assert "31337" not in json.dumps(lines)


def test_stdio_server_end_to_end() -> None:
    from fastmcp.client.transports import StdioTransport

    async def go() -> Any:
        transport = StdioTransport(command=sys.executable, args=["-m", "behemath.mcp_main"])
        async with Client(transport) as client:
            names = [t.name for t in await client.list_tools()]
            result = await client.call_tool("behemath_health", {})
            return names, result.structured_content

    names, health = asyncio.run(go())
    assert "behemath_calculate" in names and health["healthy"] is True


def test_missing_extra_is_reported(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import builtins

    from behemath import mcp_main

    real = builtins.__import__

    def fake(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "fastmcp" or name.startswith("fastmcp."):
            raise ModuleNotFoundError("No module named 'fastmcp'", name="fastmcp")
        return real(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "behemath.mcp_surface", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(SystemExit) as caught:
        mcp_main.main([])
    assert caught.value.code == 6
    assert json.loads(capsys.readouterr().err)["error"]["type"] == "unavailable"
```

`mcp_main.py` must end with `if __name__ == "__main__": main()` so `python -m behemath.mcp_main` serves.

`tests/test_parity.py`:

```python
"""Spec 12: the CLI with --json and the MCP tool return the same document for the same
arguments, for every operation."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

from behemath.catalogue import OPERATIONS, Operation
from behemath.cli import app
from behemath.config import Settings
from behemath.mcp_surface import build_server

FAILING = {"calculate": {"expression": "1 / 0"}, "percent-of": {"part": 1, "whole": 0}}


def via_cli(op: Operation, arguments: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    path = tmp_path / "args.json"
    path.write_text(json.dumps(arguments))
    app.main([op.name, "--input", str(path), "--json"])
    return json.loads(capsys.readouterr().out)  # type: ignore[no-any-return]


def via_mcp(op: Operation, arguments: dict[str, Any]) -> dict[str, Any]:
    async def go() -> Any:
        async with Client(build_server(Settings())) as client:
            return (await client.call_tool(op.tool, arguments, raise_on_error=False)).structured_content

    return asyncio.run(go())  # type: ignore[no-any-return]


@pytest.fixture(autouse=True)
def no_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.delenv("BEHEMATH_LOCALE", raising=False)


@pytest.mark.parametrize("op", OPERATIONS, ids=lambda op: op.name)
@pytest.mark.parametrize("extra", [{}, {"steps": True, "locale": "ru"}, {"numbers": "json", "places": 2}], ids=["plain", "steps-ru", "json-2"])
def test_same_document_on_both_surfaces(op: Operation, extra: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    arguments = {**op.example, **extra}
    assert via_cli(op, arguments, tmp_path, capsys) == via_mcp(op, arguments)


@pytest.mark.parametrize("name", sorted(FAILING))
def test_same_failure_on_both_surfaces(name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    op = next(o for o in OPERATIONS if o.name == name)
    cli = via_cli(op, FAILING[name], tmp_path, capsys)
    assert cli == via_mcp(op, FAILING[name]) and cli["ok"] is False
```

- [ ] **Step 2: Run and see them fail**

Run: `uv run pytest tests/test_mcp.py tests/test_parity.py`
Expected: FAIL (`ModuleNotFoundError: behemath.mcp_surface`).

- [ ] **Step 3: Implement** `mcp_surface.py` and `mcp_main.py`. Add mypy overrides to `pyproject.toml` only if `fastmcp`/`mcp_types` lack type information in the installed versions; prefer none.

- [ ] **Step 4: Run the whole suite**

Run: `bash scripts/ci.sh`
Expected: every check passes.

- [ ] **Step 5: Try the real binaries**

Run:

```bash
uv run behemath calculate --expression "620 × 24 × 30" --steps --json
uv run behemath calculate --expression "0.1 + 0.2" --json
uv run behemath
```

Expected: `"value": "446400"` with two steps; `"value": "0.3", "exact": true`; the dashboard lists eight commands with `calculate` and `health` starred.

- [ ] **Step 6: Commit**

```bash
git add src/behemath/mcp_surface.py src/behemath/mcp_main.py tests/test_mcp.py tests/test_parity.py pyproject.toml
git commit -m "feat(mcp): stdio MCP server generated from the catalogue, with surface parity tests"
```

---

## Self-review record

- **Spec coverage (M1 row of § 11):** package → Task 1; numbers (§ 5.1–5.3) → Task 2; parser and grammar rules (§ 5.2.1, § 9 own parser) → Task 3; evaluator, trace (§ 7), exponent/digit/length limits (§ 9) → Task 4; catalogue, result and error documents (§ 8.1), area A (§ 6 A), `health` → Task 5; CLI (§ 8.2), conformance → Task 6; MCP (§ 8.3), parity and last-step acceptance (§ 12) → Tasks 5 and 7; CI script (§ 10) → Tasks 1 and 6. Config precedence (§ 9, CONVENTIONS § 6) → Task 1.
- **Deferred to later plans by design:** areas B, C, D; the worker process, time and memory limits (M5); the rows limit (M3); the `check` text limit (M2); the gateway mount test and docs (M6); the GitHub workflow file (when the repository exists).
- **Builder calls made here (spec § 13 leaves them open):** scale words are not recognised in symbolic mode (letters after a number are a symbol there); `percent-change` divides by `abs(old)`; `round` with neither `places` nor `significant` rounds to 0 places; trace numbers are written at `max(places, 6)` places with a closing `round` step; `shares` refuses negative values.
