#!/bin/sh
# Install the daily Posh snapshot job: a dedicated clone + a launchd agent. Safe to re-run.
set -e
DIR="$HOME/Library/Application Support/wickedbostonevents"
REPO="$DIR/posh-repo"
PLIST="$HOME/Library/LaunchAgents/com.wickedbostonevents.posh-snapshot.plist"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$DIR" "$HOME/Library/LaunchAgents"
if [ ! -d "$REPO/.git" ]; then
  git clone -q --filter=blob:none --single-branch -b main git@github.com:BehlV10/boston_events.git "$REPO"
fi
cp "$HERE/com.wickedbostonevents.posh-snapshot.plist" "$PLIST"
launchctl bootout "gui/$(id -u)/com.wickedbostonevents.posh-snapshot" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed. Runs daily at 12:45. Run now: launchctl kickstart gui/$(id -u)/com.wickedbostonevents.posh-snapshot"
