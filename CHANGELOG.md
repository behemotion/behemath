# Changelog

Each release's section is its GitHub Release's notes. The design is
`docs/specs/2026-12-14-behemath-design.md`.

## 0.2.3 — 2026-12-27

The first release on PyPI, and the move to beheaxi 0.3.x. No operation changes its result.

- **Install from PyPI:** `uv pip install "behemath[mcp]"` (or `pip install behemath`). beheaxi comes
  from PyPI with it; nothing is installed from a git tag any more. The wheel and the sdist are
  still attached to the GitHub Release.
- Built on beheaxi `>=0.3.1,<0.4` (was `>=0.2.3,<0.3`). A gateway that validates the manifest needs
  beherouter 0.2.13 or later: an older one refuses the manifest fields beheaxi 0.3.x emits.

## 0.2.2 — 2026-12-23

What 0.2.1 left open in `check`. Install as for 0.1.0 with `v0.2.2` and
`behemath-0.2.2-py3-none-any.whl`.

- `check` judges «number (calculation unit)»: one to four words after the last operand
  (`430 AZN (620 × 24 × 30 saat)`, `(… × 30 рабочих дней)`) no longer make it drop the passage.
- `check` lists «number (calculation and other text)» as unchecked, where it dropped it without a
  trace: `430 (620 × 24 × 30, без НДС)`, `430 (в том числе за год 620 × 24)`. An equation inside
  the parentheses is judged on its own, as before.
- In locale `az`, `min` is thousand with the endings `minə`, `mində`, `mindən`, `minin`, `minlik`
  and `mindir` too, in `check` and in the result given to `verify`. `446,4 mindən` was read as
  446.4 and called wrong.

## 0.2.1 — 2026-12-22

Percent arguments, the Azerbaijani `min`, passages `check` used to drop, and a `busy` error code.
Install as for 0.1.0 with `v0.2.1` and `behemath-0.2.1-py3-none-any.whl`.

- **Changed result:** an argument that is already in percent reads `"12%"` as 12 %, the same as
  `12`. It was silently read as 0.12 %, so `percent-apply` of 200 and `"12%"` gave 200.24 instead
  of 224. This covers `percent` of `percent-apply` and `rate` of `npv`, `future-value`,
  `present-value`, `simple-interest` and `loan-schedule`. `calculate` still reads `12%` as 0.12.
- **Changed reading in locale `az`:** `min` after a number is thousand in `check` and in the
  result given to `verify` (`620 × 24 × 30 = 446,4 min AZN` is right). A line that is wrong that
  way and right with `min` as minutes (`3 × 20 min = 60`) is unchecked. In the other locales `min`
  is still minutes.
- `check` no longer drops «number, unknown words, (calculation)» without a trace: with one to four
  words it does not know between the two (`430 zillion (620 × 24 × 30)`, `430 тыс. тенге (…)`), the
  passage is listed in `unchecked`, in every locale.
- **Changed error code:** a symbolic call that found no free worker within the time limit returns
  `busy` (exit code 14) instead of `limit_exceeded`: retry it unchanged. A client that matched
  `limit_exceeded` for this case must add `busy`.

## 0.2.0 — 2026-12-19

Wave 1 of the expansion (`docs/specs/2026-12-18-behemath-expansion.md`): one function table,
more functions, and a formula sheet. Install as for 0.1.0 with `v0.2.0` and
`behemath-0.2.0-py3-none-any.whl`.

- `calculate`, the seven symbolic verbs and `verify` with `vars` now read the same 32
  functions (not `round` in the symbolic verbs, and `gcd`/`lcm` take numbers only there);
  `check`, the text reading of `verify` and `calculate-units` do not. New to `calculate`:
  `trunc`, `sign`, `log` (natural, or `log(x; b)` for base `b`), `log2`, `root(x; n)`, `sin`,
  `cos`, `tan`, `asin`, `acos`, `atan`, `sinh`, `cosh`, `tanh`, `factorial`, `gcd`, `lcm`,
  `comb`, `perm`, `mod`, `sum`, `mean`, next to the ten it had. The trigonometric functions
  used to work in `simplify` and not in `calculate`. New to the symbolic verbs: `sum`, `mean`,
  `sign`, `trunc`, `mod`, `root`, `log2`, `gcd`, `lcm`, `factorial`, `comb`, `perm`, `n!` and
  `°`. In the symbolic verbs `30 deg` is read as `30*deg`; `30°` is 30 degrees. `perm(n; k)`
  with a symbolic `n` is refused above k = 100, `comb(n; k)` above k = 1000.
- `n!` is the factorial. `30°` is 30 degrees in radians; `calculate` and `verify` also read
  the word, `30 deg`.
- e-notation is a number: `1e3`, `2.5E-4`, in expressions, number arguments, `vars` and table
  cells. The exponent is at most 1000 either way: `1e1001` and `1e-1001` are refused
  ("exponent is too large"). The quantities in a `calculate-units` expression (`1e3 m`) and
  the `factors` of `convert` (`"8.5e-1 t/m3"`) do not read it yet.
- **Changed result in the table verbs:** a cell such as `"1e5"`, which 0.1.3 skipped as text
  ("not a number"), is now counted as a number, so a total can change: the cells `"1e5"` and
  `"2"` summed to 2 and now sum to 100002. A cell in e-notation beyond what a cell may hold
  (`"1e1000"`, or an exponent over 1000) is still skipped as "not a number".
- In `calculate`, trigonometric, logarithmic and exponential results carry 50 digits and are
  marked `exact: false`, except where the value is provably rational (`sin(0)`, `log(8; 2)`).
  An exact trigonometric argument is right to 50 digits (up to 10^1000). An inexact one
  (`pi`, `sqrt(2)`, `30°`) gives a result rounded to the decimal places the argument supports,
  and is refused when fewer than 50 are supported: `sin(pi)` is `≈ 0`, `sin(30°)` is `≈ 0.5`,
  `tan(90°)` is an error, `sin(sqrt(2) * 10^40)` is refused.
- `calculate` takes `define`: named formulas that may use each other, in any order. The
  result has `values` (one per name) and one trace; values pass between formulas unrounded.
  With no `expression` there is no `value`. It comes through `--input` on the CLI.
- **Changed reading in the symbolic verbs:** a number glued to `e` or `E` and an exponent with
  an optional sign is now a number: `1e3` (was `1*e3`), `1e+3` (was `e + 3`), `2e-3` (was
  `2*e - 3`), `2E-3` (was `2*E - 3`). `2e-3x` keeps its old reading (2·e − 3x) because a letter follows the
  digits; `2e-3 x` and `2e-3*x` are 0.002·x; `2e - 3` with spaces is unchanged. A symbol
  declared in `for`, `by` or `values` with that spelling wins, also inside `integrate` bounds.
  In the symbolic verbs `1e1001` used to be the symbol `e1001` (times 1) and is now refused
  ("exponent is too large").
- **Changed reading with `vars`:** a name given in `vars` (and a name in `define`) wins over
  a scale word in the capitalisation it was given in. `calculate` of `2 K + K` with
  `vars {"K": 3}` was 2003 in 0.1.3 (`2 K` read as 2 thousand, a silent wrong answer) and is
  now refused ("an operator is missing between `2` and `K`"; write `2 * K`), as `2 k` with
  `vars {"k": 3}` always was. The same holds for `Млн`, `MLN`, `Thousand` and the other
  scale words. Without such a name, `2 K` is still 2000.
- **Changed result:** before 0.2.0 the 50-digit value of an inexact result was rounded twice,
  which could make its last (50th) digit wrong. The 50-digit value is now rounded once, so
  results can differ in the last digit from 0.1.3. A value shown at fewer places is still
  rounded from the 50-digit value, so at `places` 48–49 its last shown digit can be off by
  one (`tan(-883/263)` at `places` 49).
- `calculate` and `verify` with `vars` now stop at the time limit (`BEHEMATH_TIME_LIMIT_S`,
  10 s): a calculation that runs longer returns `limit_exceeded` ("the calculation did not
  finish in time"; for `define`, with the name of the definition it stopped in) where 0.1.3
  ran to the end. A `factorial`, `comb` or `perm` over the digit limit is refused before it
  is computed. In `sum` and `mean` every partial sum obeys the digit limit, as in `a + b + c`.
- `solve` with the unknown inside `factorial`, `comb` or `perm` returns only whole,
  non-negative solutions (with a note) and refuses when the answer is not a finite list of
  explicit solutions; the other symbolic verbs use the continuous extension.
- Calls that were refused for an unknown function now succeed. `check` and the text reading of
  `verify` keep their ten function names and read prose as before. `verify` with `vars` now
  reads the new grammar (`sin`, `log(x; b)`, `!`, `°`, `deg`, `1e3`). Without `vars`, an
  expression the text reading does not take as a calculation falls to the `calculate`
  grammar, as before, and three forms 0.1.3 refused there are now read: a bare e-notation
  number (`verify --expression 1e3 --claimed 120` is `right: false`, correct 1000), a bare
  angle (`30°` and `30 deg` are 0.523599) and `sin(30 deg)` (0.5). What the text reading does
  take is unchanged: `5!` is 120, `30° + 1` is 31 and `2 * 30°` is 60, as in 0.1.3, and
  `sin(0)`, `sin(30°)` and `gcd(12; 18)` are still refused as unknown functions there.
- `calculate`'s MCP input schema no longer lists `expression` as required (`expression` or
  `define` is needed; the field descriptions say so). `deg` as a word is read by `calculate`
  and `verify`, not by the symbolic verbs. `health` has a seventh self-test row, `5! + log(8; 2) + sin(0)`.

## 0.1.3 — 2026-12-18

A fix for Typer 0.29.5, plus the Azerbaijani locale of 0.1.2 (below), which was tagged but
never released. Install as for 0.1.0 with `v0.1.3` and `behemath-0.1.3-py3-none-any.whl`.

- With Typer 0.29.5, which a fresh install of 0.1.0 or 0.1.1 now picks up, every CLI option that
  takes one value refused any value longer than one character as "given more than once"
  (`behemath calculate --expression "1 + 1"`). Typer 0.29.5 reads an option's type from the
  type hints instead of the signature. The hints now hold the types the CLI collects with, on
  every Typer version. The MCP server was not affected.

## 0.1.2 — 2026-12-18 (tagged, not released)

Azerbaijani (`az`) as a fourth locale next to `en`, `ru` and `kk`.

- `locale` (and `BEHEMATH_LOCALE`) accepts `az`. It writes and reads numbers as `ru` and `kk`
  do: `1 385,1`.
- `check` and `verify` write their corrections in Azerbaijani for `locale: az`
  (`5 + 3 = 8, 9 deyil.`), with `;` between the two numbers when a comma decimal would touch
  the separating comma, as in `kk`.
- `check` reads Azerbaijani texts in every locale: `milyon`, `milyard`, `mlrd`, `faiz`,
  `faiz bəndi`, `təxminən`, `təqribən`, `₼`, units such as `manat`, `saat`, `gün`, `dəq`,
  and the genitive `250 000-in 12 %-i` (12 % of 250 000).
- Not read: `min` as Azerbaijani "thousand". behemath reads `min` as minutes in every
  locale, so `320 min` is 320 minutes.
- Open: the Azerbaijani correction sentences are an agent's draft and still need a native
  speaker's reading.

## 0.1.1 — 2026-12-17

A patch of `check`, asked for by kmg-agents-core. Nothing else changes; install as for 0.1.0
with `v0.1.1` and `behemath-0.1.1-py3-none-any.whl`.

- Tonnes written «тн» and «тонн» (also «тонна», «тонны», «тонне», «тонну») are read like «т»,
  apart from the number or glued to a scale word: «540 тыс.тн (750 × 24 × 31)» is now found
  and wrong (558 тыс.), where 0.1.0 left it unchecked or did not find it.
- The parenthesized shape «R (name A + name B + …)» accepts an operand name before the first
  number, as the equals shape already did: «всего 606,8 тыс. т (АНПЗ 199,1 + ПКОП 203,3 + ПНХЗ
  214,4)» is now found and wrong (616,8 тыс.). A name is one or two words of two letters or
  more with no digits, so «ТС-1» or «АИ-92» is not one.

## 0.1.0 — 2026-12-16

The first release: the math and computation layer of the BEHEMOTION harness. 34 operations,
reachable from a command-line program and from an MCP server over stdio.

### Install

Download the assets from this GitHub Release
(`gh release download v0.1.0 -R behemotion/behemath`). beheaxi, behemath's CLI framework, is not
on PyPI: always install it from its git tag, never by name from an index. In a virtual
environment:

```
uv venv && source .venv/bin/activate
uv pip install "beheaxi @ git+https://github.com/behemotion/beheaxi@v0.2.3" behemath-0.1.0-py3-none-any.whl
```

Add the extra `"behemath-0.1.0-py3-none-any.whl[mcp]"` for the MCP server `behemath-mcp`.
Python 3.12 or newer. Verify a download with `sha256sum -c SHA256SUMS`.

### What it holds

- **Arithmetic (7):** `calculate`, `percent-of`, `percent-change`, `percent-apply`, `shares`,
  `round`, `format`. Exact rational arithmetic; a result that leaves the rationals is rounded and
  marked `exact: false`.
- **Checker (2):** `check` finds every calculation a text states, recomputes it and lists the
  wrong ones and the ones it could not judge; `verify` compares a claimed result with an
  expression within the claim's own written rounding.
- **Tables (8):** `aggregate`, `stats`, `diff`, `rank`, `anomalies`, `trend`, `correlate`,
  `reconcile`.
- **Symbolic (7):** `solve`, `simplify`, `expand`, `factor`, `differentiate`, `integrate`,
  `substitute`, computed exactly with SymPy in a worker process.
- **Finance (7):** `npv`, `irr`, `loan-schedule`, `future-value`, `present-value`, `cagr`,
  `simple-interest`. `future-value` and `present-value` take `convention` (`plain`, the default,
  or `cashflow`, a spreadsheet's FV/PV signs) and `payment_at` (`end`, the default, or `begin`).
- **Units (2):** `convert` and `calculate-units`, exact; any other three-letter capital code is
  a currency whose rate you supply.
- **Health (1):** `health`, the version, library versions and a self-test.
- **Surfaces:** the `behemath` CLI (beheaxi profile, `--json` on every verb, `--input FILE|-` for
  structured arguments, repeatable list options) and the MCP server `behemath-mcp` (FastMCP over
  stdio, one read-only tool `behemath_<verb>` per operation). The same arguments give the same
  document on both. Locales `en`, `ru`, `kk`.
- **Limits:** every call has time, memory, input-size, row, digit, exponent, nesting-depth and
  output limits, set by defaults, a TOML config file or `BEHEMATH_*` variables; symbolic
  operations run in a worker process with its own time and memory limit, and a call that cannot
  finish returns `limit_exceeded`. Exit codes 0 to 9 are beheaxi's; 10 `check`/`verify` found a
  wrong calculation, 11 `invalid_input`, 12 `math_error`, 13 `limit_exceeded`.
- **Gateway:** `contrib/beherouter/registry.toml`, an entry for beherouter's `mcp-stdio` plugin
  that starts `behemath-mcp`, probes with `behemath_health` and pins five tools (`calculate`,
  `check`, `aggregate`, `convert`, `health`); the other 29 are reached through the gateway's
  search. Proved against beherouter v0.2.8 by `scripts/beherouter_smoke.sh`.

### Known limits

See "Known limits" in the README. beherouter v0.2.8's `serve` hangs on calls to an `mcp-stdio`
surface; test a call at a live gateway before relying on the mount.
