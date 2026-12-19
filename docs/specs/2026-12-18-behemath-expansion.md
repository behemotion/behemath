# behemath expansion: chains, matrices, calculus, analysis, data and streams (design)

**Date:** 2026-12-18
**Status:** draft, awaiting owner approval
**Extends:** [`2026-12-14-behemath-design.md`](2026-12-14-behemath-design.md) ("the base spec"). Every
rule of the base spec holds unless this document changes it by name (§ 3 lists the changes).
**Touches:** `behemath` (code, README, registry entry, CHANGELOG), `beheskills` (the behemath
skill, by handoff), the umbrella (`suite/constraints.txt` for one new pin, the catalogue and
plan item 20, by handoff). No change to beherouter or beheaxi source.

Sections marked **(owner)** record what the owner said. Sections marked **(call)** are the
author's decisions; the owner has not discussed them and may overrule any of them. Everything
not marked is a **(call)**.

## 1. Intent

behemath 0.1.3 has 34 operations. Each area stops at the basics, and four gaps were found by
reading the code and probing the CLI on 2026-12-18:

1. **No operation chains.** A single expression of any depth works, exactly and with a trace.
   Nothing connects one call to the next: the model copies a number out of one result into the
   next call. A value marked `exact: false` is copied rounded (6 places, 4 in a table cell), so
   error builds up across a chain although each call is exact. `vars` takes numbers only, one
   call gives one output, and no formula can run per row. This breaks the base spec's intent
   ("the model never does math itself"): every relay is a place to mistype or round.
2. **No matrices.** `[` is not in the grammar and no verb takes a matrix.
3. **Derivatives cover one case.** `differentiate` takes one variable and returns an
   expression. Mixed partials, gradient, Jacobian, Hessian, the value at a point, implicit
   differentiation, unknown functions, and a derivative of a data column are missing.
4. **Thin analysis and one input form.** No variance, percentiles, histogram, regression,
   forecast, significance test or distribution. Rows arrive only as inline JSON objects; there
   is no filter, sort, join, derived column, or anything incremental.

The owner asked for **more math operations, more standard analysis tools, and more ways to
work with data and data streams** **(owner)**, pointed out the **missing operation chains**
**(owner)**, and said behemath is **definitely missing matrix operations and derivatives**
**(owner)**. The owner asked for one spec that holds every finding **(owner)**.

## 2. What exists today (verified 2026-12-18)

| Area | Works | Refused or absent |
|---|---|---|
| A | `+ - * / ^`, `sqrt abs min max round floor ceil ln log10 exp`, `vars` as numbers | `sin`, `log(8; 2)`, `5!`, `mod`, `gcd`, `1e3` (each refused with a hint) |
| C | aggregate, stats, diff, rank, anomalies, trend, correlate, reconcile | everything in § 1 item 4 |
| D1 | solve, simplify, expand, factor, differentiate, integrate, substitute; 19 functions | `x^2 - 4 > 0`, `limit`, matrices, `by: "x, y"`, `f(x)` |
| D2 | npv, irr, loan-schedule, FV, PV, cagr, simple-interest | dated flows, MIRR, payback, solving for payment, rate or term, depreciation, bonds |

Two facts shape the design:

- There are **two function tables**: `kernel/expr/evaluate.py` (10 names, used by A, B, D2,
  D3) and `kernel/symbolic/translate.py` (19 names, D1). That is why `sin` works in `simplify`
  and not in `calculate`.
- Both surfaces go through `run.execute()` and one `Operation` entry per verb, and handlers
  return **rendered** documents (rounded text). A chain needs the unrounded value.

## 3. Goals, non-goals, anti-goals

**Goals**

- A multi-step computation runs in **one call**, with values passing between steps at the
  precision they were computed, and one result document.
- Matrices, the missing derivative forms, limits, series, sums, extrema, optimisation and
  ordinary differential equations.
- The standard descriptive, regression, forecasting, inferential and process-control tools.
- Rows in compact forms, row preparation (derive, filter, sort, join, pivot, resample), and
  incremental summaries over batches and streams.
- Every existing call keeps its result: all changes to existing verbs are new optional
  arguments. The exceptions, both in § 5.1: e-notation in D1, and calls that were refused
  for an unknown function and now succeed.

**Changes to the base spec's non-goals**

| Base spec § 3 non-goal | Now |
|---|---|
| "No row filtering, joins" | **Lifted** (§ 8). The owner asked for more ways to work with data; reading that as lifting this line is the author's call |
| "No state: no store, sessions, database, port or deployment" | **Kept.** Incremental work carries its state in the caller's hands (§ 9) |
| "No data fetching; no charts" | Kept. The MCP server still opens no file and no socket |
| "No natural-language input" | Kept |
| "No live currency rates or market data" | Kept |
| "No randomness" | **Kept.** So no bootstrap, no Monte Carlo, no random sampling. Every method here is deterministic |
| "No school-style derivations" | Kept |

**Anti-goals.** The base spec's five hold. Two are added:

- A **forecast, a fitted value or a p-value presented as a computed fact.** Each is marked
  `exact: false`, and a forecast or prediction also carries `estimate: true`.
- A chain whose result **differs from the same steps computed in one expression** because a
  value was rounded between steps.

## 4. Approaches

1. **Grow the catalogue, add a `chain` verb.** New operations are ordinary catalogue entries;
   existing verbs gain optional arguments; `chain` runs a list of catalogue operations and
   passes values between them. Every step keeps its typed input, typed result, trace, limits
   and CLI = MCP parity for free.
2. **One `compute` verb with a small language** (several statements, assignments, calls).
   Most expressive, but it is a language to design and teach, its arguments cannot be checked
   by a JSON schema, and a model's mistake surfaces as a parse error deep in a script.
3. **Put pandas, NumPy and SciPy underneath** and expose data-frame operations. Fast breadth,
   but binary floats break the first two anti-goals of the base spec, and the dependencies are
   heavy for a tool whose arithmetic command must start fast.

**Picked: 1 (call).** It is the base spec's own shape, it needs no second engine, and a
`define` block on `calculate` covers the common "several named formulas" case without a
language. The owner has not chosen between these; say so if 2 or 3 is wanted.

## 5. Expressions and chains

### 5.1 One function table

A single table in `kernel/expr` defines every function name, its arity and its domain check;
both evaluators read it. Functions available **everywhere** after the change:

`sqrt abs min max round floor ceil trunc sign ln log log2 log10 exp root` ·
`sin cos tan asin acos atan sinh cosh tanh` · `factorial gcd lcm comb perm mod` ·
`sum mean` (two or more arguments).

- `log(x)` is the natural logarithm, as in D1 today; `log(x; b)` is base `b`. `root(x; n)` is
  the real n-th root. `mod(a; b)` has the sign of `b`. There is no `mod` operator.
- `n!` is accepted after a number, a name or a closing parenthesis and means `factorial(n)`.
  Factorial, `gcd`, `lcm`, `comb` and `perm` need non-negative whole arguments (`gcd`, `lcm`:
  any whole numbers) and are refused otherwise. `factorial(n)` obeys `max_digits`.
- Trigonometric arguments are radians. A number directly followed by `°` or `deg` is
  multiplied by π/180 (`sin(30°)`), under the scale-word rule of base § 5.2.1.
- In `calculate`, a trigonometric, logarithmic or exponential result is computed at 50
  digits and is `exact: false`, except where the argument makes it rational by a rule the
  evaluator can prove without symbols (`sin(0)`, `ln(1)`, `exp(0)`, `log(8; 2)`). `simplify`
  gives the exact form of the others (`sin(pi/6)` is `1/2`).
- **Existing calls keep their reading.** A name declared in `vars`, `for`, `by` or `values`
  wins over a function, as today, so a variable called `sum` or `mean` still works; `vars`
  refuses only the ten function names it refuses today. In D1 a name that is new to D1 is a
  function only when `(` follows it; otherwise it is a free symbol, as today (`sum + mean`).
- **`check` and the text form of `verify` do not change.** They keep today's ten function
  names and their own readings of `!`, `°` and number literals in free text; none of this
  section applies to them. Prose such as "sum (120 + 30)" is read as it is now.
- **e-notation** is a number literal everywhere a number is read: arguments, `vars`, table
  cells and expressions (`1e3`, `2.5E-4`), except the free text `check` reads. A declared variable or symbol of that spelling
  (`e3`) wins. **This changes D1**, where `1e3` read as `1 * e3` until now: after the change it
  is 1000, and the product is written `1*e3`. It is the one behaviour change to an existing
  call, and the CHANGELOG says so.

### 5.2 Formula sheet: `define` on `calculate`

`calculate` gains `define`: a mapping of name → expression. A definition may use `vars`,
constants and other definitions, in any order; behemath orders them by dependency. A cycle, a
name that is also in `vars`, or a function or constant name is `invalid_input`.

```json
{"define": {"margin": "revenue - cost", "margin_pct": "margin / revenue * 100",
            "tax": "margin * 20%"},
 "vars": {"revenue": 1250.5, "cost": 830}}
```

- The result has `values`: name → `{value, exact, formatted}` for every definition, in
  dependency order.
- `expression` becomes optional when `define` is given. With it, the headline is its value;
  without it, there is no headline `value` and human mode prints one line per name.
- Definitions pass to each other **unrounded**. The trace is one list; a step that completes a
  definition carries `note: "= <name>"`.
- At most 200 definitions; each obeys `max_expression_chars`.
- `verify` and `calculate-units` do not take `define`.

### 5.3 `chain`

| Verb | Input | Result |
|---|---|---|
| `chain` | `calls`: a list of `{id, op, args}`; `return`: call ids, or `"all"` (default: the last call) | `results`: id → that call's document; `order`: the ids run |

- The list is named `calls`, not `steps`: `steps` stays the trace switch on every verb. Below,
  "a step" is one item of `calls`.
- `op` is any catalogue verb except `chain` and `health`. `args` is that verb's arguments.
- **References.** Anywhere inside `args`, the object `{"$ref": "<id>.<path>"}` stands for a
  value of an earlier step. The path uses `.` for keys and `[n]` for a list item
  (`totals.rows[0].values.sales`); `[*]` collects one value per list item into a list
  (`totals.rows[*].values.sales`). A reference may yield a number, a string (an expression),
  a list or a whole `rows` list. A reference to a later or unknown step, or a path that finds
  nothing, is `invalid_input` naming the step and the path.
- **Precision.** A referenced number enters the next step as the producing step computed it:
  an exact rational stays that rational, an irrational value keeps its 50 significant digits.
  The rounded text is only what is printed. Rows produced by one step and consumed by another
  carry their cells the same way. A symbolic `expression` passes as its exact text.
- **Common arguments.** `locale`, `places`, `rounding`, `numbers` and `steps` given to `chain`
  are the defaults of every step; a step's own `args` override them.
- **Failure.** The chain stops at the first step whose document is `ok: false`. The chain's
  document is then `ok: false`, its `error` is that step's error plus `step: "<id>"`, and
  `results` holds the steps that finished and were asked for in `return`. The exit code is
  the failing step's.
- **Checking.** Before anything runs, the chain's own shape is checked: `id`s are unique
  plain names, every `op` exists, every reference names an earlier step. A fault there is a
  usage error, as for any verb (exit 2, no document). A step's `args` are checked against its
  verb's schema when the step is reached, after its references are filled in; a fault there
  is a step failure with code `invalid_input`, handled as "Failure" above, so the finished
  steps are not lost.
- **Exit 10.** If a `check` or `verify` step finds a wrong calculation, the chain still runs
  to the end and exits 10.
- **Limits.** At most 50 steps (`BEHEMATH_MAX_CHAIN_STEPS`). One deadline, `time_limit_s`,
  covers the whole chain. `max_rows` and the other input limits apply to every step.
  `max_output_chars` applies to the chain's document, so rows that only pass between steps
  never count against it.
- **Trace.** With `steps`, each returned step document carries its own `steps`.
- `chain` is **pinned** at the gateway (the pin set becomes six), because it is how an agent
  does any multi-step calculation.
- The symbolic worker is started only if a step needs it.

```json
{"calls": [
  {"id": "t", "op": "aggregate",
   "args": {"rows": [...], "agg_fields": {"sales": "sum"}, "group_field": "shop"}},
  {"id": "growth", "op": "percent-change",
   "args": {"old": {"$ref": "t.rows[0].values.sales"}, "new": {"$ref": "t.rows[1].values.sales"}}}
]}
```

## 6. Matrices

One verb. A matrix is a list of rows, each a list of cells; a cell is a number or an
expression in the D1 grammar. A vector is a one-column or one-row matrix, or a plain list
where the operation expects a vector (`b` of `solve`).

| Verb | Input | Result |
|---|---|---|
| `matrix` | `op`, `a`, optional `b`, optional `k`, `domain` (`real` default, `complex`) | per `op`, below |

| `op` | Needs | Result |
|---|---|---|
| `add`, `subtract`, `multiply` | `a`, `b` | `matrix` |
| `scale`, `power` | `a`, `k` (`power`: a whole number; negative inverts) | `matrix` |
| `transpose`, `inverse`, `rref` | `a` | `matrix` (`rref` adds `pivots`) |
| `trace`, `determinant`, `rank` | `a` | `value` (`rank` is a JSON integer) |
| `norm` | `a`, `k` (`1`, `2`, `inf`, `fro`; default `fro`) | `value` |
| `solve` | `a`, `b` | `kind` (`unique`, `none`, `infinite`); `matrix` for `unique`; a particular solution and `nullspace` for `infinite` |
| `nullspace` | `a` | `vectors` |
| `eigenvalues` | `a` | `eigenvalues`: each with `value` and `multiplicity` |
| `eigenvectors` | `a` | the same, each with `vectors` |
| `lu`, `qr`, `cholesky` | `a` | the named factors (`l`, `u`, `permutation`; `q`, `r`; `l`) |

- A result cell is `{"expression", "value", "exact"}` when it holds a symbol or an irrational
  number, else the canonical number string; the document has `exact` (all cells exact) and
  `latex`.
- Rational matrices give exact determinants, inverses, solutions and factorisations (`qr` and
  `cholesky` may contain square roots, returned as exact expressions with their values).
- **Eigenvalues** are exact when they are rational or roots of a quadratic factor of the
  characteristic polynomial; otherwise numeric at 50 digits, `exact: false`. In the real
  domain non-real eigenvalues are left out **and the result says how many** (`note`); in the
  complex domain each has `re` and `im`.
- A dimension mismatch or a non-square matrix where a square one is needed is
  `invalid_input`; a singular matrix for `inverse`, or a matrix that is not positive definite
  for `cholesky`, is `math_error`.
- Limits: at most 900 cells per matrix (`BEHEMATH_MAX_MATRIX_CELLS`, 30 × 30), and at most 36
  cells when any cell holds a symbol. Runs in the worker.
- Matrices built from table rows are not an input form of `matrix`: the covariance and
  correlation matrices come from `correlate` (§ 7.2) and least squares from `regress`.

## 7. Calculus and optimisation

### 7.1 `differentiate` (extended)

| New argument | Meaning |
|---|---|
| `by` as a list | Mixed partial, taken in the order written: `by: "x, y"` is ∂²f/∂x∂y. `order` is allowed only with one variable |
| `at` | name → value; the result gains `value`, `exact`, `formatted` at that point |
| `form` | `derivative` (default), `gradient`, `hessian`, `jacobian` |
| `implicit` | a name: `expression` is an equation and the result is d(`implicit`)/d(`by`) (`x^2 + y^2 = 1`, `implicit: "y"`, `by: "x"` gives `-x/y`) |
| `functions` | names of unknown functions (`f`); `f(x)` is then allowed and its derivative is written `diff(f(x); x)`, listed in `outside_grammar` |

- `gradient` and `hessian` take one expression and the variables in `by` (default: every free
  symbol, in alphabetical order, stated in the result as `variables`). `jacobian` takes
  several expressions separated by `;`. The result is `vector` or `matrix` in the cell form of
  § 6, with `variables`.
- `at` works with every form.

### 7.2 New symbolic verbs

| Verb | Input | Result |
|---|---|---|
| `limit` | `expression`, `by`, `to` (a number, `inf`, `-inf`), `direction` (`both` default, `left`, `right`) | the limit; `kind` is `finite`, `infinite` (with its sign) or `none` (the one-sided limits differ or it oscillates; both one-sided values are given when they exist). "No limit" is a result, not an error |
| `taylor` | `expression`, `by`, `around` (0), `order` (6, at most 30) | the polynomial up to and including `order`, and `remainder_order` |
| `summation` | `expression`, `index`, `from`, `to` (whole numbers, a symbol, `inf`) | the sum, exact where a closed form exists; a divergent sum is `kind: "divergent"`. `product: true` multiplies instead |
| `extrema` | `expression`, `by` (one to three variables), optional `from`/`to` (one variable only) | critical points, each with its value and `kind` (`minimum`, `maximum`, `saddle`, `inflection`, `undetermined`); over an interval also the global minimum and maximum including the ends; `complete: false` when the search may have missed points |
| `sensitivity` | `expression` or `define` + `output`, `vars` (the base point), optional `uncertainties` (name → standard uncertainty) | per variable: the partial derivative, its value at the base point, and the elasticity (% change of the output per 1% change of the input); with `uncertainties`, the first-order combined standard uncertainty and each variable's share of it |
| `minimize` | `expression`, `by`, optional `bounds` (name → `[low, high]`), `start` (name → value), `maximize` (false) | a local optimum found numerically: the point, the value, `converged`, `iterations`; always `exact: false` with `note: "local optimum from this start"`. Deterministic: the same input gives the same path |
| `linear-program` | `objective`, `constraints` (linear relations with `<=`, `>=`, `=`), `maximize` (false), `nonnegative` (true) | `kind` (`optimal`, `infeasible`, `unbounded`); the exact rational optimum and the point |
| `solve-ode` | `equation`, `function` (`y`), `by` (`x`), optional `conditions` (`{"y(0)": 1, "y'(0)": 0}`) | the solution as an equation for `y(x)`, with the arbitrary constants named `C1`, `C2` when no conditions fix them |

- `solve` gains **inequalities**: one relation with `<`, `<=`, `>`, `>=` or `!=` in one
  unknown returns `kind: "set"` with the intervals. Systems of inequalities and inequalities in
  several unknowns are refused. `solve` also gains `between` (`[low, high]`), which limits the
  numeric root search to that interval and reports roots only inside it.
- `sensitivity` is the reason `define` exists outside `calculate`: "how much does the result
  move per 1% of each input" is asked of a named formula.
- In `solve-ode` a prime after the function name is a derivative (`y'' + y = 0`); primes are
  read only in that verb. A solution is returned only after it is checked by substituting it
  back. An equation with no closed form found within the time limit is `math_error` ("no
  closed form found"), never a numeric curve.
- `minimize` covers up to 10 variables. Its method is left to the builder, with the
  constraint that it uses no random start and no random step.
- All of § 7 runs in the worker.

## 8. Data

### 8.1 Forms of `rows`

Every argument that takes rows (`rows`, `rows_a`, `rows_b`) accepts three forms:

| Form | Example |
|---|---|
| objects (today) | `[{"shop": "North", "sales": 120}]` |
| columns | `{"columns": ["shop", "sales"], "data": [["North", 120], ["South", 95.5]]}` |
| CSV text | `{"csv": "shop,sales\nNorth,120\n", "delimiter": ","}` |

- CSV follows RFC 4180: a header line is required, fields may be quoted, `delimiter` is one
  character (default `,`). Every cell is text and is read as a number by `locale` where a
  number is wanted, exactly as a string cell is today. A line with the wrong number of fields
  is `invalid_input` naming the line.
- A dotted field path works on the objects form only.
- Verbs that return rows take `rows_as`: `objects` (default) or `columns`.
- **CLI only:** `--rows-file PATH` reads `rows` from a file (`.json`, `.ndjson`, `.csv`, or
  `--rows-format`); `--rows-a-file` and `--rows-b-file` likewise. The MCP server gains no
  file access.

### 8.2 Row preparation (area C1)

| Verb | Input | Result |
|---|---|---|
| `derive` | `rows`, `define` (new field → expression over field names), optional `fields` (name → field path, for fields that are not plain names), optional `vars` | the rows with the new fields added. A row where a needed cell is missing or not numeric gets `null` in the fields that need it, counted in `skipped` |
| `filter` | `rows`, `where` (a condition), and/or `match` / `not_match` (field → a value or a list of values, compared as text) | the rows that pass, `kept`, `dropped`. A row whose `where` cell is not numeric does not pass and is counted in `skipped` |
| `sort` | `rows`, `by` (fields), `descending` (false, or one flag per field), `as` (`number` default, `text`, `date`), optional `limit` | the rows in order (a stable sort); with `limit`, the first N and `rows_total`. Cells that cannot be read as `as` sort last and are counted in `skipped` |
| `join` | `rows_a`, `rows_b`, `key_fields`, optional `key_fields_b`, `kind` (`inner` default, `left`, `outer`), `suffix_b` (`_b`) | the joined rows; `only_a` and `only_b` (counts, and the first 20 keys of each). A key repeated in `rows_b` is `invalid_input` |
| `crosstab` | `rows`, `row_field`, optional `column_field`, optional `value_field` + `func` (`count` default, `sum`, `mean`, `min`, `max`, `median`), `shares` (`none`, `row`, `column`, `total`) | one row per `row_field` value, one value per `column_field` value, row and column totals, shares when asked |
| `resample` | `rows`, `date_field`, `period` (`day`, `week`, `month`, `quarter`, `year`), `agg_fields`, optional `group_field`, `fill` (`none` default, `zero`, `previous`) | one row per period (`period`, `start`, `values`), and `gaps`: the periods with no row |

- A **condition** is the expression grammar plus the comparisons `< <= > >= = !=` and the
  words `and`, `or`, `not`, which are reserved only inside a condition. Names are field names.
  The same comparison grammar serves `solve` inequalities and `linear-program` constraints.
- Dates are ISO 8601 dates or date-times only (`2026-03-01`, `2026-03-01T14:30:00`); anything
  else in a date cell is skipped and counted. Weeks start on Monday (ISO).
- `aggregate` and `resample` gain the functions `std`, `var`, `distinct`, `first`, `last`, and
  `wmean` (with `weights_field`).
- The row-returning analysis verbs (`diff`, `rank`, `trend`, `reconcile`, and the new
  `rolling`, `control-chart`) gain `only`: `all` (default), `flagged`, `summary`; and `limit`,
  which returns the first N rows and states `rows_total` and `truncated: true`. This is the
  way past the roughly 20 000-row ceiling `max_output_chars` puts on them today.

### 8.3 Sequences

| Verb | Input | Result |
|---|---|---|
| `rolling` | `rows`, `metric_field`, `order_field` (a date or a number), `window` (rows, default 7), `measures`, optional `group_field`, `alpha` (for `ewma`), `lag` (1) | one point per row in order, with each measure |
| `control-chart` | `rows`, `metric_field`, `order_field`, `kind` (`individuals` default, `ewma`, `cusum`), optional `baseline` (the first N rows set the limits), `sigmas` (3) | centre line and limits; each point with its flags; a summary of the rules broken |

- `rolling` measures: `mean`, `sum`, `min`, `max`, `std`, `median`, `ewma`, `cumsum`,
  `difference` and `pct_change` (against the row `lag` back), and **`derivative`**: the change
  of the metric per unit of `order_field` (per day for dates), by central differences inside
  the series and one-sided differences at its ends.
- `control-chart` `individuals` estimates sigma from the mean moving range (÷ 1.128) and
  applies the four Western Electric rules; `ewma` and `cusum` take `alpha` (0.2) and `k`
  (0.5), `h` (5) in sigmas.

## 9. Streams

behemath stays stateless: the caller holds the state and hands it back.

| Verb | Input | Result |
|---|---|---|
| `accumulate` | `rows` (a batch, may be absent), optional `state` or `states`, and on the first call `fields`, optional `group_field`, `pairs` (`[["x", "y"]]`), `bin_edges` (field → edges) | `summary` and `state` |

- `summary`, per group and field: `count`, `sum`, `mean`, `variance`, `std`, `min`, `max`;
  per pair: covariance, Pearson correlation and the least-squares line; per binned field: the
  counts per bin and quantiles estimated from them (`exact: false`).
- `state` is a JSON document: a format version, the configuration, and per group the exact
  sums it needs (count, Σx, Σx², min, max, Σxy, bin counts) as rationals. A later call passes
  it back with the next batch. **Adding a batch gives exactly the result of one call over all
  rows**, for every measure except the bin-based quantiles.
- `states` (a list) merges summaries computed separately, in any order, with the same
  guarantee. Medians and exact quantiles are not offered: they cannot be merged exactly.
- A `state` is input like any other: its shape, version, configuration and size are checked.
  A configuration that differs from the call's, or an unknown version, is `invalid_input`. It
  is not signed; a caller who alters it gets a wrong summary, as with altered rows.
- At most 10 000 groups in a state; the state obeys `max_input_bytes` and `max_output_chars`.
- **CLI stream mode:** `behemath accumulate --stream` reads NDJSON rows from stdin in one
  pass, holds only the state, and prints one result document at end of input;
  `--emit-every N` also prints one line (the summary so far) every N rows. `max_rows` and
  `max_input_bytes` do not apply to the stream; the time limit applies to the work on each
  row batch, not to waiting for input. This is the one place a behemath process may run
  longer than `time_limit_s`. There is no stream mode over MCP.

## 10. Analysis (area C2)

### 10.1 Extended verbs

- `stats` gains `measures`, a list adding to today's fixed set: `variance`, `mode`, `range`,
  `cv`, `sem`, `skewness`, `kurtosis` (excess), `geometric_mean`, `harmonic_mean`; `percentiles`
  (a list of 0 to 100, by the base spec's interpolation rule); and `weights_field` (weighted
  mean, variance and std). Without them the result is unchanged.
- `correlate` gains `method: "kendall"`, a `p_value` (two-sided, `exact: false`), and `fields`
  (three or more): the result is then `matrix` with `kind` `correlation` (default) or
  `covariance`.
- `npv` and `irr` gain `dates` (ISO, one per flow) and `day_count` (`act/365` default,
  `act/360`, `30/360`): the rate is then annual, as a spreadsheet's XNPV and XIRR.
- `loan-schedule` gains `extra_payments` (period → amount) and `reduce` (`term` default,
  `payment`).

### 10.2 New verbs

| Verb | Input | Result |
|---|---|---|
| `histogram` | `rows`, `metric_field`, `bins` (10, equal width from min to max) or `edges` | per bin: `from`, `to`, `count`, `share_pct`, `cumulative_pct`; `outside` when edges leave values out. The last bin includes its upper edge |
| `regress` | `rows`, `y_field`, `x_fields` (1 to 10), `degree` (1; up to 6 with one x), `intercept` (true), optional `predict` (rows of x values), `level` (95), `residuals` (false) | coefficients with standard error, t and p-value; `r2`, `adjusted_r2`, the residual standard error, `n`; predictions with their interval, each `estimate: true` |
| `forecast` | `rows`, `metric_field`, `date_field`, `horizon`, optional `period`, `method` (`linear` default, `naive`, `seasonal_naive`, `moving_average`, `ses`, `holt`, `holt_winters`), `season`, `alpha`/`beta`/`gamma` | the forecast points (`estimate: true`), the parameters used, and the in-sample errors `mae`, `rmse`, `mape` |
| `distribution` | `name` (`normal`, `t`, `chi2`, `f`, `binomial`, `poisson`, `exponential`, `uniform`, `lognormal`), `params`, `function` (`pdf`, `cdf`, `sf`, `quantile`, `between`), `x` / `p` / `from` + `to` | the value, and the distribution's mean and variance |
| `hypothesis-test` | `kind`, the data (rows and fields, or summary figures `n`, `mean`, `std`, counts), `alternative` (`two_sided` default, `less`, `greater`), `alpha` (0.05) | the statistic, degrees of freedom, `p_value`, `reject` (boolean), an effect size and a confidence interval where one is defined |
| `confidence-interval` | `of` (`mean`, `proportion`, `difference`), rows and a field or summary figures, `level` (95) | the estimate, `lower`, `upper`, the margin and the method used |
| `sample-size` | `for` (`mean`, `proportion`, `two_means`, `two_proportions`), the margin or the effect and `power` (80), `level` (95), optional `population` | the size, rounded up, as a JSON integer, with the formula's inputs |

- `regress` solves the normal equations in rationals: with rational inputs the coefficients,
  `r2` and the predictions are **exact**; standard errors, t, p and intervals are not.
  Collinear or constant regressors are `math_error` naming the fields.
- `forecast`: when a smoothing parameter is not given it is fitted by minimising the
  in-sample squared error with a fixed, documented search, and the result gives the value
  used. `holt_winters` is additive and needs `season` and at least two full seasons. Rows are
  ordered by `date_field` as parsed dates.
- `hypothesis-test` kinds: `t_one_sample`, `t_two_sample` (Welch; `equal_var: true` pools),
  `t_paired`, `z_proportion`, `z_two_proportions`, `chi2_independence` (two fields),
  `chi2_goodness`, `anova_one_way`. Effect sizes: Cohen's d, Cramér's V, eta squared.
- Every p-value, quantile, interval and effect size is `exact: false`.
- **Small values (a change to base § 5.3).** A probability or density (`p_value`, and the
  `pdf`, `cdf`, `sf` and `between` values of `distribution`) that is not zero is never printed
  as zero: when rounding to `places` would give zero, it is written with 3 significant digits
  instead (`"0.00000000300"`), still without an exponent. Nothing else changes in § 5.3.
- **The time axis of `forecast`.** Rows are equally spaced observations, ordered by
  `date_field`. `linear` regresses on the row number, and `season` and `moving_average`'s
  `window` are counted in rows. With `period` (`day`, `week`, `month`, `quarter`, `year`) the
  dates must be consecutive periods with none missing or repeated (else `invalid_input`, with
  a hint to run `resample` first), and each forecast point carries the date of its period.
  Without `period`, spacing is not checked and forecast points carry `step` (1, 2, …) and no
  date.

### 10.3 Special functions

The distribution functions need the gamma, beta and error functions and their inverses. They
come from **mpmath** at 50 significant digits (it already ships with SymPy; it becomes a
direct dependency, `mpmath>=1.3,<2`, added to the umbrella's `suite/constraints.txt` first, as
CONVENTIONS § 12 requires). mpmath is imported only by a new `kernel/special` package, as SymPy
is imported only by `kernel/symbolic`; import-linter enforces both. Precision is set per call,
never globally. Importing mpmath costs about 35 ms (measured), so these verbs run in-process
and `calculate` still imports neither.

## 11. Finance and units

| Verb | Input | Result |
|---|---|---|
| `tvm` | exactly four of `present`, `future`, `payment`, `rate`, `periods`; `payment_at`, `convention` as `future-value` | the fifth. Covers a spreadsheet's PMT, NPER and RATE; a rate or a term found numerically is `exact: false` |
| `mirr` | `cashflows`, `finance_rate`, `reinvest_rate` | the modified internal rate of return in % |
| `payback` | `cashflows`, optional `rate` (discounted payback) | the period in which the cumulative flow turns non-negative, the fractional period by linear interpolation, the cumulative row per period; "never" is a result |
| `depreciation` | `cost`, `salvage`, `periods`, `method` (`straight_line`, `declining_balance` with `factor`, `sum_of_years`, `units` with `units_per_period`) | a row per period: charge, accumulated, book value; ends at exactly `salvage` |
| `bond` | `face`, `coupon_rate`, `periods`, `per_year` (2), and `yield` or `price` | the one not given, the Macaulay and modified duration and the convexity. Whole periods only: no settlement dates or accrued interest |
| `effective-rate` | `rate`, `per_year` or `continuous`, `direction` (`to_effective` default, `to_nominal`) | the converted rate in % |
| `margin` | any two of `cost`, `price`, `margin_pct`, `markup_pct` | the other two |

Units: `mph` and `kn`; data sizes (`bit`, `B`, decimal and binary prefixes); angles (`deg`,
`rad`); `ha`; energy `cal`, `Btu`, `MMBtu`, `toe`, `boe`; gas volumes `scf`, `Mcf`. `toe` and
`boe` are conventions, not physical constants: the table holds one stated definition each, and
a conversion through them adds a `note` naming it. The builder takes each factor from its
published definition and cites it in the unit table.

## 12. Catalogue after the change

33 new verbs and 11 extended ones; 67 operations in all. Pinned: `calculate`, `check`,
`aggregate`, `convert`, `health`, `chain`.

| Area | New | Extended |
|---|---|---|
| A arithmetic | | `calculate` |
| F flow | `chain`, `accumulate` | |
| C1 rows | `derive`, `filter`, `sort`, `join`, `crosstab`, `resample`, `rolling` | `aggregate`, `diff`, `rank`, `trend`, `reconcile` |
| C2 analysis | `histogram`, `regress`, `forecast`, `control-chart`, `distribution`, `hypothesis-test`, `confidence-interval`, `sample-size` | `stats`, `correlate` |
| D1 symbolic | `matrix`, `limit`, `taylor`, `summation`, `extrema`, `sensitivity`, `minimize`, `linear-program`, `solve-ode` | `solve`, `differentiate` |
| D2 finance | `tvm`, `mirr`, `payback`, `depreciation`, `bond`, `effective-rate`, `margin` | `npv`, `irr`, `loan-schedule` |
| D3 units | | the unit table |

Area B is unchanged: `check` keeps its function names and text readings (§ 5.1); `verify` with
`vars` uses the `calculate` grammar and so gains the new functions.

## 13. Limits and safety

- The base spec's rules hold: no `eval`, `exec`, `sympify` or `parse_expr`; the new grammar
  pieces (`!`, comparisons, `and`/`or`/`not`, primes, `°`) are added to behemath's own
  tokenizer and parser.
- New limits: `BEHEMATH_MAX_CHAIN_STEPS` 50; `BEHEMATH_MAX_MATRIX_CELLS` 900. Fixed: 36 cells
  for a symbolic matrix, 200 definitions, 10 regressors, 10 variables in `minimize`, 10 000
  groups in a state, Taylor order 30.
- **Time.** Today only worker operations are killed at the time limit. The new in-process
  verbs that can be slow on 50 000 rows (`regress`, `join`, `crosstab`, `resample`, `rolling`,
  `forecast`, `accumulate`) check the call's deadline between stages and return
  `limit_exceeded`; the builder may instead run any of them in the worker.
- **Exact arithmetic can grow.** Where exact rationals would exceed the existing cell size
  caps (`regress` on long decimals), the verb continues at 50 digits and reports
  `exact: false`; it does not fail and does not claim exactness.
- `health`'s self-test gains one fixed case per new area.

## 14. Delivery

One spec, nine waves, each its own plan and its own patch release. Each wave leaves the CLI
and the MCP server working, updates README (a test requires every verb there), the registry
entry, the CHANGELOG, and hands the skill change to `beheskills`.

| # | Wave | Contents |
|---|---|---|
| W1 | Grammar and formula sheet | § 5.1, § 5.2 |
| W2 | Chain | § 5.3, the forms of `rows` (§ 8.1) |
| W3 | Matrices and derivatives | § 6, § 7.1, `sensitivity` |
| W4 | Row preparation | § 8.2, § 8.3 `rolling` |
| W5 | Descriptive analysis | § 10.3 (special functions and the mpmath pin, needed for the p-values and intervals here), `stats`, `correlate`, `histogram`, `regress`, `forecast`, `control-chart` |
| W6 | Inference | `distribution`, `hypothesis-test`, `confidence-interval`, `sample-size` |
| W7 | Calculus and optimisation | `limit`, `taylor`, `summation`, `extrema`, `solve` changes, `minimize`, `linear-program`, `solve-ode` |
| W8 | Finance and units | § 11, the finance items of § 10.1 |
| W9 | Streams | § 9 |

The order follows what the owner named (chains, then matrices and derivatives) and what later
waves need (`chain` makes row preparation worth having; `matrix` gives the gradient and the
Jacobian their result type).

**Versions.** Wave 1 is `0.2.0`, by the owner's decision of 2026-12-19 (this spec first said `0.1.4`, and the wave 1 plan still does). Each later wave is a patch bump on it (`0.2.1` … `0.2.8`), by the owner's standing rule.
Adding operations would normally be a minor bump; this spec does not ask for one.

## 15. Acceptance

- A chain of `calculate "1/3"` then `calculate "a * 3"` with `a` referenced gives `"1"`,
  `exact: true`. The same two calls made separately with the copied text do not.
- `calculate` with the § 5.2 example returns the three named values and one trace.
- `calculate "sin(30°)"`, `"5!"`, `"log(8; 2)"`, `"gcd(12; 18)"`, `"1e3"` succeed; the last
  three and `5!` are exact.
- `matrix determinant [[1,2],[3,4]]` is `-2`, exact; its `inverse` is exact rationals;
  `inverse` of a singular matrix is `math_error`.
- `differentiate "x^2*y^3"` with `by: "x, y"` is `6*x*y^2`; with `form: "hessian"` a 2 × 2
  matrix; with `at: {x: 1, y: 2}` a value.
- `solve "x^2 - 4 > 0"` returns the two intervals.
- `regress` on rows lying exactly on `y = 2x + 1` returns `2` and `1`, exact, `r2` `1`.
- `accumulate` over two batches, and over two states merged, equals `accumulate` over all
  rows at once, document for document, on every exact measure.
- Every new verb has the base spec's tests: a normal case, each error code it can return, its
  trace, `ru` and `en` number forms; CLI = MCP parity over the whole catalogue still holds.
- No result of `forecast`, `regress` `predict`, `distribution` or `hypothesis-test` has
  `exact: true` on an estimated figure.
- Cold `behemath calculate "1+1" --json` still imports neither SymPy nor mpmath.
- `scripts/ci.sh` passes after every wave.

## 16. Left to the builder

- How a value keeps its precision between chain steps and through row cells (the requirement
  is § 5.3 "Precision" and the first acceptance line). Handlers return rendered text today, so
  something must carry the unrounded number beside it.
- Which SymPy routine backs each verb of § 6 and § 7, and whether `sympy>=1.13` has all of
  them (`lpmin`/`lpmax` exist in 1.14.0, the version installed); raising the floor needs the
  suite pin wave.
- The numeric method of `minimize` and the parameter search of `forecast`, within "no
  randomness".
- Field names of result documents beyond those fixed here; the trace vocabulary of new verbs.
- The area letters, module boundaries inside `kernel/`, and whether a slow table verb runs in
  the worker.
- The exact unit factors and aliases of § 11, each from its published definition.
- The CLI spelling of structured arguments (`steps`, `define`, matrices): by the existing
  rule they come through `--input`; any shorthand is optional.
