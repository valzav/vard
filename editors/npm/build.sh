#!/usr/bin/env bash
# Fills the package from the grammar, the highlight query of the Zed extension, and the
# repository's license. It needs tree-sitter on PATH.
set -euo pipefail
cd "$(dirname "$0")"

grammar=../tree-sitter-vard
mkdir -p queries src/tree_sitter
cp "$grammar/grammar.js" ../../LICENSE .
cp "$grammar"/src/*.{c,json} src/
cp "$grammar"/src/tree_sitter/*.h src/tree_sitter/
cp ../zed/languages/vard/highlights.scm queries/
# The query lies inside the package.
sed 's#"\.\./zed/languages/vard/#"queries/#' "$grammar/tree-sitter.json" >tree-sitter.json
tree-sitter build --wasm -o tree-sitter-vard.wasm "$grammar"
