#!/usr/bin/env bash
# beherouter mount smoke (spec 8.4): scripts/beherouter_smoke.sh
# A released beherouter, in a venv of its own (it caps fastmcp below 4; behemath's MCP extra needs
# 4), mounts this checkout's behemath-mcp through contrib/beherouter/registry.toml as it stands,
# lists the tools through the gateway, calls `calculate`, `solve` and a failing `1 / 0`, shuts
# down and checks that no gateway, behemath-mcp or behemath.worker process is left behind.
# Run from the repository root after `uv sync`. BEHEROUTER is the pip requirement to install
# (default: the tag below; its dependencies are held to scripts/beherouter-constraints.txt);
# PYTHON the beherouter venv's interpreter version.
# Exit codes: 0 pass, 1 an assertion failed, 77 skipped (beherouter could not be installed:
# no network or no access to the repository).
set -euo pipefail
for name in $(compgen -e | grep '^BEHEMATH_\|^BEHEROUTER_' || true); do unset "$name"; done

beherouter=${BEHEROUTER:-"beherouter @ git+https://github.com/behemotion/beherouter@v0.2.8"}
python=${PYTHON:-3.12}
root=$(pwd)
registry="$root/contrib/beherouter/registry.toml"
[ -f "$registry" ] || {
    echo "smoke: run from the repository root ($registry is missing)" >&2
    exit 1
}
bin=$(uv run --quiet python -c 'import sys; print(sys.prefix)')/bin
[ -x "$bin/behemath-mcp" ] || {
    echo "smoke: $bin has no behemath-mcp; run uv sync first" >&2
    exit 1
}
work=$(mktemp -d)
cleanup() { rm -rf "$work"; }
trap cleanup EXIT

fail() {
    echo "smoke: beherouter: $1" >&2
    [ ! -f "$work/out.json" ] || cat "$work/out.json" >&2
    exit 1
}

# the pids of the processes the smoke must not leave behind, as a sorted list
leftovers() {
    { pgrep -f 'behemath-mcp' || true; pgrep -f 'behemath\.worker' || true
      pgrep -f 'beherouter_smoke_driver' || true; } | sort -u
}
before=$(leftovers)

uv venv --quiet --python "$python" "$work/router"
if ! uv pip install --quiet --python "$work/router/bin/python" \
    --constraint "$root/scripts/beherouter-constraints.txt" "$beherouter" 2>"$work/install.log"; then
    echo "smoke: SKIPPED: could not install beherouter ($beherouter): no network or no access to" >&2
    echo "smoke: the repository? Nothing was proven. uv said:" >&2
    cat "$work/install.log" >&2
    exit 77
fi
router="$work/router/bin/beherouter"
expected=$(uv run --quiet python -c 'from behemath.catalogue import OPERATIONS; print(len(OPERATIONS))')

export PATH="$bin:$PATH" BEHEROUTER_REGISTRY="$registry"
BEHEROUTER_GATEWAY_TOKEN=$("$work/router/bin/python" -c 'import secrets; print(secrets.token_urlsafe(24))')
export BEHEROUTER_GATEWAY_TOKEN

"$router" --json registry-lint --path "$registry" >"$work/out.json" || fail "registry-lint"
[ "$("$work/router/bin/python" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["ok"] and d["surfaces"] == ["behemath"])' "$work/out.json")" = True ] ||
    fail "registry-lint does not name exactly the behemath surface"

"$router" --json health --deep >"$work/out.json" || fail "health --deep"
[ "$("$work/router/bin/python" -c '
import json, sys
b = json.load(open(sys.argv[1]))["backends"][0]
print((b["name"], b["attach"], b["catalogue"], b["probe"], b["advertised"]) == ("behemath", "ok", "ok", "ok", int(sys.argv[2])))
' "$work/out.json" "$expected")" = True ] ||
    fail "behemath does not attach, list its $expected tools and answer behemath_health"
echo "smoke: attached; $expected tools advertised; probe behemath_health ok"

"$work/router/bin/python" "$root/scripts/beherouter_smoke_driver.py" "$registry" \
    2>"$work/driver.err" || {
    grep -v 'standalone SSE writer\|^ \|^Traceback\|^anyio\.' "$work/driver.err" >&2 || true
    fail "the calls through the gateway failed"
}

# nothing may outlive the run; a stdio child needs a moment to see its stdin close
for _ in $(seq 1 40); do
    left=$(comm -13 <(printf '%s\n' "$before") <(leftovers) || true)
    [ -z "$left" ] && break
    sleep 0.25
done
[ -z "$left" ] || fail "processes left behind: $(echo "$left" | tr '\n' ' ')"

echo "smoke: PASS (registry-lint, attach + probe, calculate, solve, ok:false, clean shutdown)"
