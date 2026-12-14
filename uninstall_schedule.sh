#!/bin/bash
# Stop and remove the everyday battery logger.
LABEL="com.example.batteryble"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "Battery logger stopped and removed. Log files stay in output/."
