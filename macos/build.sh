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
elif [[ "${1:-}" == --overleaf-demo ]]; then
    app="$root/.local/overleaf-demo/$name Offline Demo.app"
    flags=(-O -D INSITUTEX_OVERLEAF_DEMO)
elif [[ "${1:-}" == --overleaf-pilot ]]; then
    app="$root/.local/overleaf-pilot/$name Manual Pilot.app"
    flags=(-O -D INSITUTEX_OVERLEAF_PILOT)
elif [[ "${1:-}" == --overleaf ]]; then
    app="$root/.local/overleaf/$name Overleaf.app"
    flags=(-O -D INSITUTEX_OVERLEAF)
elif [[ "${1:-}" == --overleaf-tests ]]; then
    app="$root/.local/overleaf-tests/$name Overleaf Tests.app"
    flags=(-D INSITUTEX_OVERLEAF -D INSITUTEX_SMOKE)
elif [[ "${1:-}" == --release ]]; then
    app=${2:?Pass the path of a new .app in a staging directory}
    test ! -e "$app" || { echo "The staging app already exists." >&2; exit 1; }
    flags=(-O -target arm64-apple-macosx26.0 -D INSITUTEX_BUNDLED -D INSITUTEX_OVERLEAF)
elif [[ $# -ne 0 ]]; then
    echo "Unknown build profile." >&2
    exit 2
fi
contents="$app/Contents"
icon="$contents/Resources/$(plutil -extract CFBundleIconFile raw macos/Info.plist)"
mkdir -p "$cache" "$contents/MacOS" "$contents/Resources"

xcrun swiftc "${flags[@]}" -module-name InSituTeX -parse-as-library -module-cache-path "$cache" \
    macos/{AppUpdates,UpdateFeed,UpdateDownload,UpdateInstaller,UpdateSmoke}.swift \
    macos/{InSituTeX,Editor,LastDocument,LocalProject,OverleafController,OverleafFolders,OverleafPanels,OverleafSchedule,OverleafTimer,OverleafSmoke,OverleafProjectsSmoke,OverleafSchedulingSmoke,Menus,HelpMenu,Settings,Toolchain,TeXPackages,ToolchainTests,Smoke}.swift \
    -o "$contents/MacOS/$executable"
cp macos/desktop.js "$contents/Resources/"
cp macos/managed.js "$contents/Resources/"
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
elif [[ "${1:-}" == --overleaf-demo ]]; then
    plutil -replace CFBundleIdentifier -string local.pagetex.overleaf-demo "$contents/Info.plist"
    plutil -replace CFBundleName -string "$name Offline Demo" "$contents/Info.plist"
    plutil -replace CFBundleDisplayName -string "$name Offline Demo" "$contents/Info.plist"
elif [[ "${1:-}" == --overleaf-pilot ]]; then
    plutil -replace CFBundleIdentifier -string local.pagetex.overleaf-pilot "$contents/Info.plist"
    plutil -replace CFBundleName -string "$name Manual Pilot" "$contents/Info.plist"
    plutil -replace CFBundleDisplayName -string "$name Manual Pilot" "$contents/Info.plist"
elif [[ "${1:-}" == --overleaf || "${1:-}" == --overleaf-tests ]]; then
    profile="${1#--}"
    label="$name Overleaf"
    if [[ "$profile" == overleaf-tests ]]; then label="$label Tests"; fi
    plutil -replace CFBundleIdentifier -string "local.pagetex.$profile" "$contents/Info.plist"
    plutil -replace CFBundleName -string "$label" "$contents/Info.plist"
    plutil -replace CFBundleDisplayName -string "$label" "$contents/Info.plist"
    plutil -insert InSituTeXLocalBuild -bool true "$contents/Info.plist"
fi
plutil -lint "$contents/Info.plist"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --strict "$app"
printf 'Built %s\n' "$app"
