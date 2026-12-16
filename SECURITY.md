# Security policy

## Supported versions

Only the latest release ([GitHub Releases](https://github.com/behemotion/behemath/releases)) gets
security fixes. Fixes land on `main` and ship in the next patch release.

## Reporting a vulnerability

**Please do not open a public issue.** Report it privately through GitHub:
**Security → Report a vulnerability** on this repository (a private security advisory). Include:

- the behemath version (`behemath health --json`) and how it was installed;
- the surface involved (the `behemath` CLI or `behemath-mcp` over stdio) and the operation;
- the input that reproduces it (the smallest expression, text or table), and what an attacker
  gains.

We will acknowledge the report, agree on a fix and a disclosure date with you, and credit you in
the advisory unless you prefer otherwise.

## What behemath is, and is not

behemath is a library and two command-line programs that run on the machine of whoever invokes
them. It has **no network listener**: `behemath-mcp` speaks MCP over stdio only, opens no socket
and no file, and has no token or authentication of its own (whoever can start the process can
call it). It keeps no state. The CLI reads a file only when you pass `--input FILE` or a config
file path (`BEHEMATH_CONFIG`), and writes nothing.

## What is in scope

- **Evaluation of untrusted input.** Expressions, texts and tables are parsed by behemath's own
  grammar and evaluator; nothing is passed to Python's `eval` or `exec`, and the symbolic
  operations read their input through the same parser before SymPy sees it. Any input that runs
  code, reads a file or reaches the network is in scope.
- **Limits.** Every call has limits on the length and nesting depth of an expression, the size of
  a text, a table and an input document, exponents, digits, rows and output (`README.md`,
  "Limits and configuration"). Symbolic operations run in a separate worker process with a time
  limit and a memory limit (an address-space limit where the platform enforces it, plus a
  watchdog); a call that cannot finish returns `limit_exceeded`, and the worker is replaced. Input
  that makes a call exceed its time or memory limit, outlive its worker, or leave a process behind
  is in scope.
- **Exactness.** A result that claims `exact: true` while it is not exact, or a checker verdict
  that is wrong with no `unjudged` or `exact: false` mark, is a correctness bug; report it as an
  issue unless it can be exploited.
- **Logs.** The MCP server writes one JSON line per call to stderr (time, tool, duration, `ok`,
  error code); it must never contain an argument value. A leak of one is in scope.

Out of scope: problems that need an attacker who can already edit your environment variables,
your config file or the installed package; denial of service by running many calls in parallel
within the per-call limits; and vulnerabilities in dependencies (SymPy, FastMCP, beheaxi) with
no behemath-specific impact (report those upstream; Dependabot tracks them here).
