#!/usr/bin/env bash
# beherouter mount smoke (spec 8.4): scripts/beherouter_smoke.sh
# A released beherouter, in a venv of its own (it caps fastmcp below 4; behemath's MCP extra needs
# 4), mounts this checkout's behemath-mcp through contrib/beherouter/registry.toml as it stands,
# runs `beherouter serve` on a free loopback port, lists the tools through the gateway, calls
# `calculate`, `solve` and a failing `1 / 0`, stops the gateway and checks that no behemath-mcp
# or behemath.worker process is left behind. Needs beherouter 0.2.13 or later (it validates the manifest of beheaxi 0.3.x); before 0.2.10,
# `serve` did not answer calls to an `mcp-stdio` surface.
# Run from the repository root after `uv sync`. BEHEROUTER is the pip requirement to install
# (default: the tag below; its dependencies are held to scripts/beherouter-constraints.txt);
# PYTHON the beherouter venv's interpreter version.
# Exit codes: 0 pass, 1 an assertion failed, 77 skipped (beherouter could not be installed:
# no network or no access to the repository).
set -euo pipefail
for name in $(compgen -e | grep '^BEHEMATH_\|^BEHEROUTER_' || true); do unset "$name"; done

beherouter=${BEHEROUTER:-"beherouter @ git+https://github.com/behemotion/beherouter@v0.2.13"}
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
serve_pid=
cleanup() {
    [ -z "$serve_pid" ] || kill "$serve_pid" 2>/dev/null || true
    rm -rf "$work"
}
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

port=$("$work/router/bin/python" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
"$router" serve --host 127.0.0.1 --port "$port" >"$work/serve.log" 2>&1 &
serve_pid=$!
up=
for _ in $(seq 1 120); do
    kill -0 "$serve_pid" 2>/dev/null || break
    if "$work/router/bin/python" -c 'import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=2)' \
        "http://127.0.0.1:$port/healthz" 2>/dev/null; then
        up=1
        break
    fi
    sleep 0.5
done
[ -n "$up" ] || {
    tail -20 "$work/serve.log" >&2
    fail "beherouter serve did not come up on 127.0.0.1:$port"
}

"$work/router/bin/python" "$root/scripts/beherouter_smoke_driver.py" "$registry" "$port" \
    2>"$work/driver.err" || {
    grep -v 'standalone SSE writer\|^ \|^Traceback\|^anyio\.' "$work/driver.err" >&2 || true
    tail -20 "$work/serve.log" >&2
    fail "the calls through the gateway failed"
}

kill "$serve_pid"
wait "$serve_pid" 2>/dev/null || true
serve_pid=

# nothing may outlive the run; a stdio child needs a moment to see its stdin close
for _ in $(seq 1 40); do
    left=$(comm -13 <(printf '%s\n' "$before") <(leftovers) || true)
    [ -z "$left" ] && break
    sleep 0.25
done
[ -z "$left" ] || fail "processes left behind: $(echo "$left" | tr '\n' ' ')"

echo "smoke: PASS (registry-lint, attach + probe, serve, calculate, solve, ok:false, clean shutdown)"
