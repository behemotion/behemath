#!/usr/bin/env bash
# Install smoke for a release: scripts/release_smoke.sh DIST_DIR
# DIST_DIR holds one wheel and one sdist. Each is installed with the mcp extra into a fresh venv
# beside beheaxi from the git tag pyproject.toml names, then used outside any git work tree.
# Run from the repository root. PYTHON picks the venvs' interpreter. BEHEMATH_* settings of the
# caller are dropped, so the installed package runs on its defaults.
set -euo pipefail
for name in $(compgen -e | grep '^BEHEMATH_' || true); do unset "$name"; done

dist=$(cd "${1:?usage: scripts/release_smoke.sh DIST_DIR}" && pwd)
root=$(pwd)
python=${PYTHON:-3.12}
shopt -s nullglob
wheels=("$dist"/behemath-*.whl)
sdists=("$dist"/behemath-*.tar.gz)
shopt -u nullglob
[ "${#wheels[@]}" -eq 1 ] && [ "${#sdists[@]}" -eq 1 ] || {
    echo "smoke: $dist must hold exactly one wheel and one sdist" >&2
    exit 1
}
py=(uv run --quiet python)
expected=$("${py[@]}" -c 'from importlib.metadata import version; print(version("behemath"))')
beheaxi=$("${py[@]}" -c 'import tomllib; s = tomllib.load(open("pyproject.toml", "rb"))["tool"]["uv"]["sources"]["beheaxi"]; print("beheaxi @ git+" + s["git"] + "@" + s["tag"])')
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() {
    echo "smoke: $artifact: $1" >&2
    exit 1
}

# the two artifacts hold the licence files and no operator docs
artifact=artifacts
"${py[@]}" -m zipfile -l "${wheels[0]}" | grep -q 'licenses/LICENSE' || fail "the wheel has no LICENSE"
"${py[@]}" -m zipfile -l "${wheels[0]}" | grep -q 'licenses/NOTICE' || fail "the wheel has no NOTICE"
tar -tzf "${sdists[0]}" >"$work/sdist.txt"
grep -q '/LICENSE$' "$work/sdist.txt" && grep -q '/NOTICE$' "$work/sdist.txt" ||
    fail "the sdist has no LICENSE or NOTICE"
if grep -E '/(AGENTS|CLAUDE|CONNECTIONS|HANDOFF|HARNESS-DIVERGENCES)\.md$|/docs/handoffs/|/\.claude/|/\.plan-work/' "$work/sdist.txt"; then
    fail "the sdist holds operator docs"
fi

for path in "${wheels[0]}" "${sdists[0]}"; do
    artifact=$(basename "$path")
    version=${artifact#behemath-}
    version=${version%%-py3*}
    version=${version%.tar.gz}
    [ "$version" = "$expected" ] || fail "is $version, the checkout is $expected"
    venv="$work/venv-${artifact}"
    here="$work/outside-${artifact}"
    uv venv --quiet --python "$python" "$venv"
    uv pip install --quiet --python "$venv/bin/python" "$beheaxi" "$path[mcp]" ||
        fail "does not install"
    bin="$venv/bin"

    mkdir -p "$here"
    if git -C "$here" rev-parse --git-dir >/dev/null 2>&1; then
        fail "$here is inside a git work tree"
    fi
    cd "$here"

    "$bin/behemath" health --json >health.json || fail "health"
    "$bin/python" -c '
import json, sys
d = json.load(open("health.json"))
sys.exit(0 if d["ok"] and d["healthy"] and d["version"] == sys.argv[1] else 1)
' "$version" || fail "health is not ok, or names another version"
    "$bin/behemath" calculate --expression "620 × 24 × 30" --json >calc.json || fail "calculate"
    grep -q '"value": "446400"' calc.json || fail "calculate does not give 446400"
    "$bin/behemath" solve --equations "x^2 - 5x + 6 = 0" --json >solve.json || fail "solve"
    grep -q '"ok": true' solve.json || fail "solve is not ok"
    # the server builds and lists its tools over stdio (FastMCP from the mcp extra)
    "$bin/python" - "$bin/behemath-mcp" >tools.txt <<'PY' || fail "behemath-mcp does not list its tools"
import asyncio
import sys

from fastmcp import Client
from fastmcp.client.transports import StdioTransport


async def main() -> None:
    async with Client(StdioTransport(command=sys.argv[1], args=[])) as client:
        print("\n".join(sorted(tool.name for tool in await client.list_tools())))


asyncio.run(main())
PY
    [ "$(wc -l <tools.txt | tr -d ' ')" = 34 ] || fail "behemath-mcp does not list 34 tools"
    grep -qx behemath_calculate tools.txt && grep -qx behemath_solve tools.txt ||
        fail "behemath-mcp lists no behemath_calculate or behemath_solve"
    cd "$root"
    echo "smoke: $artifact ok"
done
