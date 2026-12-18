# behemath

The math and computation layer of the BEHEMOTION harness: exact arithmetic, percentages, a
checker for the arithmetic in a text, table statistics, symbolic algebra and calculus, finance
and unit conversion, for agents that must not compute numbers in their heads. Version 0.1.3,
34 operations on two surfaces.

[![CI](https://github.com/behemotion/behemath/actions/workflows/ci.yml/badge.svg)](https://github.com/behemotion/behemath/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

## Status

v0.1.3 (2026-12-18), the Azerbaijani locale and a fix for Typer 0.29.5 on v0.1.1 (2026-12-17) and v0.1.0 (2026-12-16): all 34 operations exist on both surfaces, `bash scripts/ci.sh`
passes, and the beherouter mount is proved by `bash scripts/beherouter_smoke.sh` against
beherouter v0.2.8. It is a library and two command-line programs, not a running service, and it
is not on PyPI: install it from a GitHub Release (below). Changes are in
[`CHANGELOG.md`](CHANGELOG.md). Design: [`docs/specs/2026-12-14-behemath-design.md`](docs/specs/2026-12-14-behemath-design.md).

## Install and run

Python 3.12 or newer. To use behemath, install a release wheel (from the
[GitHub Releases](https://github.com/behemotion/behemath/releases)) into a virtual environment.
beheaxi, the CLI framework, is installed from its git tag:

```bash
uv venv && source .venv/bin/activate
uv pip install "beheaxi @ git+https://github.com/behemotion/beheaxi@v0.2.3" \
  "behemath[mcp] @ https://github.com/behemotion/behemath/releases/download/v0.1.3/behemath-0.1.3-py3-none-any.whl"
behemath calculate --expression "620 × 24 × 30"
```

To work on behemath, use a checkout and [uv](https://docs.astral.sh/uv/):

```bash
uv sync                                              # the CLI and the dev tools
uv run behemath calculate --expression "620 × 24 × 30"
uv run behemath-mcp                                  # the MCP server on stdio
uv run behemath describe --json                      # the manifest of every verb
```

`behemath-mcp` needs the optional extra `mcp` (as above; `uv sync` installs it through the dev
group). Without it the program prints a beheaxi `unavailable` envelope and exits 6.

## Two surfaces

**CLI** (`behemath`, built on beheaxi). Every argument is a named option (`--expression`,
`--part`), none is positional, so a value may start with `-`. A list option may be repeated and
keeps every value: `--equations "x + y = 3" --equations "x - y = 1"` is the same as
`--equations "x + y = 3; x - y = 1"`, and `--cashflows -100 --cashflows 110` gives the list
`[-100, 110]`. The list options are `solve --equations` (`;`) and `--for` (`,`), `substitute
--values` (`;`-separated `name=expression` pairs), `shares --values` and `--labels`, `npv` and
`irr --cashflows`, `diff --value-fields` and `reconcile --fields`; `describe --json` marks them
`"type": "array"`. Any other option given twice is a usage error (exit 2) naming the flag. A `;`
inside parentheses separates function arguments, not equations or pairs (`max(x; 1) = 2`).
Structured arguments (`rows`, `rows_a`, `rows_b`, `vars`, `agg_fields`, `factors`) come only as
JSON, through `--input FILE` or `--input -` (stdin); any argument may come that way, and options
on the command line override the document's keys. Each verb's description in `--help` and
`describe --json` says how to write its list options and shows an `--input` example. Human mode
prints the formatted result with `≈` before every value that is not exact (`--steps` adds the
numbered steps); `--json` prints the one result document.

```
$ behemath calculate --expression "620 × 24 × 30" --json
{"ok": true, "value": "446400", "exact": true, "formatted": "446,400"}
$ echo '{"cashflows": [-100, 110]}' | behemath irr --input - --json
{"ok": true, "value": "10", "exact": true, "formatted": "10"}
```

**MCP** (`behemath-mcp`). A FastMCP server over stdio only, named `behemath`, one read-only
tool per operation: `behemath_<verb>` with hyphens as underscores (`loan-schedule` is
`behemath_loan_schedule`). It opens no file and no socket; one JSON line per call goes to
stderr (time, tool, duration, `ok`, error code, never an argument value). The same arguments
give the same document on both surfaces, with one exception: the MCP SDK reads a JSON number as
a double before behemath sees it, so send large or very small numbers as strings
(`"0.1000000000000000055511151231257827"`, a 400-digit integer); every numeric field's
description in the tool schema says so. The server keeps a small pool of symbolic workers
(`BEHEMATH_WORKERS`, default 2), so overlapping symbolic calls run side by side.

## Operations

Pinned tools (published to every agent at the gateway): `calculate`, `check`, `aggregate`,
`convert`, `health`. Every operation also accepts `steps`, `locale` (`ru`, `kk`, `en`),
`places`, `rounding` (`half_up`, `half_even`) and `numbers` (`string`, `json`).

### A. Arithmetic

| Verb | MCP tool | What it does |
|---|---|---|
| `calculate` | `behemath_calculate` (pinned) | Evaluate an arithmetic expression exactly (+ - * / ^, sqrt, ln, ...); use it instead of computing yourself. Odd roots of negative numbers are real ((-8)^(1/3) = -2, with a note). |
| `percent-of` | `behemath_percent_of` | What percent one number is of another (part / whole x 100). |
| `percent-change` | `behemath_percent_change` | The percentage change from an old value to a new one, with the difference. |
| `percent-apply` | `behemath_percent_apply` | Raise or lower a base value by a percentage (base x (1 + percent / 100)). |
| `shares` | `behemath_shares` | Each value's percentage share of the total; can balance rounding so shares sum to 100. |
| `round` | `behemath_round` | Round a number to a number of decimal places or significant digits. |
| `format` | `behemath_format` | Write a number with the locale's digit grouping and decimal mark. |

### B. Checker

| Verb | MCP tool | What it does |
|---|---|---|
| `check` | `behemath_check` (pinned) | Find every calculation a text states («a × b = c», «c (a × b)»), recompute it and list the wrong and the unjudged; a rounding must keep 2 significant digits (1 after `≈`). |
| `verify` | `behemath_verify` | Whether a claimed result equals an expression's value within the claim's own written rounding (`430 thousand` allows ±500) and keeps 2 significant digits (1 after `≈`). |

### C. Tables

| Verb | MCP tool | What it does |
|---|---|---|
| `aggregate` | `behemath_aggregate` (pinned) | Sum, mean, median, count, min or max of fields over rows, per group, with each group's share of a sum. |
| `stats` | `behemath_stats` | Count, sum, mean, median, standard deviation, min, max and quartiles of a field, per group. |
| `diff` | `behemath_diff` | Compare two tables by key: each value in both, the difference b - a and its percentage; keys found on one side only are listed. |
| `rank` | `behemath_rank` | Rank groups by the sum of a field, with each sum's deviation from the mean in %, its z-score and an outlier flag. |
| `anomalies` | `behemath_anomalies` | Find rows whose value is far from the rest, by z-score, interquartile range or median absolute deviation. |
| `trend` | `behemath_trend` | Order rows by a date field and give a moving average, the change per row in %, the total change, a direction and the volatility. |
| `correlate` | `behemath_correlate` | The Pearson or Spearman correlation of two fields over rows, with its direction and strength. |
| `reconcile` | `behemath_reconcile` | Check paired columns `<field>_a` and `<field>_b` row by row; flag rows whose difference exceeds a ratio of the larger value. |

### D1. Symbolic

| Verb | MCP tool | What it does |
|---|---|---|
| `solve` | `behemath_solve` | Solve an equation or a system exactly (`x^2 - 5x + 6 = 0`; separate equations with `;`); returns every solution. |
| `simplify` | `behemath_simplify` | Simplify an expression exactly (`sin(x)^2 + cos(x)^2` gives `1`). |
| `expand` | `behemath_expand` | Expand products and powers into a sum of terms (`(x + 1)^2` gives `x^2 + 2*x + 1`). |
| `factor` | `behemath_factor` | Factor an expression into a product (`x^2 - 1` gives `(x - 1)*(x + 1)`). |
| `differentiate` | `behemath_differentiate` | The derivative of an expression by a variable, of any order. |
| `integrate` | `behemath_integrate` | An antiderivative, or the definite integral between `from` and `to`, exactly. |
| `substitute` | `behemath_substitute` | Replace variables by values or expressions and simplify the result exactly. |

### D2. Finance

| Verb | MCP tool | What it does |
|---|---|---|
| `npv` | `behemath_npv` | Net present value at a rate in % per period; the first flow is at period 0 and not discounted (first_period 0, the default); for a spreadsheet's NPV(rate; flows) pass first_period 1. |
| `irr` | `behemath_irr` | Internal rate of return in % per period of the flows (not annualised); refuses when there is none or more than one. |
| `loan-schedule` | `behemath_loan_schedule` | Loan repayment schedule (annuity or differentiated), payments at period end: payment, a row per period, totals; ends at exactly 0. |
| `future-value` | `behemath_future_value` | Future value of an amount plus optional payments; convention is plain (default) or cashflow (spreadsheet signs), payment_at is end (default) or begin of the period. |
| `present-value` | `behemath_present_value` | Present value of an amount plus optional payments; convention is plain (default) or cashflow (spreadsheet signs), payment_at is end (default) or begin of the period. |
| `cagr` | `behemath_cagr` | Compound annual growth rate in % from a start value to an end value over periods. |
| `simple-interest` | `behemath_simple_interest` | Simple (not compounded) interest and the total: principal x rate % x periods. |

### D3. Units

| Verb | MCP tool | What it does |
|---|---|---|
| `convert` | `behemath_convert` (pinned) | Convert a value between units exactly (bbl, t, m3, kWh, °C, ...); density or exchange rate go in factors; a currency is an active ISO 4217 code (KZT, USD), any other three-capital code is refused. |
| `calculate-units` | `behemath_calculate_units` | Evaluate numbers with units (`120 t + 500 kg`) exactly; refuses incompatible dimensions; a currency is an active ISO 4217 code (KZT, USD), any other three-capital code is refused. |

### Health

| Verb | MCP tool | What it does |
|---|---|---|
| `health` | `behemath_health` (pinned) | Report the tool's version, library versions and a self-test. |

## Results and exactness

A success is a document with `"ok": true` and, for a headline number, three fields: `value` (a
string in canonical form: digits, `.`, no grouping, no exponent), `exact` and `formatted` (the
value written for `locale`). Arithmetic is exact (rationals) wherever it can be. When a result
leaves the rationals (`sqrt`, `ln`, a division that does not terminate) it is rounded to `places`
(default 6) and `"exact": false`; never read an `exact: false` value as exact.

```
$ behemath calculate --expression "0.1 + 0.2" --json
{"ok": true, "value": "0.3", "exact": true, "formatted": "0.3"}
$ behemath calculate --expression "1/3" --json
{"ok": true, "value": "0.333333", "exact": false, "formatted": "0.333333"}
```

`numbers: "json"` returns JSON numbers instead of strings, at double precision. Counts (`count`,
`n`, `checked`, `flagged`, `points`, `groups`, `rank`, `periods_paid`, `rows`, `critical_rows`,
`missing_rows`, row and period numbers) are JSON integers on every verb and in both modes. A
document larger than `max_output_chars` (its JSON as the CLI prints it) is never returned: the
call answers `limit_exceeded` instead. A failure the
caller can fix is data, not a protocol error:
`{"ok": false, "error": {"code": "math_error", "message": "division by zero", "hint": "..."}}`.

| Exit code | Meaning |
|---|---|
| 0 | success |
| 1 | `internal`: an unexpected failure inside behemath, not a problem with the input (the document has `ok: false`, code `internal`; beheaxi's reserved code) |
| 2 | usage error: a missing or mistyped argument, an unknown flag (beheaxi envelope on stderr) |
| 10 | `check` or `verify` found a wrong calculation (the document has `ok: true`) |
| 11 | `invalid_input`: arguments fit the schema but cannot be used (unparsable expression, unknown unit, missing field) |
| 12 | `math_error`: division by zero, no IRR, incompatible units, no convergence |
| 13 | `limit_exceeded`: a limit below was hit |

Codes 0 to 9 keep their beheaxi meaning. Over MCP a schema problem is a tool error whose text is
the same envelope; every other outcome, including `ok: false`, is a normal result.

## Limits and configuration

Precedence: defaults, then the config file (`$BEHEMATH_CONFIG`, else
`$XDG_CONFIG_HOME/behemath/config.toml`, else `~/.config/behemath/config.toml`), then the
environment. An invalid value is a usage error. Symbolic verbs run in a worker process with its
own time and memory limit; a call that cannot finish returns `limit_exceeded` and leaves no
process behind.

| Variable | Default | What it limits |
|---|---|---|
| `BEHEMATH_LOCALE` | `en` | default `locale` (`ru`, `kk`, `en`) |
| `BEHEMATH_CONFIG` | none | path of the TOML config file |
| `BEHEMATH_MAX_EXPRESSION_CHARS` | 2000 | length of an expression |
| `BEHEMATH_MAX_TEXT_CHARS` | 200000 | length of a text given to `check` |
| `BEHEMATH_MAX_EXPONENT` | 10000 | largest exponent |
| `BEHEMATH_MAX_DIGITS` | 100000 | digits of an exact result |
| `BEHEMATH_MAX_ROWS` | 50000 | rows of a table |
| `BEHEMATH_MAX_INPUT_BYTES` | 10000000 | size of an input document |
| `BEHEMATH_TIME_LIMIT_S` | 10 | seconds per call |
| `BEHEMATH_WORKER_MEMORY_MB` | 1024 | memory of the symbolic worker |
| `BEHEMATH_MAX_DEPTH` | 200 | nesting depth of an expression |
| `BEHEMATH_MAX_OUTPUT_CHARS` | 2000000 | size of a result (bytes of the JSON the CLI prints) |
| `BEHEMATH_WORKERS` | 2 | symbolic worker processes the MCP server keeps (1 to 8), each with the time and memory limits above |

The time limit counts from when a call arrives: time spent waiting for a free worker counts.
When every worker stays busy for the whole limit, the call returns `limit_exceeded` ("the
symbolic worker is busy", retry) without having been sent. Workers start when first needed and
stop with the server or when it dies. `health` never waits for a busy worker: it reports
`workers` (`count`, `alive`, `busy`, `restarts`) from the server's own state.

Fixed limits (not configurable): at most 5000 calculations per `check` text, 10 000 periods in
a loan schedule (`BEHEMATH_MAX_EXPONENT`), integer factoring up to 40 digits, unit exponents up
to 12 (`m^12`), 20 equations and 20 unknowns per `solve`, 2000 digits in one input number.

```
$ BEHEMATH_TIME_LIMIT_S=0.0001 behemath solve --equations "x^2 - 5x + 6 = 0" --json
{"ok": false, "error": {"code": "limit_exceeded", "message": "the calculation did not finish in time", "hint": "the limit is 0.0001 s; simplify the input or raise BEHEMATH_TIME_LIMIT_S"}}
```

## Mounting at beherouter

[`contrib/beherouter/registry.toml`](contrib/beherouter/registry.toml) is the registry entry:
beherouter's generic `mcp-stdio` plugin starts `behemath-mcp`, probes with `behemath_health`
and publishes the five pinned tools; the other 29 are reached through the gateway's
`search_tools` and `run_tool`. Tool names pass through unchanged. A result arrives as
`{"result": <the behemath document>}`; an `ok: false` document stays data.

1. Install behemath with the `mcp` extra where the gateway runs, so `behemath-mcp` is on its PATH
   (or set an absolute `cmd`).
2. Copy the entry into the gateway's `registry.toml`; check it with
   `beherouter registry-lint --path registry.toml`, then `beherouter health --deep`.
3. Keep `BEHEROUTER_CALL_TIMEOUT_S`, if set, above `BEHEMATH_TIME_LIMIT_S`.

`bash scripts/beherouter_smoke.sh` proves the mount against a released beherouter (v0.2.8) in a
venv of its own, because beherouter caps FastMCP below 4 and `behemath-mcp` needs 4. It attaches
the entry, lists the tools through the gateway, calls `calculate` (`620 × 24 × 30` is `446400`),
`solve` and a failing `1 / 0`, and checks that nothing is left running. It needs network access to
install beherouter from GitHub; without it the script says so and exits 77 (skipped). The
`beheaxi-cli` plugin can also mount the CLI, but it passes no stdin, so it reaches only operations
whose arguments are all scalars; that fallback is not tested.

## Other MCP clients

`behemath-mcp` is a plain stdio server. A generic client entry:

```json
{
  "mcpServers": {
    "behemath": {
      "command": "behemath-mcp",
      "args": []
    }
  }
}
```

From a checkout without installing: `"command": "uv"`, `"args": ["--directory",
"/path/to/behemath", "run", "behemath-mcp"]`.

## Agent skill

The skill that tells an agent when and how to call behemath is `behemath/SKILL.md` in the
BEHEMOTION `beheskills` repository.

## Development

```bash
bash scripts/ci.sh      # format, lint, mypy, import contracts, tests, beheaxi conformance
bash scripts/beherouter_smoke.sh   # the gateway mount (needs network)
```

CI (`.github/workflows/ci.yml`) runs `scripts/ci.sh` on every push and pull request; the
beherouter smoke is a separate, manually started job.

## Known limits

From the build ledgers; each is a deliberate or deferred choice, not a hidden defect.

- A tiny rate over 10 000 periods exceeds the 100 000-digit limit and returns `limit_exceeded`.
- `irr` refuses cash flows with several sign changes above 61 flows, and when it finds more
  than one rate.
- `mph` is not a unit; write `mi/h`.
- The row-by-row table verbs (`reconcile`, `rank`, `anomalies`, `trend`, `diff`) top out near
  20 000 rows under the 2 000 000-character output limit, although `max_rows` is 50 000 (for
  `diff`, per table).
- Over MCP a JSON number passes through a double before behemath reads it: `1e-400` arrives as
  `0`, `1e400` is refused and `0.1000000000000000055511151231257827` arrives as `0.1`. behemath
  cannot see the original text there (FastMCP has no option to keep it), so send such numbers
  as strings; the CLI reads JSON numbers exactly.
- Symbolic calls beyond `BEHEMATH_WORKERS` wait for a free worker, and the wait counts against
  the time limit; a call that waits it out returns `limit_exceeded` ("busy"). The CLI runs one
  worker per call.
- `simplify` of `(x-2)^2/(x-2)` returns `x - 2` without noting `x != 2`; numeric root search can
  miss close or tangential roots (the result says `complete: false`); factoring a 40-digit
  semiprime may hit the time limit; `domain` accepts only `real` and `complex`.
- In the symbolic verbs `2x(3)` parses as a call to `x`, and a symbol named `i` is the imaginary
  unit only in the complex domain.
- The CLI has no `--factors` option: pass `factors` with `--input`. Human mode of the table verbs
  prints indented JSON. Duplicate keys in a JSON request keep the last silently. A missing file
  named by `BEHEMATH_CONFIG` is silently ignored.
- Steps show rounded intermediates without a mark (`1/3*3` shows `0.333333`, then `1`).
- e-notation (`1e3`) is not in the expression grammar; the hint gives the plain forms
  (`1000` or `1*10^3`). In the symbolic verbs `1e3` reads as `1 * e3`.
- FastMCP prints one INFO line on stderr before behemath's JSON log lines.
- beherouter v0.2.8: `beherouter serve` hangs on calls to an `mcp-stdio` surface (observed
  2026-12-14: listing works, a tool call never answers). `beherouter health --deep`
  attaches and probes correctly. The cause looks like `serve` building the gateway in one
  event loop and serving it in another, which strands the keep-alive stdio child; the smoke
  script serves the gateway in a single loop to get around it. Until beherouter fixes it, mount
  behemath at a live gateway only after testing a call there.

## Contributing, security, license

See [`CONTRIBUTING.md`](CONTRIBUTING.md), [`SECURITY.md`](SECURITY.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md).

behemath is licensed under the Apache License 2.0 — see [`LICENSE`](LICENSE). Apache 2.0 §4(d)
requires the attribution notices in [`NOTICE`](NOTICE) to be reproduced in any redistribution or
derivative work.

We additionally **request** — this is a request, not a licence term — that products built on
behemath credit **Behemotion — https://behemotion.com** and **Aleksandr Mezin** in their
user-facing credits or terms of service.
