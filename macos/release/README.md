# Rebuilding the Apple Silicon download

The public [release](https://github.com/tmartine68/InSituTeX/releases)
contains the following files. Choose the same version for all downloads.

| Download | Contents |
| --- | --- |
| `InSituTeX-<version>-macOS-arm64.dmg` | Drag the app to Applications. The full MacTeX distribution is a separate prerequisite. |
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
a full MacTeX installation. Start in a clean checkout of the matching release tag.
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

The default build signs locally and prints the downloads directory. It does
not contact Apple's notary service. Neither mode publishes to GitHub.
The scripts use SHA-256 checks for the downloaded archives and the
arm64 PyMuPDF wheel. The release uses CPython 3.14.5 and PyMuPDF 1.28.2.
To rebuild PyMuPDF itself, extract its source archive, point
`PYMUPDF_SETUP_MUPDF_BUILD` to the extracted MuPDF 1.28.2 source directory
and follow its `setup.py` build instructions. To relink a modified version,
update the wheel name and digest in `inputs.py` and `engines.sh`. Both the
renderer and Python service use the same MuPDF library.

## Developer ID and notarization

These steps are for a maintainer distributing a new build. Use the scripts
in the new checkout. The original v1.7.0 tag predates this option.

1. With an active Apple Developer Program membership, open Xcode Settings
   and select Apple Accounts. Select the paid team and use Manage
   Certificates to add a [Developer ID Application certificate](https://developer.apple.com/help/account/certificates/create-developer-id-certificates/)
   if this Mac doesn't already have one with its private key. A disk image
   uses the application certificate. No installer certificate is needed.
2. Double-click **Set Up Signing.command** in this directory. The helper
   finds the team and asks for the Apple Account email. Enter an
   [app-specific password](https://support.apple.com/en-us/102654) only
   at Apple's secure Terminal prompt. Apple's tool validates and stores
   it in the Keychain profile `InSituTeX-<team ID>`. Wait for **Ready**
   before closing setup. This confirms that Apple's service accepted a
   second request using the saved login. If setup fails, check the message
   above the closing prompt and run setup again. Keep passwords,
   private keys and exported identities out of the repository and logs.
   With multiple identities, set `INSITUTEX_SIGNING_IDENTITY` in Terminal
   to the chosen 40-character fingerprint from
   `security find-identity -v -p codesigning` and run the helper there.
3. Before a new public release, update both version fields in
   `macos/Info.plist` and the source link in `experiments/incremental/live.html`.
   Remove the `InSituTeXSourceURL` override from the property list to link
   the Help menu to the matching GitHub release. From the
   repository root run `bash macos/release/make-release.sh --notarize`.
   This sends two signed disk images to Apple. It stops on
   missing credentials or failed checks without reverting to ad hoc signing.

The release build signs nested native code first, then the app, using the
same team, secure timestamps and Hardened Runtime. It verifies each file
and tests the packaged editor before signing and submitting a private
staging image. After Apple accepts that image, the script attaches the
app's own ticket to the app so it stays with the bundle when copied.
It then creates, signs and submits the final disk image. Only after Apple
accepts this second image does the script attach its ticket. It checks
both tickets, runs Gatekeeper and distribution checks, tests the editor
from the read-only image and calculates the final download checksums.
Only the files in `downloads` are release assets.

If polling is interrupted, the staging folder contains a submission receipt.
Run `python3 macos/release/signing.py notarize /absolute/path/to/image.dmg`
for the unchanged signed image to resume. The receipt binds the Apple
submission ID to the exact image and team. After resuming, repeat the
mounted checks and run `source-assets.sh` before distributing anything.
For Apple's workflow, see [Customizing the notarization workflow](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow).

Run `python3 -m unittest discover -s macos/release -p test_signing.py` to
exercise the signing decisions and failure paths without using an account.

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
   checks architectures and deployment targets and signs the bundle.
   Local builds use ad hoc signatures. Distribution builds use Developer ID.
5. `disk-image.sh` creates and mounts a read-only disk image.
   `test-runtime.py` starts its service in a temporary home folder with
   only MacTeX and system tools in the search path. It checks single-file
   editing, multi-file incremental updates, character mapping and PDF export.
   `source-assets.sh` creates the additional source downloads and checksums.

## Checking app updates

Use an annotated `vX.Y.Z` tag, an increasing integer `CFBundleVersion` and
the existing `InSituTeX-X.Y.Z-macOS-arm64.dmg` filename. Mark the stable
release as latest after GitHub reports a SHA-256 digest on the uploaded
installer. No separate update feed is needed. The updater uses GitHub's
public latest release endpoint and requires a matching Developer ID team
on the notarized disk image and app. A private Desktop preview with the
`InSituTeXSourceURL` override can also step up to its public version
when the build number increases.

Run the following checks from the project root. The last test takes a
signed older app, the saved JSON for a newer release and its downloaded
disk image. It uses disposable copies and exercises both rejection and
successful installation.

```sh
mkdir -p .local
xcrun swiftc -D UPDATE_FEED_TESTS macos/{UpdateFeed,UpdateFeedTests}.swift -o .local/feed-tests
.local/feed-tests
xcrun swiftc macos/{UpdateFeed,UpdateDownload,UpdateDownloadTests}.swift -o .local/download-tests
.local/download-tests
bash macos/build.sh --smoke
".local/smoke/In Situ TeX Tests.app/Contents/MacOS/In Situ TeX" --test-updates
xcrun swiftc -D UPDATE_INSTALLER_TESTS macos/{UpdateFeed,UpdateInstaller,UpdateInstallerTests}.swift -o .local/install-tests
.local/install-tests "$OLD_APP" "$RELEASE_JSON" "$NEW_DMG"
```

## Overleaf sync

Version 1.8.0 introduced manual sync. Version 1.9.0 added optional
per-project automatic sync. Version 1.9.1 adds working folders and
review of external edits. The client uses Apple's Git
installation when available. The image excludes Git, demo projects
and pilot commands. The native app starts the bundled project and
sync workers separately from the HTTP
service. Custom Python and editor folders are for local documents only.
The [user guide](../../docs/OVERLEAF_PROJECTS.md) covers prerequisites
and how the release and development workspaces differ.

The packaged tests check missing Git without running the installer shim,
reject demo and pilot modes, check schedule consent and persistence,
and exercise offline saves, reopening, Find, rendering and PDF export
on synthetic files. In a temporary home they also check migration of
pending edits into ordinary files, saving changes, recovery of simultaneous
edits, approval of external changes and project relocation. To check the exchange with a
local Git server and dummy credentials from a development checkout, run
`python3 experiments/incremental/overleaf_test_http.py -v`.

The distributed app uses its own preferences, a service on 127.0.0.1
port 8769 and a per-user cache under `~/Library/Caches/io.github.tmartine68.InSituTeX.live`.
The development app uses port 8768. The local service accepts trusted
documents only. Never expose either port to other machines.
