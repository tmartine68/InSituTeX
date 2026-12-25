# Engineering feasibility: Phase 1

## 1. SwiftLaTeX history — high-value discovery

Repository cloned with history: https://github.com/SwiftLaTeX/SwiftLaTeX, HEAD `87dfb950eb9c8e9dcd4ee2a3ac97fbbbacfc618a` (2024-06-18). The master tree contains pdfTeX/XeTeX and DVI/PDF WebAssembly compiler components. Commit `bf534ed` (2022-02-16, “remove editor”) removed the frontend. Its parent `6b3dcdce70c154155985e9c7d209cb7b997f716b` contains `editor/src/client/dviviewer.tsx`, `editor/src/client/pdfviewer.tsx` and native engines. The `deprecated` and `deprecated_v2` branches remain accessible; `deprecated_v2` tip `4647a696e18c2f9eea74587e1bf953a63246f333` has `engine`, `exporter`, `viewer`, `web`, `texlive` directories.

Most relevant code in the parent commit is `editor/src/client/dviviewer.tsx`: `_clickEventHandler` reads file ID, line, column and command from SVG `tspan` attributes and posts a source cursor message; `showCursor` locates a source-mapped span; `appendCharacter`/`deleteCharacter` optimistically adjust the SVG and column offsets, replaying changes after a compile. This is almost precisely the system we need to investigate, not just a conventional PDF viewer. `pdfviewer.tsx` has much of its WYSIWYG editing logic commented out; the DVI/SVG path is the better target. The original package manifest is based on an old Expo/React/Monaco project; do not blindly port the old whole IDE. We have not built this historical branch or established that the old engine/exporter and frontend can be assembled unchanged. Inspect `dvipdfm.wasm/dpx-spc_html.c`, old engine's source-map emission, and existing DVI converter next. License: current repository AGPL-3.0; verify each historical component's license before reuse (the editor package manifest itself says MIT).

Research paper: Elliott Wen and Gerald Weber, *SwiftLaTeX: Exploring Web-based True WYSIWYG Editing for Digital Publishing* (2018), https://doi.org/10.1145/3209280.3209522.

## 3. TeXpresso build/benchmark

Cloned https://github.com/let-def/texpresso at `e8df770` (MIT). `EDITOR-PROTOCOL.md` describes an async process protocol over stdin/stdout, including virtual file system, `change` byte deltas, `change-lines`, `-json` mode, and synchronization; `src/frontend/driver.c` drives frontend and incremental state. `src/engine` contains modified XeTeX implementation. There is a custom SyncTeX extension and the frontend's `editor_synctex` accepts a column; however the original source's column packing comment is only a proposal, not proof of precise glyph-level column metadata. Need verify accuracy empirically.

Attempted `make texpresso` and `make -j4 texpresso-xetex`. The former fails at `mupdf/fitz.h`; the latter at `unicode/utypes.h`, and pkg-config reports absent freetype2, harfbuzz, graphite2, fontconfig, libpng, ICU. No root/package installation privileges here. Therefore no TeXpresso timing was obtained. On the M4 Mac, first try the upstream instructions (`brew install mupdf-tools SDL2`, plus requisite development libraries), then run `make all` and use `-json` protocol to measure elapsed time from sending a controlled `change` through the next complete rendered-page update. Measure initial compile separately, warm edits at beginning/middle/end, exact output correctness and errors. Keep the same source/engine configuration for a fair comparison.

A full-recompile baseline was actually measured on the prototype: median 396.4 ms compile / 423.6 ms total (1 page), median 390.4 ms compile / 626.3 ms total (5 pages), five trials each. The larger document is synthetic, not a typical research manuscript; the glyph alignment only mapped 2274–2284 characters. See JSONL raw measurements. This environment's TeX Live files existed but the format and font-map database were missing; built a local pdfLaTeX format with `pdftex -ini -etex -jobname=pdflatex -progname=pdflatex pdflatex.ini` and concatenated CM maps for the sample fonts; no source changes needed for normal TeX Live installations.

## 4. Texpile source-preserving implementation

Cloned https://github.com/texpile/texpile at `223e893ea5b02f3e4aeaa830c7fcd48fa3badc2f`; package version 2.2.0. AGPL-3.0. Main points of interest:

- `apps/texpile-editor/src/lib/workspace/latexRoundtrip.ts`: splits preamble/body/postamble, parses body to ProseMirror tree in max-fidelity mode and retains source maps and original block origins. Preserves unsupported material as raw/inline LaTeX; preamble and postamble are retained unless explicitly modified via title fields.
- `apps/texpile-editor/src/lib/editor/visual/sourceSpans.ts`: distinguishes exact source text from substitution spans such as accents/ligatures and collapsed wrapping. Tracks document positions against source offsets, including per-character provenance records.
- `apps/texpile-editor/src/lib/languages/latex/serializer/latexSerializer.ts`: uses verbatim substitution and per-block memoization; retains original pieces where possible rather than regenerating untouched portions. Tests exist under `tests/unit/lib/workspace/latexRoundtrip.test.ts`, `visualRoundtripFuzz.test.ts`, and serializer stress tests.

This is useful for structured visual operations (formatting, tables, equation insertion), but maps ProseMirror visual nodes to source, not actual TeX-rendered page glyphs. We should borrow its concepts or integrate under license after separating interfaces. We inspected the source but did not install dependencies or run upstream tests.

## 5. Prototype

Independent Python + browser interface. A click on a glyph box of the real pdfLaTeX page specifies a source offset via unique text matching, and subsequent edits splice that source region. This deliberately avoids changing the source elsewhere; it is not intended as a general source mapping algorithm. Compilation runs without shell escape, then a PNG is rendered using PyMuPDF. Source mode, undo/redo, and downloads are implemented. Backend tests pass; browser launch is blocked by a missing Chromium executable, so browser behavior is not yet fully tested. See README for limitations and launch instructions.

## Recommendation

Build the next iteration around historical SwiftLaTeX's source-tagged SVG output, not heuristic PDF extraction. Attempt to recover the engine-to-SVG tagging pipeline and check its behavior on repeated text, math, macros, ligatures, hyphenation and multiple files. Use TeXpresso to investigate incremental compilation as a separate backend; do not assume its existing source sync provides compatible source tags. For structured operations adopt source-safe transforms inspired by Texpile. Use a revisioned document store with transactional source edits, source ranges and optimistic UI; authoritative LaTeX remains ordinary source. Preserve unsupported spans without guessing. Set milestones based on proof of precise mapping and measured latency, rather than features alone. No external contact made (as requested).
