# PageTeX — feasibility prototype 0.1

This is a proof of concept for a native-LaTeX word processor, not a production editor or a BaKoMa clone. The authoritative document is an ordinary UTF-8 `.tex` string. The page image is the output of real pdfLaTeX, never an HTML approximation of the manuscript. The prototype is independently implemented; it does not yet integrate the upstream source reviewed in FINDINGS.md.

## Try it on a Mac

Prerequisites: a working MacTeX or BasicTeX installation (`pdflatex` on PATH; if needed add `/Library/TeX/texbin`), Python 3.10+ and the standard article, geometry and amsmath packages. No cloud service or account is involved.

```sh
cd latex-word-prototype
export PATH="/Library/TeX/texbin:$PATH"
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python server.py
```

Visit http://127.0.0.1:8765 in a browser. A sample manuscript is loaded automatically. Click within ordinary prose and type; Backspace/Delete, left/right arrows, Undo and Redo operate on the source. The page is recompiled after a short typing pause. A LaTeX source panel lets you apply unrestricted source edits. Open a trusted single-file `.tex` document or download the edited `.tex` and the latest successfully compiled PDF. Save manually before refreshing the browser. A compile error retains the last good page. Click on supported prose, not the equation; generated and unmapped content is not editable in the visual mode.

The demo stores edits in the browser tab only, and uses temporary compilation directories. This server is for trusted local source only: disabling shell escape is not a security sandbox. Do not expose it to a network or compile untrusted projects.

## Tests / performance

```sh
python -m unittest -v
python benchmark.py
```

`test-results.txt` and `benchmark-results.jsonl` record actual runs on a Linux environment with a manually repaired TeX format/font-map configuration. On normal MacTeX no repair should be required. The benchmark includes actual compilation, text/glyph mapping, PDF rasterization and encoding in total latency; it excludes browser transfer and drawing. Five warm trials per document, no incremental compilation. `browser-test.cjs` is a browser integration test script (optional Node installation, `npm install playwright` and `npx playwright install chromium`; server first). It could not launch Chromium in the development environment, so the interactive browser workflow has not been verified end to end. JavaScript syntax and backend tests were checked. `demo-render.pdf` is the genuine output of the sample.

## Known limitations

- The mapping is a deliberately conservative experiment: it aligns unique plain source lines with extracted glyph text, ignoring whitespace. It is not a real provenance map; identical generated strings or unusual TeX syntax may still misidentify content. Only simple ASCII prose is supported, and hyphenated/ambiguous lines can be unmapped. It is unsuitable for editing important manuscripts without inspecting diffs.
- No graphical equation or table editing, selections, clipboard paste, rich formatting, multi-file project support, bibliography passes, full Unicode, persistent autosave, true incremental compile, or support for arbitrary custom class layouts in this release. Source edits can still compile standard supported TeX constructs.
- Cursor positions are approximate around ligatures, whitespace and line wraps. Re-rendering is debounced, not Word-level instant reflow. Do not treat this as a polished editor.
- No direct reuse of SwiftLaTeX/TeXpresso/Texpile code yet. See the findings for the recommended next integration and licensing considerations.
