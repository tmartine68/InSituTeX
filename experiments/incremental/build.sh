#!/bin/bash
# Build only the disposable target. Never patch the reference checkout.
set -euo pipefail
cd "$(dirname "$0")/../.."
root=$PWD
rev=e8df7709077b2f86f6e16e6c86ceefb86de06f8d
mkdir -p .local
target=$(mktemp -d "$root/.local/txp-build.XXXXXX")
git -C upstream/texpresso archive "$rev" | tar -x -C "$target"
(
  cd "$target"
  patch -p1 -F 0 < "$root/experiments/incremental/texpresso.patch"
  patch -p1 -F 0 < "$root/experiments/incremental/headings.patch"
  patch -p1 -F 0 < "$root/experiments/incremental/author.patch"
  make config
  make -j6 all
)
if test -e .local/tagged-txp; then
  mv .local/tagged-txp "$target.previous"
fi
mv "$target" .local/tagged-txp
