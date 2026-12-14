#!/bin/sh
# Rebuild menubar/assets/ from the logo files in the watchdog folder (originals untouched).
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
SWIFTC="${SWIFTC:-/Library/Developer/CommandLineTools/usr/bin/swiftc}"
T="$(mktemp -d)"
"$SWIFTC" -O -sdk "$(xcrun --show-sdk-path)" -o "$T/make-assets" "$HERE/make-assets.swift"
"$T/make-assets" "$(dirname "$HERE")" "$HERE/assets"
rm -rf "$T"
