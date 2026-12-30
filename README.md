# In Situ TeX

[![Mac installer downloads](https://raw.githubusercontent.com/tmartine68/InSituTeX/download-stats/mac-downloads.svg)](https://github.com/tmartine68/InSituTeX/releases)

**Edit a scientific paper directly on the typeset page.** Click a word to
revise it, double-click an equation to edit its LaTeX, or open the source
alongside the page. Both views edit the same ordinary `.tex` files.

![In Situ TeX with Find, Comment, line spacing and Page Width above the typeset sample](docs/in-situ-tex.png)

In Situ TeX is an experimental macOS word processor. It runs locally in its
own window using AppKit, WebKit and a TeX engine. Editing local files needs
no account. Overleaf projects also use ordinary files you can open in Finder.
The app checks for changes before saving or syncing.

**New in 1.9.11** — Hover over a citation to read its bibliography entry,
or over an equation, figure, or table reference to see the typeset result.
The preview uses the printed page and keeps your place in the manuscript.

> **Use trusted files and keep a backup.** TeX can execute code. Compilation
> runs with your local permissions. Keep the editor service on loopback and
> review your saved source before replacing an original manuscript.

## Download for Mac

[**Download In Situ TeX 1.9.11 for Apple Silicon**](https://github.com/tmartine68/InSituTeX/releases/download/v1.9.11/InSituTeX-1.9.11-macOS-arm64.dmg)
· [Latest release notes](https://github.com/tmartine68/InSituTeX/releases/latest)
· [All releases and source downloads](https://github.com/tmartine68/InSituTeX/releases)

1. Use an Apple Silicon Mac with macOS 26 or later and a full
   [MacTeX installation](https://tug.org/mactex/).
2. If upgrading from 1.9.4 or earlier, save your work and quit the old app.
   Open the downloaded disk image and drag **In Situ TeX** into **Applications**.
3. Eject the image and open **In Situ TeX** from Applications. The app
   includes the editor, its Python runtime and its incremental TeX engines.
   Local editing works without Homebrew, Xcode or a copy of this repository.
   Optional Overleaf sync requires Git from Apple's Command Line Tools or Xcode.

The 1.9.11 app and disk image are signed with Developer ID and notarized by
Apple. macOS may still ask you to confirm the first launch of a downloaded
app. The release includes SHA-256 checksums and corresponding source.

### App updates

Starting with the signed Mac app in 1.9.5, In Situ TeX checks GitHub for a
new stable release once a day while the editor is active. Choose **In Situ
TeX → Check for Updates…** to check immediately, even for a version you
skipped. To turn off scheduled checks, uncheck **Check GitHub for In Situ
TeX updates daily** in **Settings** and click **Apply**.

The check uses the project's public release address. It sends no
manuscript data or Overleaf credentials. Automatic checks fail quietly
when you're offline.
When an update is available, you can read the release notes, choose
**Remind Me Later**, skip that version or choose **Download Update**.

The app checks the download, developer signature and Apple notarization.
Choose **Quit and Install** or **Keep Working** to install when you next
quit. The usual save prompts still apply. Use **Manage Update** in the
app menu to cancel a pending installation. Reopen In Situ TeX to use the
new version. The old app stays in
`~/Library/Application Support/In Situ TeX/Previous Versions/`.
If the app is on a read-only disk or a different volume from that folder,
install the signed disk image manually.

## Help and feedback

Use the Mac **Help** menu or follow these links. You can read public posts
without signing in. You need a GitHub account to post.

- [Report a bug](https://github.com/tmartine68/InSituTeX/issues/new?template=bug_report.yml)
  or [check known issues](https://github.com/tmartine68/InSituTeX/issues).
- [Suggest a feature](https://github.com/tmartine68/InSituTeX/issues/new?template=feature_request.yml)
  and describe what would make writing easier.
- [Ask a question](https://github.com/tmartine68/InSituTeX/discussions/categories/q-a)
  or [discuss an idea](https://github.com/tmartine68/InSituTeX/discussions/categories/ideas).

The app opens GitHub in your browser without attaching files or diagnostics.
**Posts are public.** Use a short, invented example. Leave out unpublished
work, access tokens and private project links.

The badge counts Mac disk image downloads across stable GitHub releases,
including upgrades and repeat downloads. It refreshes every six hours
and when a release is published. The app sends no usage data for this count.

## Try it

1. Open the built-in sample. Click inside a paragraph and type, or drag to
   select a phrase. **View → Highlight Editable Text** shows the mapped areas.
2. Press **⌥⌘L** to open the source. Move the caret or select text in either
   view to locate it in the other.
3. Double-click the numbered equation to see its source and a live preview.
   Use **Insert** for equations, figures, tables, cross-references and citations.
   Hover over a citation to read the typeset bibliography entries, or over
   an equation reference to see the numbered display. Hover over the word
   or number in **Figure 1** or **Table 1** to see the typeset figure or
   table with its caption. Move the pointer into the popup to scroll a long
   table or list. Press **Esc** to dismiss it. Previews
   appear only when the editor can match the reference to the printed page.
4. Choose **Edit → Styles** to format a title, heading or paragraph.
   **Edit → Reference Library** edits existing BibTeX entries.
5. Select a phrase and click **Comment**. Double-click the typeset note to
   edit or delete it. Visible notes appear in exported PDFs.
6. Choose **View → Line Spacing → Double**, then open the LaTeX source to
   see the spacing command in the main file. **⌘Z** undoes the change.
7. **⌘S** saves a copy as a LaTeX file or a ZIP containing the project.
   **⇧⌘E** exports a PDF. Save before quitting. Reopening the last trusted
   file does not recover unsaved work.

For an existing project, open the main `.tex` file and choose the project
folder when prompted. Chapters, bibliographies, local styles, classes
and figures can live in subfolders. The editor preserves their relative
paths when saving a ZIP. Use simple, literal filenames in LaTeX commands.

### Editing ACS papers

In a paper using the standard `achemso` class, click in the text under
**Acknowledgement** or **Supporting Information** to type, select or
replace a passage. You can also click just after the last period to
continue a paragraph. The edit stays inside the original
`acknowledgement` or `suppinfo` environment, including in an input file.

The class generates the headings, so you can edit only the text underneath.
If a template redefines these environments, use **View → Highlight Editable
Text** to check which passages you can edit on the page.

### Figure and table labels

Starting in 1.9.4, double-click a numbered figure or table caption to edit
its text and **Label (optional)** together. Enter a unique key such as
`fig:overview` or `tab:results`, then choose **Apply**. Use **Reference**
in the toolbar to refer to it from the text.

If the label is already in use, select **Update references** when renaming
it to change the matching references in the open TeX files too. **⌘Z**
undoes the entire edit. Remove references before clearing a label.
The editor recognizes literal commands such as `\ref` and `\cref`.
Check custom macros and files outside the open project separately.

Labels can follow `\caption{…}` or sit at either end of the caption text.
Optional short captions and surrounding comments stay in the source.
For multiple labels or unusual placement, use **LaTeX source**.

### Editing tables

Double-click a typeset cell to open its LaTeX and live preview.
Choose **Apply** to update that part of the source.

You can edit captions placed above the grid by the ACS `achemso` class
and cells containing `\AA` (Å) or `\textsuperscript{a}`.
Double-click the middle of a blank cell to fill it in, even in a
table without vertical rules. **View → Highlight Editable Text** shows
the editable blank cells with dashed outlines. For generated rows or other
cells without a verified location, edit the LaTeX source with **⌥⌘L**.

## Overleaf sync (experimental)

Start with a duplicate of a trusted paper. **Git updates can move or remove
Overleaf review comments and tracked changes.** You'll need Git access to
that project, an Overleaf Git token and Apple's Command Line Tools or Xcode.

1. Choose **File → Open from Overleaf…** (**⌥⌘O**) and paste the project
   address. Enter the token separately in the secure Mac prompt.
2. Review the files and choose the main document before trusting the project.
   Edit the local copy offline or reopen it from **Saved Overleaf Projects…**.
3. Choose **Overleaf → Sync Now** (**⌥⌘S**) to exchange changes. The first
   send requires approval for that project. Use **Review Changes…** to
   resolve conflicts, then sync again.

**Find your files.** Open a saved project to create its folder
under `~/Documents/Overleaf/`, including applied edits waiting to sync.
Choose **Overleaf → Show in Finder** to see the files. Set a different
default in **Settings → Overleaf Projects Folder** or move one project
with **Overleaf → Change Project Folder…**. See the
[project folder guide](docs/OVERLEAF_PROJECTS.md#where-your-work-lives)
for reviewing external edits and recovering drafts.

**Automatic sync is off by default.** Projects that already have a
schedule keep it on upgrade. Accepting external edits switches that
project back to manual sync and requires fresh approval to send.
Choose **Overleaf → Automatic Sync** to set an interval for the open project.
This authorizes sending saved edits, including any already waiting on your Mac.
Review incoming files with **Sync Now** before applying them locally.
Enable this only if your agreement permits scheduled Git access. See the
[Overleaf guide](docs/OVERLEAF_PROJECTS.md) for timing, incoming file
review, local copies and backups.

The app shows provisional text while TeX updates the page. **Incremental**
in the status bar means the editor reused earlier work.

Opening a paper includes a check against a fresh XeLaTeX build. The first
render can take longer. After five minutes of inactivity the app releases
the saved typesetting state. Complex changes and unsupported templates
use a full build. PDF export always compiles the LaTeX files independently.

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

For the Overleaf client, use `bash macos/build.sh --overleaf` and
open `.local/overleaf/In Situ TeX Overleaf.app`. The default source build
uses simulated projects. See the [release build instructions](macos/release/README.md)
to build a self-contained Mac app.

The build scripts extract TeXpresso revision `e8df770` into disposable
directories under `.local` before applying the patches. Keep the checkout,
virtual environment and compiled engines in place. The app can be copied to
the Desktop. If the checkout moves, choose its new location in Settings.
The app starts or reuses a local
service on `127.0.0.1:8768` and loads the current editor from the checkout.

## How it works and current limits

### Page zoom

The editor starts in **Page Width**. The page fits the available
space when you resize the window or open and close **LaTeX source**.
Choose a percentage in the toolbar for a fixed size, or use **−** and **+**
to adjust it. Choose **Page Width** again or press **⌘0** in the Mac app
to restore automatic fitting. Zoom leaves the LaTeX and exported PDF unchanged.

### Finding and replacing text

Click the magnifying glass beside **Edit** or
press **⌘F**. Type to highlight matches, then use **Enter** and
**Shift–Enter** to move forward and back. **Aa** matches case. **Esc**
closes the bar. **⌘G** and **⇧⌘G** continue searching.

- **Pages** searches printed text across the manuscript, including
  generated references. A match becomes a text selection only where the
  editor can verify the complete source range. Images, unusual fonts and
  math may have no searchable text.
- **Source** finds literal commands, comments and keys in the open
  project's LaTeX and BibTeX files. Press **⌘F** in the source editor to
  start here. With unapplied edits, Find stays in the current draft.

Expand **Replace** in the Find bar or choose **Edit → Find and Replace…**
(**⌥⌘F**). Enter the new text or leave it empty to delete the match.
**Replace** changes the current occurrence and advances to the next
editable one. **Replace All** changes all eligible occurrences in a
single undo step, even across files.

In **Pages**, type ordinary text. In Situ TeX escapes LaTeX symbols
and skips protected matches such as generated references. **Source**
uses your replacement literally, including backslashes, and can change
commands, comments and BibTeX entries. The editor checks the proposed
document with LaTeX before committing a replacement. In a draft, only
the current text area changes until you choose **Apply source edits**.

### Typing on the page

Type or paste ordinary text directly on the page.
Parentheses and colons stay as typed. For example, `(check: 1 of 2)`
remains exactly that in the source. Typing `50% & $5` saves
`50\% \& \$5`. A brief notice appears when the editor escapes a symbol.
You can copy the printed text or delete a symbol in one step.

Put the cursor in ordinary body text on the page.

- Press **Return** once to start a paragraph. This inserts a blank line
  in the active LaTeX file, even at a line wrap in the middle of a sentence.
- Press **Shift+Return** to start a line in the same paragraph. The
  source uses `\\{}` so LaTeX cannot mistake the next character for an
  option on the break.
- Press **Backspace** at the start of the new paragraph or line to
  rejoin it. Immediately after a split this restores the original spaces
  or rejoins a split word exactly. **⌘Z** also undoes the edit.
- Press **Forward Delete** (**Fn+Delete** on a MacBook) at the end of a
  paragraph to join it with the next one. The cursor stays at the end
  of the first paragraph, before any space added between the words.

An empty paragraph or line shows a small **¶** or **↵** at the cursor
until you type. These marks never appear in the document. The shortcuts
only split and join verified body text in the same file. Use **LaTeX
source** for a break inside a heading, table cell or other special field.

Use **Equation** for math and **LaTeX source** to enter commands directly.
In LaTeX, `\(` and `\)` delimit inline math. A character that the current
font cannot display may have no editable position on the page.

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

For ACS papers that use `\documentclass{achemso}`, In Situ TeX applies
the preset after the class loads `setspace` and resets spacing
when the document starts. An older preset that the class overrides appears
as **Default**. Choose the spacing you want, even if you chose it before.
In Situ TeX puts one command just after `\begin{document}` and removes
the superseded preamble preset in the same undoable edit. Opening a paper
leaves its source untouched.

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
insertion adds `\usepackage{todonotes}` to the main file if needed. If the
document already defines `\todo` and loading the package would conflict,
the editor preserves the original command and adds a preamble block that
gives new notes the name `\InSituTodo`. This requires a recent LaTeX kernel
with `\NewCommandCopy` and `\ExpandArgs`. Undoing the first insertion also
removes the added setup.

Notes appear in PDF exports. Hidden or ambiguous notes and custom macros
may require source editing.

### Editing and typesetting

- The [Mac app](macos/) provides native windows, menus and file dialogs.
  The [editor and engine adapters](experiments/incremental/) map clicks on
  typeset pages to source positions and apply localized edits.
- Single-file editing uses a modified TeXpresso engine. Multi-file editing
  checks its incremental output against a clean XeLaTeX rendering before
  reusing compiler state. Some changes require a full build.
- Hover over **Incremental** to see how long
  TeX, PDF conversion, page rendering and source mapping took. These
  timings exclude saving and drawing the result in the window. An edit
  can change a shared font or reflow later pages. In that case the editor
  may need to process more pages than the one you edited.
- The first project keystroke starts rendering immediately. If you type
  faster than pages can update, the editor groups subsequent keystrokes.
  For an ordinary edit to one existing chapter in a managed project,
  local saving runs alongside typesetting. The editor checks the saved
  project version and file contents before showing the finished page.
  Overleaf sync continues on its own schedule.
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
node experiments/incremental/find.cjs
node experiments/incremental/replace.cjs
node experiments/incremental/zoom.cjs
node experiments/incremental/project.cjs
node experiments/incremental/captions.cjs
node experiments/incremental/references.cjs
node experiments/incremental/insert-figure.cjs
node experiments/incremental/insert-table.cjs
node experiments/incremental/cells.cjs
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
