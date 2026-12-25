#!/bin/bash
set -eu
mkdir -p .local
git -C upstream/SwiftLaTeX archive f9e86b386759772c0c50ac4dd518a8b4aa09425c public/bin/swiftlatex.js public/bin/swiftlatex.wasm webassembly LICENSE | tar -x -C .local
node experiments/swift.cjs --format
