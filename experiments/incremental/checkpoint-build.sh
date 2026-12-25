#!/bin/bash
# Separate target and format cache, leaving the single-file engine alone.
set -euo pipefail
cd "$(dirname "$0")/../.."
root=$PWD
mkdir -p .local
target=$(mktemp -d "$root/.local/pt-project.XXXXXX")
git -C upstream/texpresso archive e8df7709077b2f86f6e16e6c86ceefb86de06f8d | tar -x -C "$target"
(
  cd "$target"
  patch -p1 -F 0 < "$root/experiments/incremental/checkpoint.patch"
  cp "$root/experiments/incremental/checkpoint.h" src/engine/main/
  make config
  make common
  make -j6 texpresso-xetex
  # Generate the shared format before launching parallel workers.
  mkdir cache
  printf '%s\n' '\documentclass{article}\begin{document}Check.\end{document}' > smoke.tex
  XDG_CACHE_HOME="$target/cache" build/texpresso-xetex -texlive smoke.tex > smoke.log.txt 2>&1
  test -s smoke.xdv && test -s smoke.synctex
)
if test -e .local/project-txp; then
  mv .local/project-txp "$target.previous"
fi
mv "$target" .local/project-txp
