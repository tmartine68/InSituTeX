# Rebuilding the Apple Silicon download

The public [release](https://github.com/tmartine68/InSituTeX/releases)
contains the following files. Choose the same version for all downloads.

| Download | Contents |
| --- | --- |
| `InSituTeX-1.7.0-macOS-arm64.dmg` | Drag the app to Applications. The full MacTeX distribution is a separate prerequisite. |
| **Source code** (ZIP or tar.gz) | The complete tagged application source, including this directory and the engine patches. |
| `InSituTeX-Engine-Source.tar.gz` | The TeXpresso tree at `e8df770`, patches and [engine notices](ENGINE-NOTICES.md). |
| `InSituTeX-Runtime-Source.tar` | CPython, PyMuPDF, MuPDF with its third-party sources, and sources and build recipes for the shared libraries. |
| `SHA256SUMS.txt` | Checksums for the disk image and both additional source archives. |

To verify all three assets after downloading them to the same directory,
run `shasum -a 256 -c SHA256SUMS.txt`. GitHub generates its own source ZIP
and tar.gz directly from the tagged commit.

## Build

Use an Apple Silicon Mac with macOS 26 or later, Apple's Command Line Tools,
Homebrew in its standard Apple Silicon location, Python 3.10 or later and
a full MacTeX installation. Start in a clean checkout of tag `v1.7.0`.
The release build uses the following native libraries.

| Formula | Version | Formula | Version |
| --- | --- | --- | --- |
| freetype | 2.14.3 | graphite2 | 1.3.15 |
| glib | 2.88.3 | harfbuzz | 14.4.0 |
| icu4c@78 | 78.3 | libpng | 1.6.58 |
| pcre2 | 10.48 | sdl2 | 2.32.10 |
| gettext | 1.0 | | |

Install the build tools `pkg-config` and `fontconfig` as well. For the
versions above the Homebrew formulae are included in the runtime archive
under `Libraries/Homebrew`. If a formula has moved on, use the included
recipe and corresponding archive. The packaging script checks versions
before bundling. Review and update the version and library lists in
`library-source.py` and `bundle.py` together when building with newer or
modified libraries. Use a separate build folder to keep other work intact.

```sh
export PATH="/Library/TeX/texbin:/opt/homebrew/bin:$PATH"
git clone https://github.com/let-def/texpresso.git upstream/texpresso
bash macos/release/make-release.sh
```

This command builds locally and prints the downloads directory. It never
publishes. The scripts use SHA-256 checks for the downloaded archives and the
arm64 PyMuPDF wheel. The release uses CPython 3.14.5 and PyMuPDF 1.28.2.
To rebuild PyMuPDF itself, extract its source archive, point
`PYMUPDF_SETUP_MUPDF_BUILD` to the extracted MuPDF 1.28.2 source directory
and follow its `setup.py` build instructions. To relink a modified version,
update the wheel name and digest in `inputs.py` and `engines.sh`. Both the
renderer and Python service use the same MuPDF library.

## Individual stages

1. `inputs.py` and `library-source.py` fetch and verify inputs.
   To use the release archives, put the three Python and PDF source archives
   into the inputs folder, and the files from `Libraries` into
   `libraries/Sources`. Supply the matching arm64 wheel or let `inputs.py`
   fetch it. Run `library-source.py` to collect license files.
2. `engine-source.sh` packages the pinned TeXpresso revision. The released
   engine archive can be placed directly in the inputs folder for
   `engines.sh` instead. The engine builds apply the character mapping and
   checkpoint patches to separate copies. For changes to upstream code,
   rebuild from your modified source tree in the two staging directories.
3. `python-runtime.sh` builds a private CPython interpreter and standard
   library with a macOS 26 deployment target. It serves plain HTTP on the
   loopback interface only. This private runtime omits pip, OpenSSL and
   other optional modules. It is intended only for the local editor.
4. `macos/build.sh --release` builds the arm64 app. `bundle.py` installs
   only the runtime files, adjusts library references to relative paths,
   checks architectures and deployment targets and signs the bundle ad hoc.
   This developer build does not carry a Developer ID or Apple notarization.
5. `disk-image.sh` creates and mounts a read-only disk image.
   `test-runtime.py` starts its service in a temporary home folder with
   only MacTeX and system tools in the search path. It checks single-file
   editing, multi-file incremental updates, character mapping and PDF export.
   `source-assets.sh` creates the additional source downloads and checksums.

The distributed app uses its own preferences, a service on 127.0.0.1
port 8769 and a per-user cache under `~/Library/Caches/io.github.tmartine68.InSituTeX.live`.
The development app uses port 8768. The local service accepts trusted
documents only. Never expose either port to other machines.
