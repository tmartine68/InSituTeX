#!/bin/bash
# Stage a drag-to-Applications disk image and verify its contents read-only.
set -euo pipefail
cd "$(dirname "$0")/../.."
version=$(plutil -extract CFBundleShortVersionString raw macos/Info.plist)
stage=$1
dest=$2
dmg="$dest/InSituTeX-$version-macOS-arm64.dmg"
test ! -e "$dmg"
mkdir -p "$dest"
codesign --verify --strict --deep "$stage/In Situ TeX.app"
cp macos/release/INSTALL.txt "$stage/Read Me.txt"
ln -s /Applications "$stage/Applications"
hdiutil create -quiet -fs HFS+ -format UDZO -volname "In Situ TeX $version" -srcfolder "$stage" "$dmg"
hdiutil verify -quiet "$dmg"
mount=$(mktemp -d "$PWD/.local/image.XXXXXX")
hdiutil attach -readonly -nobrowse -mountpoint "$mount" "$dmg"
function detach_release_image() {
    hdiutil detach "$mount"
    if test -d "$mount"; then rmdir "$mount"; fi
}
trap detach_release_image EXIT
test "$(readlink "$mount/Applications")" = /Applications
app="$mount/In Situ TeX.app"
codesign --verify --deep --strict "$app"
diff -qr "$stage/In Situ TeX.app" "$app"
python3 macos/release/test-runtime.py "$app"
codesign --verify --deep --strict "$app"
shasum -a 256 "$dmg"
