#!/usr/bin/env bash
# Checks of the tree-sitter grammar and the Zed extension. scripts/check.sh runs it.
# It needs tree-sitter, node, npm, uv, and a C compiler on PATH.
#
# 1. The committed grammar.json and node-types.json are generated from grammar.js.
#    parser.c is not compared: its text depends on the tree-sitter version.
# 2. The grammar's corpus tests pass with the committed parser.
# 3. Every tracked .vard file and every ```contract and ```vard fence in a tracked
#    Markdown file parses without an error.
# 4. Every query of the Zed extension compiles against the grammar.
# 5. The highlight query gives the words of editors/test/highlights.vard the captures
#    that the file states, and Zed's limit of matches in progress drops no capture of
#    that file, of a tracked .vard file, or of a fence.
# 6. The VS Code extension gives each word of editors/test/highlights.vard the stated
#    capture and the token of that capture, and nests inner tokens in outer ones.
# 7. The npm package, packed and installed in an empty project, runs the example of its
#    README.
# 8. The grammar at the commit that editors/zed/extension.toml names is the grammar
#    in the working tree, because Zed builds the grammar from that commit.
set -euo pipefail
cd "$(dirname "$0")/.."

grammar=editors/tree-sitter-vard
queries=editors/zed/languages/vard
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

mkdir "$scratch/generate"
cp "$grammar/grammar.js" "$grammar/tree-sitter.json" "$scratch/generate/"
(cd "$scratch/generate" && tree-sitter generate >/dev/null)
for f in grammar.json node-types.json; do
	if ! cmp -s "$scratch/generate/src/$f" "$grammar/src/$f"; then
		echo "$grammar/src/$f is not generated from grammar.js; run tree-sitter generate in $grammar" >&2
		exit 1
	fi
done

# --rebuild: tree-sitter caches built parsers by name, not by path or content.
(cd "$grammar" && tree-sitter test --rebuild)

# Each fence goes to a file of its own, so that an error names its source.
mkdir "$scratch/fences"
git ls-files -z '*.md' | xargs -0 python3 -I -c '
import pathlib, re, sys
out = pathlib.Path(sys.argv[1])
for name in sys.argv[2:]:
    text = pathlib.Path(name).read_text()
    fences = re.finditer(r"^```(?:contract|vard)\n(.*?)^```", text, re.S | re.M)
    for i, fence in enumerate(fences):
        flat = name.replace("/", "__")
        (out / f"{flat}__{i}.vard").write_text(fence.group(1))
' "$scratch/fences"
sources=()
while IFS= read -r f; do sources+=("$f"); done < <(git ls-files '*.vard')
sources+=("$scratch"/fences/*.vard)
tree-sitter parse --quiet --grammar-path "$grammar" "${sources[@]}"
echo "parsed ${#sources[@]} sources without errors"

for q in "$queries"/*.scm; do
	tree-sitter query --grammar-path "$grammar" "$q" "${sources[0]}" >/dev/null
done
echo "compiled the queries in $queries"

tree-sitter build -o "$scratch/vard.so" "$grammar" >/dev/null
uv run --quiet python editors/test/highlights.py "$scratch/vard.so" "$queries/highlights.scm" editors/test/highlights.vard "${sources[@]}"

# --ignore-scripts: the test needs web-tree-sitter alone, and no install script runs.
(cd editors/vscode && npm ci --ignore-scripts --no-audit --no-fund --silent && npm test --silent)
(cd editors/npm && npm ci --ignore-scripts --no-audit --no-fund --silent && npm test --silent)

rev=$(sed -n 's/^rev = "\(.*\)"$/\1/p' editors/zed/extension.toml)
if ! git diff --quiet "$rev" -- "$grammar"; then
	echo "editors/zed/extension.toml names $rev, whose grammar differs from $grammar; commit the grammar and set rev to that commit" >&2
	exit 1
fi
echo "extension.toml names the current grammar"
