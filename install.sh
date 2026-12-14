#!/bin/bash
# Install on macOS - run once:  bash install.sh
set -e
cd "$(dirname "$0")"
echo "Python:"
python3 --version
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
mkdir -p output
echo ""
echo "Installed OK."
echo "IMPORTANT (macOS, one time): System Settings > Privacy & Security >"
echo "Bluetooth > turn ON for Terminal. Without this, the scan finds nothing."
echo ""
echo "Next:"
echo "  .venv/bin/python battery_ble.py scan"
echo "  .venv/bin/python battery_ble.py probe"
