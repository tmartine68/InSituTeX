#!/bin/bash
# Stage a drag-to-Applications disk image and verify its contents read-only.
set -euo pipefail
cd "$(dirname "$0")/../.."
version=$(plutil -extract CFBundleShortVersionString raw macos/Info.plist)
stage=$1
dest=$2
shift 2
case "${1:-}" in
    "") test "$#" = 0 ;;
    --identity) test "$#" = 2 && test -n "$2" || exit 2 ;;
    *) echo "Unknown signing mode" >&2; exit 2 ;;
esac
dmg="$dest/InSituTeX-$version-macOS-arm64.dmg"
test ! -e "$dmg"
mkdir -p "$dest"
app="$stage/In Situ TeX.app"
test "$(plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")" = "$version"
codesign --verify --strict --deep "$app"
if [[ "${1:-}" == --identity ]]; then
    python3 macos/release/signing.py verify-app "$app" "$@"
    python3 macos/release/test-runtime.py "$app"
fi
cp macos/release/INSTALL.txt "$stage/Read Me.txt"
if [[ "${1:-}" != --identity ]]; then
    cat >> "$stage/Read Me.txt" <<'NOTICE'

Local build with an ad hoc signature. It has not been signed with a
Developer ID or notarized by Apple. macOS may block opening it.
Read Apple's guidance at https://support.apple.com/en-us/102445.
NOTICE
fi
ln -s /Applications "$stage/Applications"
function build_disk_image() {
    local image=$1
    shift
    test ! -e "$image"
    hdiutil create -quiet -fs HFS+ -format UDZO -volname "In Situ TeX $version" -srcfolder "$stage" "$image"
    hdiutil verify -quiet "$image"
    if [[ "${1:-}" == --identity ]]; then
        python3 macos/release/signing.py sign-image "$image" "$@"
        python3 macos/release/signing.py notarize "$image" "$@"
        hdiutil verify -quiet "$image"
    fi
}
if [[ "${1:-}" == --identity ]]; then
    # A ticket on the DMG alone does not travel with an extracted app.
    # Use a private first image to obtain the enclosed app's ticket.
    ticket_dir=$(mktemp -d "$(dirname "$dest")/app-ticket.XXXXXX")
    build_disk_image "$ticket_dir/InSituTeX-$version-app.dmg" "$@"
    xcrun stapler staple "$app"
    xcrun stapler validate "$app"
    python3 macos/release/signing.py verify-app "$app" "$@"
    /usr/bin/syspolicy_check distribution "$app"
fi
build_disk_image "$dmg" "$@"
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
if [[ "${1:-}" == --identity ]]; then
    xcrun stapler validate "$app"
    /usr/sbin/spctl --assess --type execute --verbose=2 "$app"
    /usr/bin/syspolicy_check distribution "$app"
fi
python3 macos/release/test-runtime.py "$app"
codesign --verify --deep --strict "$app"
shasum -a 256 "$dmg"
