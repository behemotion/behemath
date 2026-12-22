# behemath: exact math for agents (design)

**Date:** 2026-12-14
**Status:** built as v0.1.0 (owner's build request of 2026-12-14 taken as approval; owner decisions of 2026-12-16 applied; remaining limits in README "Known limits")
**Touches:** `behemath` (new code), `beheskills` (a per-layer skill), the umbrella docs
(catalogue, plan item 20). No change to beherouter or beheaxi source.

Sections marked **(owner)** record what the owner decided. Sections marked **(call)** are the
author's decisions; the owner has not discussed them and may overrule any of them.

## 1. Intent

Language models compute badly and state the wrong result with confidence: an answer says
«430 thousand (620 × 24 × 30)» when 620 × 24 × 30 = 446 400. A client project's agent has hit exactly this
kind of mistake in production.

behemath removes the computing from the model. The model supplies **arguments and parameters**
(numbers, an expression, rows, a formula); behemath returns the **correct result**, which the
model copies into its answer. The model never does math itself. **(owner)**

Agents reach behemath two ways: a **beheaxi CLI** (`behemath`) and an **MCP server**
(`behemath-mcp`) that beherouter mounts. **(owner)**

Every operation returns the answer. When the caller sets a special argument, it also returns
the **chain of manipulations** that produced the answer. **(owner)**

## 2. Prior art (read, not copied)

An earlier in-house implementation, inside one agent of a client project, solves parts of this:

| Earlier piece | What it does | behemath area |
|---|---|---|
| The expression evaluator and its `calculate` tool | Safe evaluator for + − × / ^ over numbers written as answers write them («205 307», «604 747,1») | A |
| The calculation finder, checker and corrector | Finds «A × B = R» and «R (A × B)» in a finished text, recomputes, flags results wrong beyond their written rounding; scale words, `%` results, bold results, named operands | B |
| The analytics module and the analyst agent's compute tools | group/aggregate with share %, diff, rank, anomalies, trend, describe, correlate, reconcile over row dicts (pandas) | C |

behemath is **written from scratch** **(owner)**: no source, test data or real figures of the
earlier implementation are copied. It belongs to a client project and behemath's siblings are public, so every example and test
case in behemath uses invented numbers. The behaviours in the table are the reference for what
areas A to C must be able to do.

The earlier implementation's call store (`call_id` lookup), row filtering and grounding gate stay in
the client project. That project switching to behemath is a later, separate piece of work.

## 3. Goals, non-goals, anti-goals

**Goals**

- Version 1 ships **all four areas** **(owner)**: A arithmetic, B answer checker, C table
  statistics, D symbolic math, finance and units. Catalogue in § 6.
- One definition per operation serves both surfaces, so a CLI verb and its MCP tool always have
  the same name, inputs and result (CONVENTIONS § 2).
- Works with no gateway: the CLI and the stdio MCP server each run standalone.
- Mountable at beherouter with the existing `mcp-stdio` plugin, with no beherouter change.
- Results are reproducible and labelled exact or rounded (§ 5).
- Optional step trace on every operation (§ 7).

**Non-goals**

- No state: no store, sessions, database, port or deployment. Rows are passed in each call.
- No row filtering, joins or data fetching; no charts.
- No natural-language input ("what is 5% of my revenue"). Inputs are expressions and
  parameters.
- No school-style derivations for symbolic solving (§ 7).
- No live currency rates or market data. Rates and densities are arguments.
- No randomness (no sampling, Monte Carlo or random numbers).
- Adoption by the client project and a beheview UI plugin.

**Anti-goals** (it fails even if it works)

- A rounded or approximate value presented as exact.
- Binary-float artefacts in a result (`0.30000000000000004`).
- Untrusted input reaching `eval`, `exec` or `sympy.sympify`.
- A call that can hang or exhaust memory.
- A silent drop: rows or values skipped without the result saying how many and why.

## 4. Approaches

1. **One operation catalogue, two thin surfaces.** Each operation is a pure function with a
   typed input, a typed result and a trace. The CLI and a stdio MCP server are generated from
   the catalogue. No port. This is behesid's shape.
2. **CLI only**, exposed as MCP by beherouter's `beheaxi-cli` plugin. Least code, but each call
   starts a Python process (SymPy import is about a second) and there is no MCP without the
   gateway.
3. **HTTP service** on a § 7 port with the CLI as a client. Fast and could hold state, but
   behemath has none, and it adds a port, auth, a container and a runbook.

**The owner picked 1.** It gives a real CLI and a real MCP server that work without the
gateway, keeps gateway calls fast (one live process), and needs nothing deployed.

## 5. Numbers

### 5.1 Arithmetic model (call)

- No binary floats anywhere in areas A, B, C and D-finance/units. Values are exact rationals
  (`fractions.Fraction`) through + − × / and integer powers.
- An operation that leaves the rationals (`sqrt`, `ln`, `exp`, fractional powers, IRR, standard
  deviation) is computed in `decimal` at 50 significant digits.
- Symbolic operations use SymPy with rational coefficients; a decimal literal `0.1` becomes
  `1/10`, never a float.

### 5.2 Input numbers (call)

A number argument is a JSON number or a string. JSON numbers are read without float error (CLI:
`parse_float=Decimal`; MCP, where the SDK has already made a float: shortest round-trip
`repr`). Strings and numbers inside expressions and texts are read by `locale`:

| `locale` | Decimal mark | Grouping | Example |
|---|---|---|---|
| `ru`, `kk` | `,` or `.` | space, NBSP, thin space | `1 385,1` |
| `en` | `.` | `,` or the spaces above | `1,385.1` |

Accepted operators: `+ - * / ^ **`, `× · ÷ −`, and Latin or Cyrillic `x`/`х` between operands.
Scale words multiply: `тыс`, `мың`, `thousand`, `k` = 10³; `млн`, `million`, `mln` = 10⁶;
`млрд`, `billion`, `bn` = 10⁹. A trailing `%` on a literal divides by 100.

`locale` is a per-call argument on every operation; default from `BEHEMATH_LOCALE`, else `en`.

### 5.2.1 Grammar rules for ambiguous tokens (call)

The rule throughout: **when a token could mean two things, refuse and say how to write it**
(`invalid_input` with a hint). behemath never picks a reading silently.

- **Digit grouping by space.** A space joins digits only when exactly three digits follow it
  and the group before it has one to three digits (`1 385`, `12 345 678`). `check` uses the same
  rule on free text.
- **Comma.** Inside a number it is the decimal mark (`ru`, `kk`) or a grouping mark before
  exactly three digits (`en`). Function arguments are separated by `;`, or by a comma followed
  by a space (`max(1, 5)`). A comma between digits inside a function call with no space after it
  (`max(1,5)`) is refused as ambiguous. In `en`, a comma not followed by exactly three digits is
  refused.
- **`x` / `х`.** In areas A, B, D2 and D3 it is multiplication when it stands between two
  operands, unless `vars` defines a variable of that name. In D1 it is always a symbol;
  multiplication there is written `*`, `×` or `·`.
- **Implicit multiplication** exists only in D1 and only as a number followed by a symbol or an
  opening parenthesis (`2x`, `2(x + 1)`). Adjacent letters are one symbol (`ab` is not `a·b`).
- **Names** resolve in this order: a declared variable or symbol (`vars`, `for`, `by`, `values`),
  then a function, then the constants `pi` and `e`. An unknown name is refused
  in areas A, B, D2 and D3, and is a free symbol in D1.
- **Scale words and units** are recognised only directly after a number literal (`5 тыс`,
  `120 t`), and units only in the D3 verbs. Elsewhere the same letters are ordinary names.

### 5.3 Output numbers (call)

- Every computed number is a **string in canonical form**: digits, `.` as decimal mark, leading
  `-`, no grouping, no exponent (`"446400"`, `"0.3"`). Strings keep every digit; JSON numbers
  would pass through doubles in most clients. Counts of things (`count`, `n`, `rank`, numbers of
  rows, points or periods) are not computed values: they are JSON integers on every operation.
- Argument `numbers: "json"` switches computed numbers to JSON numbers for callers that need
  typed values and accept double precision.
- A headline result carries three fields: `value`, `exact` (boolean) and `formatted` (written
  for `locale`: `446 400`, `1 385,1`; `en`: `446,400`).
- **Rounding.** An exact terminating value is returned whole. Otherwise the value is rounded to
  `places` decimal places (default 6) and `exact` is `false`. `places` given explicitly rounds
  exact values too and sets `exact: false` when digits were dropped. Mode `rounding`:
  `half_up` (default) or `half_even`.
- Table cells behemath computes follow the same rules with default `places` 4.

## 6. Operation catalogue

34 operations. The name is the CLI verb; the MCP tool is `behemath_<verb>` with hyphens as
underscores. None is mutating. **Pinned**: `calculate`, `check`, `aggregate`, `convert`,
`health`. **(call: the list, the names and the pin set.)**

Every operation also accepts the common arguments `steps`, `locale`, `places`, `rounding`,
`numbers`.

### A. Arithmetic

| Verb | Input | Result |
|---|---|---|
| `calculate` | `expression`, optional `vars` (name → number) | value of the expression. Functions: `sqrt abs min max round floor ceil ln log10 exp`; constants `pi`, `e` |

**Odd roots of negative numbers (owner decision, 2026-12-16).** Every verb that evaluates the
arithmetic grammar (`calculate`, `verify`, `check`) reads a negative base with a rational
exponent p/q in lowest terms as the symbolic verbs do: q odd gives the real value
sign·|base|^(p/q), with sign −1 for an odd p (`(-8)^(1/3)` = −2, `(-8)^(2/3)` = 4,
`(-8)^(-1/3)` = −0.5, all exact; `(-2)^(1/3)` inexact to 50 digits); q even is a `math_error`
"the result is not a real number". A decimal exponent is a rational (`(-8)^0.2` has q = 5); an
exponent that is itself an inexact computed value (`(-8)^sqrt(2)`) has no real value and is a
`math_error`. `-8^(1/3)` keeps normal precedence. A result that used the reading carries
`note: "odd roots of negative numbers are taken as real"` (the symbolic verbs' wording and key),
and so does the `power` step. `calculate-units` takes whole powers only, so the rule does not
arise there.
| `percent-of` | `part`, `whole` | `part / whole × 100` |
| `percent-change` | `old`, `new` | change in % and the absolute difference |
| `percent-apply` | `base`, `percent` (signed) | base changed by that percentage, and the delta |
| `shares` | `values` (list, optional `labels`), `balance` (bool) | each value's % of the total; with `balance` the rounded shares sum to exactly 100 (largest remainder) |
| `round` | `value`, `places` or `significant` | the rounded value |
| `format` | `value` | the number written for `locale` |

### B. Checker

| Verb | Input | Result |
|---|---|---|
| `check` | `text` | every calculation the text states, recomputed (below) |
| `verify` | `expression`, `claimed` | whether `claimed` equals the expression's value within `claimed`'s own written rounding |

`check` finds two shapes: «expression = result» and «result (expression)». It must handle:

- results with a scale word or `%` (a `%` result is the ratio × 100 unless the expression
  already multiplies by 100; a scaled result is compared both ways: operands in units or
  already in the scale);
- markdown emphasis around results (`**…**`, `__…__`);
- operands carrying a one- or two-word name («Plant A 199,1 + Plant B 203,3»);
- an en dash as a range, never a minus; a hyphen as minus only with spaces around it;
- dates, times, list numbering and digits inside names are not numbers.

A result is **right** when it equals the computed value exactly, or when it is a rounding of
the value that keeps enough of it **(owner decision, 2026-12-16)**: (1) the value lies within
half a unit of the result's last written decimal place, and (2) the written number keeps at
least 2 significant digits after `=`, or at least 1 after an approximation mark (`≈`, `~`, or a
word directly before the result: `около`, `примерно`, `приблизительно`, `шамамен`, `about`,
`approximately`, ...). `1/3 = 0`, `1/3 = 0,3`, `10/3 = 3` and `7/2 = 4` are wrong;
`1/3 ≈ 0,3`, `100/3 = 33`, `199,6 + 0,3 = 200` are right. Digits are counted on the written
number from its first non-zero digit to its last written place (`0,01`: 1, `200`: 3), on the
number before a `%` or a scale word (`2,5 млн`: 2). A result rejected by (2) has
`reason: "rounding too coarse"`; its suggestion is the value at the fewest places, at least the
written ones, that satisfy the rule (`0,33`, `3,3`), and its correction sentence says the
rounding is too coarse. `verify` applies the same rule; a `claimed` that starts with `≈`, `~` or
one of the words is the approximate form. Each
found calculation returns `expression`, `written`, `value`, `right`, `correct`, `formatted`,
and `start`/`end` offsets in the text. With `corrections: true` each wrong one also carries a
one-line correction sentence in `locale` (`ru`, `kk`, `en`).

### C. Tables

Rows are a list of JSON objects passed as `rows` (CLI: § 8). A field name may be a dotted path
(`plant.title`). A group or key value that is an object is keyed by its `name`, else `title`,
else `id`. A numeric cell is a number or a string read per § 5.2. Cells that are null or not
numeric are skipped, and the result's `skipped` says how many per field and gives the first
example. A missing field is an error, not an empty result.

| Verb | Input | Result |
|---|---|---|
| `aggregate` | `agg_fields` (field → `sum`/`mean`/`median`/`count`/`min`/`max`), optional `group_field` | one row per group (one row in total without `group_field`); each non-negative `sum` gets `<field>_share_pct`. A row with no group value is an error |
| `stats` | `metric_field`, optional `group_field`, `ddof` (0 default) | count, sum, mean, median, std, min, max, q1, q3. (Not `describe`: beheaxi reserves that verb) |
| `diff` | `rows_a`, `rows_b`, `key_field`, `value_fields`, optional `label_field` | per key: a, b, diff, diff_pct; keys on one side only are listed; a repeated key is an error |
| `rank` | `metric_field`, `group_field`, `outlier_z` (2.0) | rank, the metric summed per group, deviation from the mean of those sums in %, z-score, outlier flag |
| `anomalies` | `metric_field`, `method` (`zscore`/`iqr`/`mad`), `threshold` | each row with score and reason, plus a summary. `zscore`: \|x − mean\| / std, default threshold 2.0. `iqr`: outside Q1 − k·IQR … Q3 + k·IQR, `threshold` is k, default 1.5. `mad`: modified z-score 0.6745 · \|x − median\| / MAD, default 3.5 |
| `trend` | `metric_field`, `date_field`, `window` (rows, default 7) | moving average, % change per row; summary: direction (`flat` under 1% total change), total change first → last in %, volatility (population standard deviation of the metric) |
| `correlate` | `field_a`, `field_b`, `method` (`pearson`/`spearman`) | coefficient, n, direction, strength (\|r\| < 0.3 weak, < 0.7 moderate, else strong) |
| `reconcile` | `rows`, `fields`, `suffix_a` (`a`), `suffix_b` (`b`), `critical_ratio` (0.05) | each row carries `<field>_<suffix_a>` and `<field>_<suffix_b>`; the result adds `<field>_diff` and flags a row critical when \|a − b\| > ratio × max(\|a\|, \|b\|) |

This section and § 6 B are the complete requirement for areas B and C: behemath does not have
to match the earlier implementation's output, and `check` finds the two shapes named there and no others.

Quantiles use linear interpolation between closest ranks. `trend` orders rows by `date_field`
as text and does not fill missing dates.

### D1. Symbolic

Expressions use the same grammar as `calculate` plus free symbols; an equation is two
expressions around `=`. Argument names that are Python keywords (`for`, `from`) are the wire
names; the models alias them.

| Verb | Input | Result |
|---|---|---|
| `solve` | `equations` (one or a list), `for` (symbols), `domain` (`real` default, `complex`) | the solutions, exact form plus decimal value; "no solution" and "infinitely many" are results, not errors |
| `simplify` | `expression` | simplified expression |
| `expand` | `expression` | expanded expression |
| `factor` | `expression` | factored expression |
| `differentiate` | `expression`, `by`, `order` (1) | the derivative |
| `integrate` | `expression`, `by`, optional `from`/`to` | antiderivative, or the definite value |
| `substitute` | `expression`, `values` (symbol → number or expression) | the resulting expression, and its value when no symbol is left |

Symbolic results are returned as a plain-text expression in the input grammar and as LaTeX.

### D2. Finance

Rates are percentages per period (`rate: 12` is 12%). Cash flows are a list, period 0 first.

| Verb | Input | Result |
|---|---|---|
| `npv` | `rate`, `cashflows`, `first_period` (0 default, or 1) | net present value. With 0 (the financial definition) the first flow is at period 0 and not discounted; with 1 every flow is discounted from period 1, which is what a spreadsheet's NPV(rate; flows) computes **(owner decision, 2026-12-16)**. `irr` is the same under both |
| `irr` | `cashflows` | internal rate of return in %; no sign change in the flows is a math error |
| `loan-schedule` | `principal`, `rate` (annual %), `periods`, `per_year` (12), `kind` (`annuity`/`differentiated`) | payment per period, a row per period (payment, interest, principal, balance), totals; the last payment absorbs rounding so the balance ends at exactly 0 |
| `future-value` | `present`, `rate`, `periods`, optional `payment`, `convention` (`plain` default, or `cashflow`), `payment_at` (`end` default, or `begin`) | future value. `cashflow` is the spreadsheet FV(rate, nper, pmt, pv, type): paid out negative, the result balances the flows **(owner decision, 2026-12-17)** |
| `present-value` | `future`, `rate`, `periods`, optional `payment`, `convention`, `payment_at` | present value; `cashflow` is the spreadsheet PV(rate, nper, pmt, fv, type) |
| `cagr` | `start`, `end`, `periods` | compound annual growth rate in % |
| `simple-interest` | `principal`, `rate`, `periods` | interest and total |

Money in `loan-schedule` is rounded per `places` (default 2).

### D3. Units

| Verb | Input | Result |
|---|---|---|
| `convert` | `value`, `from`, `to`, optional `factors` | the converted value |
| `calculate-units` | `expression` with unit-carrying numbers, optional `to` | the value in `to` (or the first operand's unit); adding incompatible dimensions is a math error |

- behemath ships its own unit table **(call: own table, not the `pint` library)**, so factors
  are exact rationals and units have `ru`/`kk`/`en` aliases. It covers mass, length, area,
  volume, time, energy, power, pressure, temperature (°C/K/°F, affine), and the count scales of
  § 5.2. Oil units are included: `bbl`, `t`, `m3`, `l`, `gal`.
- A conversion between dimensions needs a bridge in `factors`: `{"density": "0.85 t/m3"}` for
  mass ↔ volume, `{"rate": "510 KZT/USD"}` for currencies. Currency codes are units only when a
  rate is given. Without the bridge the call is a math error naming the missing factor.
- **Currencies (owner decision, 2026-12-16).** A currency is an active ISO 4217 alphabetic
  code, from a frozen table in the kernel (`kernel/currencies.py`: ISO 4217 List One of
  2026-09-17, 178 codes with the fund, metal and accounting codes on it). Any other token of
  three capitals is refused with `invalid_input` ("`XYZ` is not an ISO 4217 currency code or a
  known unit"), unless it spells a unit in another case, which keeps its spelling hint
  (`KWH` → `kWh`). No ISO code collides with a unit or prefixed-unit spelling (a test checks
  every code). Amounts in one currency add; converting between currencies needs a rate.
  Currency signs (`₸`, `$`) are not units. The restriction is for the unit verbs only: `check`
  reads any currency token in a text. Agents are told to write ISO codes by the behemath skill.

### Housekeeping

| Verb | Result |
|---|---|
| `health` | version, library versions, and the result of a built-in self-test (one fixed case per area) |

## 7. Step trace

With `steps: true` (CLI `--steps`) **(owner: the feature; call: the shape)** the result gains

```json
"steps": [
  {"n": 1, "op": "multiply", "inputs": ["620", "24"], "result": "14880"},
  {"n": 2, "op": "multiply", "inputs": ["14880", "30"], "result": "446400"}
]
```

- `op` is a fixed vocabulary per area; an optional `note` explains a non-obvious step
  ("3 rows skipped: `volume` is null").
- The trace is produced by the same code path that computes the result, never reconstructed
  afterwards, so it cannot disagree with the answer.
- Arithmetic, checker, finance, units: one step per operation applied, in evaluation order.
- Tables: one step per stage (rows read, rows skipped, each group's aggregate, total, each
  share), not one per row.
- Symbolic: one step per transformation behemath applies (parse, substitute, simplify, solve
  for `x`, evaluate numerically). It is **not** a textbook derivation; SymPy does not produce
  one and behemath does not invent one.
- At most 200 steps are returned; beyond that the list is cut and `steps_truncated: true` is
  set.
- Without the argument no trace is built or returned.

## 8. Surfaces

### 8.1 Result and errors (call)

Success, on both surfaces:

```json
{"ok": true, "value": "446400", "exact": true, "formatted": "446 400"}
```

A failure the caller can fix is **data**, not a protocol error, so the model can react:

```json
{"ok": false, "error": {"code": "math_error", "message": "division by zero",
                         "hint": "the divisor `b - 4` is 0 for b = 4"}}
```

| Outcome | `error.code` | CLI exit |
|---|---|---|
| success | — | 0 |
| `check` or `verify` found a wrong calculation (`ok: true`) | — | 10 |
| input the caller can correct: unparsable expression, unknown unit, missing field, empty rows | `invalid_input` | 11 |
| mathematically impossible: division by zero, IRR without a sign change, incompatible units, no convergence | `math_error` | 12 |
| a § 9 limit was hit | `limit_exceeded` | 13 |
| every symbolic worker was taken for the whole time limit: retry unchanged | `busy` | 14 |

An `ok: false` document goes to **stdout** as the run's single JSON document, followed by the
domain exit code, as in behesid.

Arguments that break the operation's **schema** are usage errors, not data: a missing required
argument, a wrong type, an unknown enum value, `places: -1`, an unknown flag, malformed JSON.
The CLI exits 2 with the beheaxi error envelope on stderr; the MCP tool returns a tool error
whose text is the same envelope (behesid's pattern). `invalid_input` is for arguments that fit
the schema but cannot be used. Codes 0 to 9 keep their beheaxi meaning.

### 8.2 CLI

- `behemath` on `BeheaxiApp`; the verbs are generated from the catalogue. `describe --json`,
  the no-arg dashboard and the global flags come from beheaxi. `beheaxi conformance behemath`
  passes in CI.
- **Every argument is a named option** (`behemath calculate --expression "620 × 24 × 30"
  --steps`), none is positional **(call)**. beheaxi makes every required argument positional,
  and a positional that starts with `-` (`"-3 + 5"`, a negative `base`) is read as a flag and
  fails. An option's value may start with `-`. The price: the manifest lists every argument as
  optional, and behemath itself enforces which are required (a usage error, § 8.1).
- Structured arguments (`rows`, `vars`, `cashflows`, `values`, `factors`) come as JSON:
  `--input FILE`, or `--input -` for stdin. Any argument may come that way. The document is the same object the MCP tool takes;
  options given on the command line override its keys. A terminal on stdin is refused, not
  waited on.
- Human mode prints `formatted` and, with `--steps`, a numbered list. `--json` prints the § 8.1
  document.

### 8.3 MCP

- `behemath-mcp`: a FastMCP server over **stdio only**, server name `behemath`, one tool per
  operation with input and output schemas taken from the catalogue's models, all annotated
  read-only. It is the optional extra `behemath[mcp]`, as in behesid.
- It opens no file and no socket. One JSON line per call goes to stderr (time, tool, duration,
  `ok`, error code); never an argument value.

### 8.4 Gateway

beherouter mounts it with `mcp-stdio`: command `behemath-mcp`, probe `behemath_health`, pinned
tools as § 6. The entry is documented in `README.md` and `CONNECTIONS.md`. CI proves the mount
by attaching behemath to a released beherouter and calling `behemath_calculate` through it, as
behesid's CI does. The mount test copies behesid's smoke script: beherouter needs FastMCP 3
and behemath FastMCP 4, so the released beherouter is installed into its own environment.

The `beheaxi-cli` plugin can also mount the CLI, but it passes no stdin, so it reaches only the
operations whose arguments are all scalars. It is documented as a limited fallback and not
tested.

## 9. Safety and limits (call)

- behemath has **its own tokenizer and parser** for the expression grammar. The parse tree is
  evaluated by behemath (A, B, D2, D3) or translated node by node into SymPy objects (D1).
  Input text never reaches `eval`, `exec`, `sympify` or `parse_expr`.
- Symbolic operations run in a **worker process** that is killed at the time limit and has a
  memory cap where the OS enforces one (`resource.setrlimit`; reliable on Linux, best effort on
  macOS). The time limit is the guarantee on both. behemath supports macOS and Linux only.
- Limits, each overridable by a `BEHEMATH_` env var or `~/.config/behemath/config.toml`
  (CONVENTIONS § 6):

| Limit | Default |
|---|---|
| expression length | 2 000 characters |
| `check` text length | 200 000 characters |
| exponent magnitude; digits in any intermediate value | 10 000; 100 000 |
| rows per call; input document size | 50 000; 10 MB |
| wall time per call (worker operations) | 10 s |
| worker memory | 1 GB |

## 10. Architecture

```
src/behemath/
  kernel/        pure: numbers (parse, format, round), expr (tokens, parser, tree, evaluator),
                 trace, arith, check, tables, symbolic, finance, units (+ unit table as data)
  catalogue.py   one entry per operation: name, summary, pinned, input model, output model, handler
  worker.py      the limited subprocess for symbolic work
  config.py      limits and locale from defaults < config file < env < arguments
  cli.py         BeheaxiApp built from the catalogue (composition root)
  mcp_surface.py FastMCP server built from the catalogue (composition root)
  mcp_main.py    entry point of behemath-mcp
```

- Input and output models are pydantic. The kernel does no I/O and imports neither surface;
  `import-linter` enforces it.
- SymPy is imported only inside the worker, so `behemath calculate` starts fast.
- Dependencies: `beheaxi>=0.2.3,<0.3`, `pydantic>=2.8,<3`, `sympy`; extra `mcp`:
  `fastmcp>=4.1.2,<5` (behesid's pin). No pandas, NumPy or pint **(call)**: the table
  statistics are small and must be exact.
- Python ≥ 3.12, `uv`, hatchling, ruff, mypy strict, pytest; the CI layout follows behesid.
- Initial version `0.1.0`, as the siblings started; later bumps are patch only.
- **CI.** All checks live in `scripts/ci.sh` (ruff, mypy, import-linter, pytest, conformance); the
  GitHub workflow only calls that script, so "CI passes" means the same locally and on GitHub.
  The repository is public at `github.com/behemotion/behemath` under Apache-2.0 (owner, 2026-12-16).

## 11. Delivery

One spec, six milestones. Each leaves the CLI and the MCP server working for what exists so
far. Nothing is tagged or announced until all six are done, because the owner wants every area
in version 1. The implementation plan may be written per milestone.

| # | Milestone | Contents |
|---|---|---|
| M1 | Skeleton + arithmetic | package, numbers, parser, catalogue, CLI, MCP, `health`, area A, step trace, limits, CI with conformance |
| M2 | Checker | area B |
| M3 | Tables | area C |
| M4 | Finance + units | D2, D3 |
| M5 | Symbolic | worker process, D1 |
| M6 | Harness | gateway mount proven in CI; `beheskills/behemath/SKILL.md`; `README.md`, `CONNECTIONS.md`, `HARNESS-DIVERGENCES.md` and the umbrella catalogue brought up to date |

## 12. Acceptance

- Every operation has tests for: a normal case, each error code it can return, its step trace,
  and `ru` and `en` number forms. All test numbers are invented.
- `calculate "0.1 + 0.2"` is `"0.3"`, exact. `calculate "620 × 24 × 30"` is `"446400"`.
- `check` on a text stating `430 thousand (620 × 24 × 30)` reports one wrong calculation with
  `correct` 446400 and exits 10.
- For every operation, the CLI with `--json` and the MCP tool return the same document for the
  same arguments (one parametrised test over the catalogue).
- For every operation with a single `value`, the trace's last step result equals it (same
  parametrised test).
- A symbolic call that cannot finish returns `limit_exceeded` within the time limit and leaves
  no process behind.
- Cold `behemath calculate "1+1" --json` completes without importing SymPy.
- `scripts/ci.sh` passes, including `beheaxi conformance behemath` and the beherouter mount
  test.

## 13. Left to the builder

- Module boundaries inside `kernel/`, the parsing technique, and the internal tree types.
- Field names of result models beyond those fixed in §§ 5 to 8.
- The `op` vocabulary of the trace per area.
- The full unit list and aliases within the dimensions named in § 6 D3.
- The correction sentences' exact wording in the three locales.
- SymPy's version pin and which SymPy routines back each D1 verb.
