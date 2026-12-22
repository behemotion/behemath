# behemath

The math and computation layer of the BEHEMOTION harness: exact arithmetic, percentages, a
checker for the arithmetic in a text, table statistics, symbolic algebra and calculus, finance
and unit conversion, for agents that must not compute numbers in their heads. Version 0.2.2,
34 operations on two surfaces.

[![CI](https://github.com/behemotion/behemath/actions/workflows/ci.yml/badge.svg)](https://github.com/behemotion/behemath/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

## Status

v0.2.2 (2026-12-23), `check` no longer drops a calculation in parentheses that holds other words, on v0.2.1 (2026-12-22), percent arguments that read `"12%"` as 12 %, `min` as thousand in locale `az` and a `busy` error code, on v0.2.0 (2026-12-19), one function table for `calculate` and the symbolic verbs, `n!`, `°`, e-notation and `define` on `calculate`, on v0.1.3 (2026-12-18), the Azerbaijani locale and a fix for Typer 0.29.5, on v0.1.1 (2026-12-17) and v0.1.0 (2026-12-16): all 34 operations exist on both surfaces, `bash scripts/ci.sh`
passes, and the beherouter mount is proved by `bash scripts/beherouter_smoke.sh` against
beherouter v0.2.10. It is a library and two command-line programs, not a running service, and it
is not on PyPI: install it from a GitHub Release (below). Changes are in
[`CHANGELOG.md`](CHANGELOG.md). Design: [`docs/specs/2026-12-14-behemath-design.md`](docs/specs/2026-12-14-behemath-design.md).

## Install and run

Python 3.12 or newer. To use behemath, install a release wheel (from the
[GitHub Releases](https://github.com/behemotion/behemath/releases)) into a virtual environment.
beheaxi, the CLI framework, is installed from its git tag:

```bash
uv venv && source .venv/bin/activate
uv pip install "beheaxi @ git+https://github.com/behemotion/beheaxi@v0.2.3" \
  "behemath[mcp] @ https://github.com/behemotion/behemath/releases/download/v0.2.2/behemath-0.2.2-py3-none-any.whl"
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
| `calculate` | `behemath_calculate` (pinned) | Evaluate an expression exactly (+ - * / ^, n!, sqrt, ln, sin, log, 30°); use it instead of computing yourself. `define` takes named formulas. Odd roots are real: (-8)^(1/3) = -2. |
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

## Expression grammar

`calculate` and the symbolic verbs (`solve`, `simplify`, `expand`, `factor`, `differentiate`,
`integrate`, `substitute`) read the same function names from one table, with 32 names and the
constants `pi` and `e`. `verify` with `vars` reads the same table (it evaluates with the
`calculate` grammar). `check`, the text reading of `verify` (`verify` without `vars`) and
`calculate-units` do not: they keep their own ten function names (see Known limits).

- rounding and size: `abs`, `floor`, `ceil`, `trunc`, `sign`, `round` (not in the symbolic
  verbs), `min`, `max`, `mod`
- roots, powers and logarithms: `sqrt`, `root(x; n)`, `exp`, `ln`, `log` (natural, or
  `log(x; b)` for base `b`), `log2`, `log10`
- trigonometry in radians: `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `sinh`, `cosh`, `tanh`
- counting: `factorial`, `comb`, `perm`, `gcd`, `lcm`
- several values: `sum`, `mean` (two or more arguments)

`n!` is the factorial (`5!` is 120; write `(3!)!`, not `3!!`). A number followed by `°` is in
degrees and is multiplied by π/180: `sin(30°)`. `calculate` and `verify` also read `30 deg`. e-notation is a
number: `1e3` is 1000 and `2.5E-4` is 0.00025, in expressions, in number arguments, in `vars`
and in table cells; the exponent is at most 1000 either way (`1e1001` is refused, "exponent is
too large"). A name given in `vars`, `for`, `by` or `values` wins over an e-number of that spelling
(`vars: {"e3": 2}` keeps `e3` a variable, and `1e3` is then refused as a missing operator) and,
where no `(` follows it, over a function name. Followed by `(`, `calculate` refuses it ("`mean`
is a variable, not a function"), while a symbolic verb still reads the function:
`substitute` of `mean(x; 2)` with `values {"mean": 3, "x": 1}` gives `3/2`. `vars` still refuses only the ten names `calculate` had before 0.2.0
(`sqrt abs min max round floor ceil ln log10 exp`) and the constants.

In `calculate` the results of `factorial`, `comb`, `perm`, `gcd`, `lcm`, `mod`, `trunc`, `sign`,
`sum`, `mean`, `min`, `max`, `root` of a perfect power and `log(x; b)` are exact values when
they are rational (`5!` is 120, `log(8; 2)` is 3; `log(x; b)` only when x^m = b^p with m up to
64, so `log(2; 2^80)` = 0.0125 is `exact: false`). A rational that does not terminate is printed
rounded and marked `exact: false`, like `1/3`: `mean(1; 2; 4)` prints `2.333333`, `exact: false`. The other results of the trigonometric, logarithmic and
exponential functions are computed to 50 digits and are `exact: false`, except where the
evaluator can prove the value rational (`sin(0)`, `log(8; 2)`).

Trigonometry in `calculate`, for an exact argument, is right to 50 digits and is refused when
about 2500 leading digits cancel against a multiple of π/2; the argument may be up to 10^1000.
An argument that is itself inexact (anything computed from `pi`, `sqrt(2)` or `30°`, which
carry about 80 digits) gives a result rounded to the decimal places the argument supports, and
is refused when fewer than 50 are supported:

```
$ behemath calculate --expression "sin(30°)" --json
{"ok": true, "value": "0.5", "exact": false, "formatted": "0.5"}
$ behemath calculate --expression "sin(pi)"
≈ 0
$ behemath calculate --expression "tan(90°)"
error: tan is not defined here
hint: the argument is at or too close to a pole of tan
$ behemath calculate --expression "sin(sqrt(2) * 10^40)" --json
{"ok": false, "error": {"code": "limit_exceeded", "message": "the argument of sin is known to too few digits", "hint": "it is a rounded value of about 80 digits and is too large; give the argument exactly"}}
```

`simplify` gives the exact forms: `sin(pi/6)` is `1/2` and `cos(pi/2)` is `0`.

In the symbolic verbs, `solve` with the unknown inside `factorial`, `comb` or `perm` returns
only whole, non-negative solutions (with a note) and refuses when the answer is not a finite
list of explicit solutions: `n! = 120` and `comb(n; 2) = 10` are refused ("no closed-form
solution found"), while `comb(n; 1) = 4` and `perm(n; 2) = 20` solve (`n` is 4 and 5). The other
symbolic verbs use the continuous extension. `perm(n; k)`
and `comb(n; k)` with a symbolic `n` are refused above k = 100 and k = 1000. `gcd` and `lcm`
take numbers only.

### Formula sheet

`calculate` takes `define`, a mapping of name to expression. A definition may use `vars`,
constants and other definitions in any order; behemath orders them by dependency. A cycle, a
name that is also in `vars`, and the name of a function or a constant (all 32 and `pi`, `e`)
are `invalid_input`; at most 200 definitions. `define` comes through `--input` on the CLI; there
is no `--define` option. The result has `values` (name to `{value, exact, formatted}`, in
dependency order); definitions pass to each other unrounded; with an `expression` too, the
result also has its `value`, and without one it has `values` and no `value`. `verify` and
`calculate-units` do not take `define`.

```
$ cat sheet.json
{"define": {"margin": "revenue - cost", "margin_pct": "margin / revenue * 100", "tax": "margin * 20%"},
 "vars": {"revenue": 1250.5, "cost": 830}}
$ behemath calculate --input sheet.json --json
{"ok": true, "values": {"margin": {"value": "420.5", "exact": true, "formatted": "420.5"}, "margin_pct": {"value": "33.626549", "exact": false, "formatted": "33.626549"}, "tax": {"value": "84.1", "exact": true, "formatted": "84.1"}}}
$ behemath calculate --input sheet.json
margin = 420.5
margin_pct ≈ 33.626549
tax = 84.1
```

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
call answers `limit_exceeded` instead, and no number is ever shortened to fit. The default is
2 000 000; where results go straight into a model's context, set `BEHEMATH_MAX_OUTPUT_CHARS` lower
(at 20000, `exp(200000)` is refused with its size in the hint). A failure the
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
| 13 | `limit_exceeded`: a limit below was hit; simplify the input or raise the limit |
| 14 | `busy`: every symbolic worker was taken for the whole time limit; retry the same call (MCP server only: the CLI runs its own worker) |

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
`calculate` and `verify` with `vars` run in the calling process and ask the clock before every
operation and function call, so they stop within the limit plus one step (a single step is
bounded by the digit limit; the longest, a `comb` just under it, takes about a second). The
limit only ever turns a result into `limit_exceeded`, never into another value.
When every worker stays busy for the whole limit, the call returns `busy` ("the symbolic worker
is busy", retry) without having been sent. Workers start when first needed and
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

`bash scripts/beherouter_smoke.sh` proves the mount against a released beherouter (v0.2.10) in a
venv of its own, because beherouter caps FastMCP below 4 and `behemath-mcp` needs 4. It attaches
the entry, runs `beherouter serve`, lists the tools through the gateway, calls `calculate` (`620 × 24 × 30` is `446400`),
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
  the time limit; a call that waits it out returns `busy`. The CLI runs one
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
- e-notation is read in expressions, number arguments, `vars` and table cells, but not yet in
  the quantities of a `calculate-units` expression (`1e3 m` is refused) or in the `factors` of
  `convert` (`"8.5e-1 t/m3"` is refused). The exponent is at most 1000 either way: beyond it
  an expression is refused ("exponent is too large"; in the symbolic verbs `1e1001` was the
  symbol `e1001` times 1 before 0.2.0). A table cell such as `"1e5"`, which 0.1.3 skipped as
  text, is counted as a number since 0.2.0, so a total can differ from 0.1.3 (`"1e5"` and
  `"2"` summed to 2, now 100002); a cell in e-notation beyond what a cell may hold
  (`"1e1000"`) is skipped as "not a number". In the symbolic verbs
  a number glued to `e` or `E` and an exponent with an optional sign is a number since 0.2.0:
  `1e3`, `1e+3` (was `e + 3`), `2e-3`, `2E-3` (was `2*E - 3`); `2e-3x` keeps the
  old reading (2·e − 3x) because a letter follows the digits, `2e-3 x` and `2e-3*x` are
  0.002·x, `2e - 3` with spaces is unchanged, and a symbol of that spelling declared in `for`,
  `by` or `values` wins, also inside `integrate` bounds.
- An argument that is already in percent (`percent` of `percent-apply`, `rate` of `npv`,
  `future-value`, `present-value`, `simple-interest`, `loan-schedule`) reads `"12%"` as 12 %,
  the same as `12`. Everywhere else `12%` is 0.12.
- In locale `az`, `check` and the result given to `verify` read `min` after a number as thousand;
  in the other locales it is minutes. A line that is wrong with thousand and right with minutes
  (`3 × 20 min = 60`) is unchecked, not wrong. The endings `minə`,
  `mində`, `mindən`, `minin`, `minlik` and `mindir` are read too; `mini` is not (it is also a prefix).
- In `check`, one to four words behemath does not know between a number and a calculation in
  parentheses (`430 zillion (620 × 24 × 30)`) make the passage unchecked. With more words, or
  punctuation, between them the two are not taken as one statement and nothing is reported.
  Inside the parentheses, up to four words after the last operand are taken as its unit; any other
  text beside the calculation makes the passage unchecked.
- `check` and the text reading of `verify` keep their own ten function names and their own
  reading of free text. `verify` with `vars` evaluates with the `calculate` grammar and reads
  everything new (`sin`, `log(x; b)`, `!`, `°`, `deg`, `1e3`). `verify` without `vars` first
  reads the expression as `check` does; when that finds no calculation it falls back to the
  `calculate` grammar, so a bare `1e3`, `30°`, `30 deg` and `sin(30 deg)` are read there
  (`verify --expression 1e3 --claimed 120` says `right: false`, correct 1000; 0.1.3 refused
  these). What the text reading does take keeps its reading: `30° + 1` is 31 and `2 * 30°`
  is 60 (the mark is not degrees there), `5!` is 120, and `sin(0)`, `sin(30°)`, `gcd(12; 18)`
  and `sin(0) + 5!` are refused as unknown functions.
- `deg` as a word (`30 deg`) is read by `calculate` and `verify`; the symbolic verbs read only
  `°` (`30 deg` is `30*deg` there).
- A name given in `vars` or `define` wins over a scale word only as it is written or in lower
  case: with `vars {"K": 3}`, `2 K` is refused as a missing operator (0.1.3 read 2000), while
  with `vars {"k": 3}` both `2 k` and `2 K` are refused.
- A function with a jump, applied to an inexact value, can land on the wrong side of the jump:
  `mod(sqrt(2)^2; 2)` prints `≈ 2` (the true value is 0) and `trunc(sqrt(2)^2)` prints `≈ 1`,
  like `floor(sqrt(2)^2)` in 0.1.3. All are marked `exact: false`.
- `log(x; b)` is exact only when x^m = b^p with m up to 64; other bases give a 50-digit
  result marked `exact: false`.
- `cos(pi/2)` and `sin(pi)` print `≈ 0` in `calculate`, because `pi` is a value of about 80
  digits and not a symbol; `simplify` gives the exact 0.
- A result computed from an inexact value does not carry an error bound. When the inexact
  value lost digits to cancellation, the result is still printed as if it had its full
  precision: `(sqrt(2)*10^60 + 1/3) - sqrt(2)*10^60` has about 20 known digits, and a
  function of it still prints 50. This holds for every inexact result since 0.1.0.
- Before 0.2.0 the 50-digit value of an inexact result was rounded twice, which could make its
  last (50th) digit wrong; it is now rounded once, so a result can differ in the last digit
  from 0.1.3. A value shown at fewer places is rounded again from the 50-digit value, so at
  `places` 48–49 the last shown digit can be off by one (`tan(-883/263)` at `places` 49).
- FastMCP prints one INFO line on stderr before behemath's JSON log lines.
- Mount behemath on beherouter 0.2.10 or later. In 0.2.8 and earlier `beherouter serve` lists
  the tools of an `mcp-stdio` surface but never answers a call to one.

## Contributing, security, license

See [`CONTRIBUTING.md`](CONTRIBUTING.md), [`SECURITY.md`](SECURITY.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md).

behemath is licensed under the Apache License 2.0 — see [`LICENSE`](LICENSE). Apache 2.0 §4(d)
requires the attribution notices in [`NOTICE`](NOTICE) to be reproduced in any redistribution or
derivative work.

We additionally **request** — this is a request, not a licence term — that products built on
behemath credit **Behemotion — https://behemotion.com** and **Aleksandr Mezin** in their
user-facing credits or terms of service.
