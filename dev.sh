#!/bin/sh
# Local dev launcher: quit a running WatchdogBar, rebuild menubar/WatchdogBar.app, open it.
# Works from any current directory. No LaunchAgent is installed.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HERE/menubar/WatchdogBar.app"
SWIFTC="${SWIFTC:-/Library/Developer/CommandLineTools/usr/bin/swiftc}"
WAIT_TRIES=50   # bounded wait: 50 x 0.2s = 10s

# 1. Required tools. Check swiftc the same way menubar/build.sh finds it.
for tool in python3; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "dev.sh: missing $tool" >&2
    exit 1
  fi
done
if ! command -v "$SWIFTC" >/dev/null 2>&1; then
  echo "dev.sh: missing swiftc ($SWIFTC)" >&2
  exit 1
fi

# 2. Quit a running WatchdogBar and wait (bounded) until it has exited.
if pgrep -x WatchdogBar >/dev/null 2>&1; then
  pkill -x WatchdogBar || true
  tries=0
  while pgrep -x WatchdogBar >/dev/null 2>&1; do
    if [ "$tries" -ge "$WAIT_TRIES" ]; then
      echo "dev.sh: WatchdogBar did not exit within 10s; not rebuilding" >&2
      exit 1
    fi
    tries=$((tries + 1))
    sleep 0.2
  done
fi

# 3. Rebuild. On failure, exit without opening the app.
if ! /bin/sh "$HERE/menubar/build.sh"; then
  echo "dev.sh: build failed; not opening $APP" >&2
  exit 1
fi

# 4. Open the freshly built app.
open "$APP"
