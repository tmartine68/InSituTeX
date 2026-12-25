#!/bin/bash
# Local builds refer to the checkout. Distribution builds get a bundled runtime.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
cache="$root/.local/swift-cache"
name=$(plutil -extract CFBundleName raw macos/Info.plist)
executable=$(plutil -extract CFBundleExecutable raw macos/Info.plist)
icons="$root/.local/$name.iconset"
app="$root/.local/$name.app"
flags=(-O)
if [[ "${1:-}" == --smoke ]]; then
    app="$root/.local/smoke/$name Tests.app"
    flags=(-D INSITUTEX_SMOKE)
elif [[ "${1:-}" == --release ]]; then
    app=${2:?Pass the path of a new .app in a staging directory}
    test ! -e "$app" || { echo "The staging app already exists." >&2; exit 1; }
    flags=(-O -target arm64-apple-macosx26.0 -D INSITUTEX_BUNDLED)
fi
contents="$app/Contents"
icon="$contents/Resources/$(plutil -extract CFBundleIconFile raw macos/Info.plist)"
mkdir -p "$cache" "$contents/MacOS" "$contents/Resources"

xcrun swiftc "${flags[@]}" -module-name InSituTeX -parse-as-library -module-cache-path "$cache" \
    macos/{InSituTeX,Editor,LastDocument,Menus,Settings,Toolchain,TeXPackages,ToolchainTests,Smoke}.swift \
    -o "$contents/MacOS/$executable"
cp macos/desktop.js "$contents/Resources/"
if [[ ! -f "$icon" || macos/make-icon.swift -nt "$icon" ]]; then
    xcrun swift -module-cache-path "$cache" macos/make-icon.swift "$icons"
    iconutil -c icns -o "$icon" "$icons"
fi
cp macos/Info.plist "$contents/Info.plist"
if [[ "${1:-}" == --release ]]; then
    plutil -insert LSMinimumSystemVersion -string 26.0 "$contents/Info.plist"
    plutil -replace CFBundleIdentifier -string io.github.tmartine68.InSituTeX "$contents/Info.plist"
else
    plutil -insert InSituTeXRoot -string "$root" "$contents/Info.plist"
fi
if [[ "${1:-}" == --smoke ]]; then
    plutil -replace CFBundleIdentifier -string local.pagetex.smoke "$contents/Info.plist"
    plutil -replace CFBundleName -string "$name Tests" "$contents/Info.plist"
    plutil -replace CFBundleDisplayName -string "$name Tests" "$contents/Info.plist"
fi
plutil -lint "$contents/Info.plist"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --strict "$app"
printf 'Built %s\n' "$app"
