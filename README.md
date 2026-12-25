# In Situ TeX

**Edit a scientific paper directly on the typeset page.** Click a word to
revise it, double-click an equation to edit its LaTeX, or open the source
alongside the page. Both views edit the same ordinary `.tex` files.

![In Situ TeX showing an editable title, paragraphs and a numbered equation in the sample manuscript](docs/in-situ-tex.png)

In Situ TeX is an experimental macOS word processor. It runs locally in its
own window using AppKit, WebKit and a TeX engine. No account is required.

> **Use trusted files and keep a backup.** TeX can execute code. Compilation
> runs with your local permissions. Keep the editor service on loopback and
> review your saved source before replacing an original manuscript.

## Try it

1. Open the built-in sample. Click inside a paragraph and type, or drag to
   select a phrase. **View → Highlight Editable Text** shows the mapped areas.
2. Press **⌥⌘L** to open the source. Move the caret or select text in either
   view to locate it in the other.
3. Double-click the numbered equation to see its source and a live preview.
   Use **Insert** for equations, figures, tables, cross-references and citations.
4. Choose **Edit → Styles** to format a title, heading or paragraph.
   **Edit → Reference Library** edits existing BibTeX entries.
5. **⌘S** saves a copy as a LaTeX file or a ZIP containing the project.
   **⇧⌘E** exports a PDF. Save before quitting. Reopening the last trusted
   file does not recover unsaved work.

For an existing project, open the main `.tex` file and choose its folder
when prompted. Use a single folder with simple filenames. The importer
supports linked `.tex`, `.bib`, `.bst`, PDF, PNG and JPEG files.

## Build on an Apple Silicon Mac

The current release is a **source build**. Install Apple's command line
developer tools, Homebrew, Python 3.10 or newer and a full MacTeX installation
with XeLaTeX, BibTeX and `xdvipdfmx`. The native dependencies follow
[TeXpresso's Mac build instructions](https://github.com/let-def/texpresso/blob/e8df7709077b2f86f6e16e6c86ceefb86de06f8d/INSTALL.md).

```sh
brew install pkg-config mupdf-tools sdl2 icu4c freetype harfbuzz graphite2 fontconfig libpng
git clone https://github.com/tmartine68/InSituTeX.git
cd InSituTeX
export PATH="/Library/TeX/texbin:/opt/homebrew/bin:$PATH"
python3 -m venv .venv
.venv/bin/python -m pip install -r latex-word-prototype/requirements.txt

git clone https://github.com/let-def/texpresso.git upstream/texpresso
mkdir -p upstream/texpresso/build/cache
bash experiments/incremental/build.sh
bash experiments/incremental/browser-build.sh
bash experiments/incremental/checkpoint-build.sh
bash macos/build.sh
open ".local/In Situ TeX.app"
```

The build scripts extract TeXpresso revision `e8df770` into disposable
directories under `.local` before applying the patches. Keep the checkout,
virtual environment and compiled engines in place. The app can be copied to
the Desktop. Rebuild it if the checkout moves. It starts or reuses a local
service on `127.0.0.1:8768` and loads the current editor from the checkout.

## How it works and current limits

- The [Mac app](macos/) provides native windows, menus and file dialogs.
  The [editor and engine adapters](experiments/incremental/) map clicks on
  typeset pages to source positions and apply localized edits.
- Single-file editing uses a modified TeXpresso engine. Multi-file editing
  checks its incremental output against a clean XeLaTeX rendering before
  reusing compiler state. Some changes require a full build.
- The current limits are 20 pages for a single file and 60 pages in project
  mode. Unusual macros, generated text and complex layouts may require
  source editing. Verify the final PDF with your usual LaTeX toolchain.
- The [original PageTeX prototype](latex-word-prototype/) and
  [research notes](FINDINGS.md) document the earlier feasibility work.
  Existing PageTeX style commands remain readable.

## Acknowledgments and inspiration

[BaKoMa TeX Word](https://ctan.org/pkg/bakoma) inspired the central idea
behind In Situ TeX. Authors should be able to edit a typeset page directly
and keep their manuscript in ordinary LaTeX files.

- **[TeXpresso](https://github.com/let-def/texpresso)** by Frédéric Bour
  powers incremental typesetting in In Situ TeX. Its engine includes
  XeTeX code from [Tectonic](https://github.com/tectonic-typesetting/tectonic).
  Our patches extend [SyncTeX](https://github.com/jlaurens/synctex)
  to trace individual characters on the page back to the source.
- **[SwiftLaTeX](https://github.com/SwiftLaTeX/SwiftLaTeX)** showed how a
  click on typeset text could locate the original file, line and column.
  Its [historical SVG viewer](https://github.com/SwiftLaTeX/SwiftLaTeX/blob/6b3dcdce70c154155985e9c7d209cb7b997f716b/editor/src/client/dviviewer.tsx#L392-L414)
  inspired our independent implementation of character mapping.
- **[Texpile](https://github.com/texpile/texpile)** influenced how we
  preserve source during visual edits. Changing a sentence should leave
  surrounding LaTeX commands, comments and spacing intact.

We also thank the teams behind [MuPDF](https://mupdf.com/) and
[PyMuPDF](https://github.com/pymupdf/PyMuPDF), which we use to render
pages and locate text in PDFs.

## Tests

Run these from the repository root after building. The Mac test uses
synthetic files and a separate preferences domain. The browser tests
require Node.js 20 or newer, Google Chrome and the running editor service.

```sh
bash macos/build.sh --smoke
".local/smoke/In Situ TeX Tests.app/Contents/MacOS/In Situ TeX"
".local/smoke/In Situ TeX Tests.app/Contents/MacOS/In Situ TeX" --verify-relaunch
npm ci --ignore-scripts
node --test experiments/incremental/bib-fields.cjs
node experiments/incremental/startup.cjs
node experiments/incremental/browser.cjs
node experiments/incremental/project.cjs
```

The full Python tests also compare rendered pages with an unmodified
TeXpresso engine instrumented for testing. Prepare that reference first.

```sh
(cd upstream/texpresso && make config && make -j6 all)
bash experiments/instrument.sh
.venv/bin/python -m unittest discover -s experiments/incremental -v
```

## Licensing

No project-wide license has been selected for the original code. See
[third-party notices](THIRD_PARTY.md) for the patches and dependencies.
