# In Situ TeX

**Edit a scientific paper directly on the typeset page.** Click a word to
revise it, double-click an equation to edit its LaTeX, or open the source
alongside the page. Both views edit the same ordinary `.tex` files.

![In Situ TeX showing the Comment and Line spacing controls above the typeset sample manuscript](docs/in-situ-tex.png)

In Situ TeX is an experimental macOS word processor. It runs locally in its
own window using AppKit, WebKit and a TeX engine. No account is required.

> **Use trusted files and keep a backup.** TeX can execute code. Compilation
> runs with your local permissions. Keep the editor service on loopback and
> review your saved source before replacing an original manuscript.

## Download for Mac

[**Download In Situ TeX 1.7.2 for Apple Silicon**](https://github.com/tmartine68/InSituTeX/releases/download/v1.7.2/InSituTeX-1.7.2-macOS-arm64.dmg)
· [All releases and source downloads](https://github.com/tmartine68/InSituTeX/releases)

1. Use an Apple Silicon Mac with macOS 26 or later and a full
   [MacTeX installation](https://tug.org/mactex/).
2. Open the downloaded disk image and drag **In Situ TeX** into **Applications**.
3. Eject the image and open **In Situ TeX** from Applications. The app
   includes the editor, its Python runtime and its incremental TeX engines.
   You can use it without Homebrew, Xcode or a copy of this repository.

The 1.7.2 app and disk image are signed with Developer ID and notarized by
Apple. macOS may still ask you to confirm the first launch of a downloaded
app. The release includes SHA-256 checksums and corresponding source.

## Try it

1. Open the built-in sample. Click inside a paragraph and type, or drag to
   select a phrase. **View → Highlight Editable Text** shows the mapped areas.
2. Press **⌥⌘L** to open the source. Move the caret or select text in either
   view to locate it in the other.
3. Double-click the numbered equation to see its source and a live preview.
   Use **Insert** for equations, figures, tables, cross-references and citations.
4. Choose **Edit → Styles** to format a title, heading or paragraph.
   **Edit → Reference Library** edits existing BibTeX entries.
5. Select a phrase and click **Comment**. Double-click the typeset note to
   edit or delete it. Visible notes appear in exported PDFs.
6. Choose **View → Line Spacing → Double**, then open the LaTeX source to
   see the spacing command in the main file. **⌘Z** undoes the change.
7. **⌘S** saves a copy as a LaTeX file or a ZIP containing the project.
   **⇧⌘E** exports a PDF. Save before quitting. Reopening the last trusted
   file does not recover unsaved work.

For an existing project, open the main `.tex` file and choose its folder
when prompted. Use a single folder with simple filenames. The importer
supports linked `.tex`, `.bib`, `.bst`, PDF, PNG and JPEG files.

## Find or change the typesetting tools

Click the gear in the Mac menu bar or the editor toolbar, or choose
**In Situ TeX → Settings…** (**⌘,**). Leave the fields blank for automatic
detection. The gray text shows the paths the app found.

- **TeX tools folder** looks first in `/Library/TeX/texbin`, then in standard
  command folders, the app's search path and installed TeX Live versions.
  Choose the folder containing the programs.
- **Python executable** defaults to the bundled Python in the Mac download
  and to `.venv/bin/python` in a development build.
  An alternative interpreter must have Python 3.10 or newer and PyMuPDF.
- **In Situ TeX folder** uses the bundled editor by default in the Mac
  download. Developers can select a source checkout with built engines.
  This is separate from the folder containing your manuscript.

Choose only trusted locations. Settings always checks **supertabular**,
**multirow** and **todonotes**, even if the open document uses none of them.
Each appears once, marked *Always checked*. If any are missing, Settings
includes them in **Install Missing Packages…** for your approval.

**Recheck** also verifies the tools and checks up to 64 class, package
and bibliography style filenames in the open
document, including its included sources and unsaved source edits.
Settings also looks for missing files in the current compiler error.
It checks the sample dependencies if it finds no filenames.

**Apply** saves the paths on this Mac and retypesets the open document.
If the paths changed, the app restarts its own local service. Let active
typesetting finish first. Choose **Use Automatic Paths** and **Apply** to
restore automatic detection. Settings also opens when a missing required
tool prevents startup.

### Install missing LaTeX packages

1. Open **Settings** and choose **Recheck**. This check runs locally.
2. If a `.sty`, `.cls` or `.bst` file is missing, click **Install Missing
   Packages…** to look it up in the online catalog for your TeX Live release.
3. Review the package names, the files each provides and the destination.
   For example, `pgf` provides `tikz.sty`. Uncheck any packages you want to
   skip, then choose **Install**. **Cancel** leaves the packages unchanged.
4. Settings checks the files again. Choose **Apply** to retry typesetting.
   A new error can reveal another dependency.

The app runs the selected TeX Live Manager (`tlmgr`) in user mode. It uses
your personal TeX folder (`TEXMFHOME`, usually `~/Library/texmf` on MacTeX).
Other TeX applications can see these packages. Changing paths or closing
Settings leaves installed packages in place. No administrator password is
needed. Your manuscript stays on your Mac.

Downloads require internet access and a TeX Live setup that can verify the
catalog with GnuPG. Older releases use a matching TeX Live archive. If a
valid archive signature has an expired key, Settings warns you before
installation. Cancel if you prefer to update TeX Live first. Files with no
unique match are skipped. Check your project for custom files, or use TeX
Live Utility for packages that require a system installation.

## Build on an Apple Silicon Mac

To build from source, install Apple's command line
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
the Desktop. If the checkout moves, choose its new location in Settings.
The app starts or reuses a local
service on `127.0.0.1:8768` and loads the current editor from the checkout.

## How it works and current limits

### Line spacing

Choose **Single**, **1.5 lines** or **Double** in the toolbar, or use
**View → Line Spacing** on the Mac. This edits the main LaTeX file, even
when the cursor is in an included chapter. Save the document or project
ZIP to keep the setting. The page, exported PDF and external XeLaTeX
compilation all use the same source.

For example, choosing Double in a new document adds these two lines
before `\begin{document}` in the main file.

```latex
\usepackage{setspace}
\doublespacing
```

The control reads standard global presets from the source, including
when you reopen a file or apply a manual edit. **Default** removes the
active preset and keeps the package available for other uses. **Undo**
reverses the entire change, including any package insertion. Custom
spacing, local environments and shared setup files stay intact. For
ambiguous settings, edit the LaTeX directly. If `setspace` is missing,
you can install it in Settings.

### Comments

Select body text or place the cursor in a paragraph. Choose
**Insert → Comment…** or click **Comment** in the toolbar. A selection
stays intact and the note follows it. Preview the note in the margin, or choose
inline placement for narrow margins. Double-click a typeset note to edit
it or choose **Delete comment**. Undo restores a deleted note.

Comments use standard LaTeX `\todo{…}` and `\todo[inline]{…}`. The first
insertion adds `\usepackage{todonotes}` to the main file if needed. Notes
appear in PDF exports. Hidden or ambiguous notes and custom macros may
require source editing.

### Editing and typesetting

- The [Mac app](macos/) provides native windows, menus and file dialogs.
  The [editor and engine adapters](experiments/incremental/) map clicks on
  typeset pages to source positions and apply localized edits.
- Single-file editing uses a modified TeXpresso engine. Multi-file editing
  checks its incremental output against a clean XeLaTeX rendering before
  reusing compiler state. Some changes require a full build.
- In Situ TeX supports up to **100 typeset pages** for single-file and
  multi-file documents. Unusual macros, generated text
  and complex layouts may require source editing. Verify the final PDF
  with your usual LaTeX toolchain.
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
synthetic files, a separate preferences domain and port 18768. The browser tests
require Node.js 20 or newer, Google Chrome and the running editor service.

```sh
bash macos/build.sh --smoke
node --test macos/desktop-packages.test.cjs
".local/smoke/In Situ TeX Tests.app/Contents/MacOS/In Situ TeX" --test-recovery
".local/smoke/In Situ TeX Tests.app/Contents/MacOS/In Situ TeX" --verify-relaunch
npm ci --ignore-scripts
node --test experiments/incremental/bib-fields.cjs
node experiments/incremental/startup.cjs
node experiments/incremental/browser.cjs
node experiments/incremental/project.cjs
```

The Mac interface tests simulate installations offline. For an optional
online test after building the smoke app, run `bash macos/test-package-install.sh`.
It installs the three standard packages in a temporary TeX folder under
`.local`, checks that XeLaTeX used those copies for a table and a to-do
note, and removes the test folder afterward.

The full Python tests also compare rendered pages with an unmodified
TeXpresso engine instrumented for testing. Prepare that reference first.

```sh
(cd upstream/texpresso && make config && make -j6 all)
bash experiments/instrument.sh
.venv/bin/python -m unittest discover -s experiments/incremental -v
```

## Licensing

In Situ TeX is free software under the [GNU Affero General Public License,
version 3](LICENSE) and comes without warranty. See the
[third-party notices](THIRD_PARTY.md) and [release build instructions](macos/release/README.md).
The Mac app also provides **Help → Source Code and License**.
