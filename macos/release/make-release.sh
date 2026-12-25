#!/bin/bash
# Only --notarize submits a disk image to Apple. No mode publishes to GitHub.
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(uname -m)" = arm64
if [[ "$#" == 1 && "$1" == --notarize ]]; then
    fingerprint=$(python3 macos/release/signing.py preflight)
    test -n "$fingerprint"
    set -- --identity "$fingerprint"
elif [[ "$#" != 0 ]]; then
    echo "Usage: bash macos/release/make-release.sh [--notarize]" >&2
    exit 2
fi
export COPYFILE_DISABLE=1
mkdir -p .local
work=$(mktemp -d "$PWD/.local/distribution.XXXXXX")
inputs="$work/inputs"
artifacts="$work/downloads"
app="$work/image/In Situ TeX.app"
echo "Staging in $work"
mkdir -p "$inputs" "$artifacts"
python3 macos/release/inputs.py "$inputs"
python3 macos/release/library-source.py "$work/libraries"
bash macos/release/engine-source.sh "$inputs/InSituTeX-Engine-Source.tar.gz"
bash macos/release/python-runtime.sh "$inputs" "$work/python"
bash macos/release/engines.sh "$inputs" "$work/engines"
bash macos/build.sh --release "$app"
python3 macos/release/bundle.py "$app" "$inputs" "$work/python" "$work/engines" "$work/libraries" "$@"
bash macos/release/disk-image.sh "$work/image" "$artifacts" "$@"
bash macos/release/source-assets.sh "$inputs" "$work/libraries" "$artifacts"
echo "Downloads are in $artifacts"
