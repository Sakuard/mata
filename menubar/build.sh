#!/bin/sh
# Build menubar/WatchdogBar.app (no Dock icon: LSUIElement). Apple frameworks only.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="$(dirname "$HERE")/watchdog.py"
APP="$HERE/WatchdogBar.app"
SWIFTC="${SWIFTC:-/Library/Developer/CommandLineTools/usr/bin/swiftc}"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
[ -d "$HERE/assets" ] && cp "$HERE"/assets/* "$APP/Contents/Resources/" || true
"$SWIFTC" -O -parse-as-library -sdk "$(xcrun --show-sdk-path)" -target "$(uname -m)-apple-macos13.0" \
  -o "$APP/Contents/MacOS/WatchdogBar" "$HERE/WatchdogBar.swift"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>WatchdogBar</string>
  <key>CFBundleIdentifier</key><string>com.watchdog.bar</string>
  <key>CFBundleName</key><string>WatchdogBar</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
  <key>WatchdogPy</key><string>$PY</string>
</dict></plist>
PLIST
# Stable identity (first valid "Apple Development", picked by SHA-1, name never printed) so macOS keeps
# folder access across builds; no such identity -> ad-hoc.
SIGN="$(security find-identity -v -p codesigning 2>/dev/null | grep 'Apple Development' | head -1 | grep -Eo '[0-9A-Fa-f]{40}' | head -1 || true)"
codesign --force --sign "${SIGN:--}" "$APP" >/dev/null 2>&1 || codesign --force --sign - "$APP" >/dev/null 2>&1 || true
echo "built $APP"
