#!/usr/bin/env bash
# Builds the packages that a release publishes, each into OUT/PACKAGE, and checks that they
# have the version VERSION, install together, and run. It publishes nothing.
#
#   scripts/build-packages.sh VERSION OUT
set -euo pipefail
version=$1
mkdir -p "$2"
out=$(cd "$2" && pwd)
cd "$(dirname "$0")/.."

scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

wheels=()
for package in vard vard-react vard-tables vard-webui; do
	# --no-sources: the build reads the metadata that PyPI gets, without the workspace.
	uv build --quiet --no-sources --package "$package" --out-dir "$out/$package"
	stem=${package//-/_}-$version
	for file in "$stem-py3-none-any.whl" "$stem.tar.gz"; do
		if [[ ! -f $out/$package/$file ]]; then
			echo "$package does not have the version $version: no $file in $out/$package" >&2
			exit 1
		fi
	done
	wheels+=("$out/$package/$stem-py3-none-any.whl")
done

# A plugin that names another version of vard fails to install here.
uv venv --quiet --python 3.13 "$scratch/venv"
uv pip install --quiet --python "$scratch/venv/bin/python" "${wheels[@]}"
"$scratch/venv/bin/vard" check examples/shop/ui.vard
echo "built the packages of $version in $out"
