#!/bin/bash
# Install the everyday battery logger on macOS - run ONCE:
#   bash install_schedule.sh
# Creates/refreshes the venv, clears the macOS quarantine flag from the
# transferred files,
# registers a launchd agent that starts at login and restarts if it dies.
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"
LABEL="com.example.batteryble"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

xattr -dr com.apple.quarantine "$DIR" 2>/dev/null || true

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt
mkdir -p output "$HOME/Library/LaunchAgents"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$DIR/.venv/bin/python</string>
    <string>$DIR/battery_logger.py</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$DIR/output/launchd.log</string>
  <key>StandardErrorPath</key><string>$DIR/output/launchd.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl kickstart -k "gui/$(id -u)/$LABEL" || true

echo ""
echo "Installed. The logger starts now and at every login."
echo "First read takes about 1 minute. Check output/battery_latest.json"
echo "To stop it later:  bash uninstall_schedule.sh"
