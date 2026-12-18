# Changelog

Each release's section is its GitHub Release's notes. The design is
`docs/specs/2026-12-14-behemath-design.md`.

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
