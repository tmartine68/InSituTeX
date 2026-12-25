#!/bin/bash
# Optional online check. Run after bash macos/build.sh --smoke.
set -euo pipefail
cd "$(dirname "$0")/.."
app="$PWD/.local/smoke/In Situ TeX Tests.app/Contents/MacOS/In Situ TeX"
work=$(mktemp -d "$PWD/.local/package-test.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
export HOME="$work/home" TEXMFVAR="$work/var" TEXMFCONFIG="$work/config" TMPDIR="$work/tmp"
export TEXMFHOME="$HOME/texmf" TEXMFCACHE="$work/cache"
mkdir -p "$HOME" "$TEXMFVAR" "$TEXMFCONFIG" "$TMPDIR" "$TEXMFCACHE"
cd "$work"
# Make just the document class visible to the initial package probe.
mkdir "$HOME/base"
ln -s "$(kpsewhich article.cls)" "$HOME/base/article.cls"
TEXINPUTS="$TEXMFHOME/tex//:$HOME/base" "$app" --test-package-install
cat > table.tex <<'TEX'
\documentclass{article}
\usepackage{supertabular,multirow,todonotes}
\begin{document}
\begin{supertabular}{ll}\multirow{2}{*}{Data} & One \\ & Two\end{supertabular}
\todo[inline]{Check the table.}
\end{document}
TEX
TEXINPUTS="$TEXMFHOME/tex//:" xelatex -no-shell-escape -halt-on-error -recorder -interaction=batchmode table.tex
for package in supertabular multirow todonotes; do
    grep -m 1 -F "INPUT $TEXMFHOME/tex/latex/$package/$package.sty" table.fls
done
test -s table.pdf
