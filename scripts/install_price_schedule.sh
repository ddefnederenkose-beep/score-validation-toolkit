#!/bin/bash
# Install (or remove) a macOS launchd job that runs scripts/fetch_prices.py on weekdays.
#
#   bash scripts/install_price_schedule.sh            # check, download history now, install
#   bash scripts/install_price_schedule.sh --remove   # stop and remove the job
#
# The job runs Monday-Friday at 18:45 (after the Borsa Istanbul close) and 08:40 (catch-up for
# late corrections). launchd runs a missed time when the Mac wakes up. Output goes to
# data/prices/_launchd.log; every symbol is also logged in data/prices/_fetch_log.csv.
set -euo pipefail

LABEL="com.scorevalidation.prices"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$ROOT/scripts/fetch_prices.py"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$ROOT/data/prices/_launchd.log"

if [[ "${1:-}" == "--remove" ]]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi

[[ "$(uname)" == "Darwin" ]] || { echo "this installer is for macOS (launchd)"; exit 1; }
[[ -f "$SCRIPT" ]] || { echo "missing $SCRIPT"; exit 1; }

PY="$(command -v python3 || true)"
[[ -n "$PY" ]] || { echo "python3 not found"; exit 1; }
echo "python: $PY ($("$PY" --version 2>&1))"
"$PY" -c 'import ssl, urllib.request, json, csv' || { echo "python3 cannot import the standard modules it needs"; exit 1; }

echo "1/3 testing the connection with one symbol..."
"$PY" "$SCRIPT" --root "$ROOT" --symbols XU030.IS --range 5d

echo "2/3 downloading 5 years of history for every symbol (about a minute)..."
mkdir -p "$ROOT/data/prices"
"$PY" "$SCRIPT" --root "$ROOT" --range 5y || echo "some symbols failed; see the lines above (the schedule is installed anyway)"

echo "3/3 installing the weekday schedule..."
mkdir -p "$HOME/Library/LaunchAgents"
{
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>$SCRIPT</string>
    <string>--root</string>
    <string>$ROOT</string>
    <string>--range</string>
    <string>5y</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
  <key>StartCalendarInterval</key>
  <array>
EOF
  for wd in 1 2 3 4 5; do
    for hm in "18 45" "8 40"; do
      set -- $hm
      echo "    <dict><key>Weekday</key><integer>$wd</integer><key>Hour</key><integer>$1</integer><key>Minute</key><integer>$2</integer></dict>"
    done
  done
  cat <<EOF
  </array>
</dict>
</plist>
EOF
} > "$PLIST"
plutil -lint "$PLIST" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl print "gui/$(id -u)/$LABEL" >/dev/null && echo "installed: $LABEL (weekdays 18:45 and 08:40)"
echo "price files: $ROOT/data/prices"
