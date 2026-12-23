#!/usr/bin/env bash
# Quick checks for a pull request. Run from anywhere:
#
#   nix shell nixpkgs#postgresql nixpkgs#tree-sitter -c scripts/check.sh
#
# It runs ruff, the formatter check, pyright, and the unit tests, of the compiler and of each
# plugin in plugins/. The unit tests run all the scenarios of the example contract, of the
# lowering probe, and of the shop example's events, and the rule scenarios of the shop's
# interface, read states from a temporary Postgres cluster with `vard snapshot`, and run
# `vard check` on every example of the documents in docs/. The script also runs `vard check`
# on every contract and on every application model file, those of the plugins included. It runs
# editors/check.sh, the checks of the tree-sitter grammar and the Zed extension, and the test
# of the npm package in packages/vard, which runs an application in a browser.
# Mutation runs are not part of it; AGENTS.md says when to run them.
#
# A step's output is printed only when the step fails.
set -uo pipefail
cd "$(dirname "$0")/.."

# Without Postgres the unit tests skip the runs that need it and still pass.
# editors/check.sh needs tree-sitter, and node to generate the parser. npm installs the
# TypeScript compiler that the tests of plugins/react run with node.
for tool in initdb pg_ctl tree-sitter node npm; do
	if ! command -v "$tool" >/dev/null 2>&1; then
		echo "$tool is not on PATH; run: nix shell nixpkgs#postgresql nixpkgs#tree-sitter -c scripts/check.sh" >&2
		exit 1
	fi
done

log=$(mktemp)
trap 'rm -f "$log"' EXIT
failed=()

step() {
	local name=$1
	shift
	if "$@" >"$log" 2>&1; then
		echo "ok    $name"
	else
		echo "FAIL  $name"
		sed 's/^/      /' "$log"
		failed+=("$name")
	fi
}

# The unit tests pass only when nothing was skipped. Each plugin has tests of its own.
unit_tests() {
	local tests
	for tests in tests plugins/*/tests; do
		uv run python -m unittest discover -s "$tests" || return 1
	done
	if grep -q "skipped=" "$log"; then
		echo "some tests were skipped"
		return 1
	fi
}

# Every contract.
contracts=(
	examples/release-gate/SKILL.md
	tests/scenarios/lowering.md
	tests/scenarios/engines.md
)

step "ruff check" uv run ruff check src tests editors/test plugins
step "ruff format" uv run ruff format --check src tests editors/test plugins
step "pyright" uv run pyright src tests editors/test plugins
# The TypeScript compiler and the types that the tests of plugins/react compile the generated
# code against, as the lock file pins them. A first run needs the network.
step "npm ci plugins/react/tests/typescript" npm ci --prefix plugins/react/tests/typescript
step "unit tests" unit_tests
for f in "${contracts[@]}"; do
	step "vard check $f" uv run vard check "$f"
done
for f in examples/shop/*.vard plugins/*/src/*/*.vard plugins/*/tests/example/*.vard plugins/*/tests/*/example/*.vard tests/fixtures/crm/specs/*.vard tests/fixtures/sites/specs/*.vard tests/fixtures/terms/*.vard tests/scenarios/*.vard; do
	step "vard check $f" uv run vard check "$f"
done
step "editors/check.sh" editors/check.sh
# The npm package vard performs the cases of a running application in a browser. A first run
# downloads the packages and the browser that the lock file pins.
step "npm ci packages/vard" npm ci --ignore-scripts --prefix packages/vard
step "playwright install" packages/vard/node_modules/.bin/playwright install --only-shell chromium
step "npm test packages/vard" npm test --prefix packages/vard

if ((${#failed[@]})); then
	echo "${#failed[@]} failed: ${failed[*]}"
	exit 1
fi
echo "All checks passed."
