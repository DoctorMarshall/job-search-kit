#!/bin/zsh
# Install the daily digest as a macOS LaunchAgent (08:00, at login, hourly retry; jobs.py runs at most once a day).
# usage: setup/install_launchd.sh [python]   (default: <repo>/.venv/bin/python, else python3)
#        setup/install_launchd.sh --uninstall
set -eu
KIT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.jobsearchkit.digest"; PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
if [ "${1:-}" = "--uninstall" ]; then launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true; rm -f "$PLIST"; echo "removed $PLIST"; exit 0; fi
PY="${1:-$KIT/.venv/bin/python}"; [ -x "$PY" ] || PY="$(command -v python3)"
DATA="$(python3 "$KIT/jobkit.py" path DIGEST_DATA)"; mkdir -p "$DATA"
sed -e "s|__KIT__|$KIT|g" -e "s|__PYTHON__|$PY|g" -e "s|__DATA__|$DATA|g" -e "s|com.example.jobdigest|$LABEL|" \
    "$KIT/launchd/jobdigest.plist.template" > "$PLIST"
plutil -lint "$PLIST" >/dev/null
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $PLIST (python: $PY, log: $DATA/run.log)"
