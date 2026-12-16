# Contributing to behemath

Thanks for helping. Bug reports, wrong results, inputs the parser refuses that it should read,
and fixes are all welcome. For anything larger than a fix, please open an issue first: behemath
follows a written design ([`docs/specs/2026-12-14-behemath-design.md`](docs/specs/2026-12-14-behemath-design.md)),
and new behaviour starts as a change to it.

Security problems go through [`SECURITY.md`](SECURITY.md), not the issue tracker. Everyone taking
part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Setup

Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```
git clone https://github.com/behemotion/behemath && cd behemath
uv sync                       # the CLI, the mcp extra and the dev tools
uv run behemath --help
```

`uv sync` installs beheaxi from the git tag `pyproject.toml` names. Never replace that with a
local path in `[tool.uv.sources]` in a commit.

## The checks a change must pass

CI runs one script on Linux with Python 3.12; run it before you open a pull request:

```
bash scripts/ci.sh
```

It runs, in order: `uv sync --locked`, `ruff format --check`, `ruff check`, `mypy` (strict, over
`src/behemath`), `lint-imports` (the architecture contracts below), `pytest` and
`beheaxi conformance behemath`. "CI passes" means it exits 0. Tests must not depend on
your git identity, and every wall-clock upper bound goes through `tests.timing.budget()`, which
scales it by `BEHEMATH_TEST_TIME_FACTOR` (default 1; CI sets 4).

`bash scripts/beherouter_smoke.sh` mounts `behemath-mcp` at a released beherouter. It needs
network access and is started by hand in CI (`workflow_dispatch`), so you need not run it unless
you change the MCP surface or `contrib/beherouter/registry.toml`.

## How the code is laid out

- `src/behemath/kernel/` is **pure** computation: no filesystem, subprocess, network, clock,
  randomness or pydantic. import-linter enforces it, and only `kernel/symbolic/` imports SymPy.
- `operations/` holds the handlers and result models, one area per module. `catalogue.py` lists
  every operation once; the CLI verbs and the MCP tools are both generated from it, so they
  cannot drift apart. A test keeps their names and arguments identical.
- Results are reproducible and say whether they are exact or numeric. Do not return a guessed or
  approximate answer as exact.
- Exit codes `0`–`9` belong to beheaxi; behemath's own codes are `10` and up.
- The version comes from package metadata; never hardcode it.
- README's operation tables come from the catalogue; `tests/test_gateway_contract.py` fails when
  a verb is missing from `README.md` or the registry pins drift from the catalogue.

## Style

- ruff, line length 100. mypy strict: type everything.
- One behaviour per test; name the test for the behaviour.
- Keep fixtures small and inline where you can.
- **Publishable, always.** behemath is Apache-2.0 and written for anyone. Do not add names, data
  or code specific to one organisation or client.

## Commits and pull requests

- Commit subjects follow [Conventional Commits](https://www.conventionalcommits.org/) in English:
  `fix(checker): …`, `feat(symbolic): …`, `docs: …`, `test(…): …`.
- Keep a pull request to one change, with tests, and say in the description what it fixes or adds
  and how you checked it.
- CI runs `scripts/ci.sh` on every pull request; a pull request needs it green and a
  maintainer's review.
- **How a pull request lands.** Maintainers do not press GitHub's merge button. They land an
  approved pull request through their own scripted landing, which re-runs the checks, may reword
  commit messages to the conventions above, merges into `main` with `--no-ff` and pushes; the pull
  request is then closed with a link to the merge commit. Your authorship of each commit is kept.
- Maintainers cut releases (`v*` tags; see [`CHANGELOG.md`](CHANGELOG.md)). Versions move by patch
  (`0.1.2` → `0.1.3`) unless the maintainers decide otherwise.

By contributing, you agree that your contribution is licensed under the Apache License 2.0, as
the rest of the project is ([`LICENSE`](LICENSE)).
