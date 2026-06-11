#!/bin/bash
set -e

PLIST_SRC="$HOME/news-widget/com.user.newswidget.plist"
PLIST_DEST="$HOME/Library/LaunchAgents/com.user.newswidget.plist"
PYTHON="/opt/homebrew/bin/python3"

echo "Installing Morning News Widget..."

# Install rumps if missing
if ! "$PYTHON" -c "import rumps" 2>/dev/null; then
  echo "Installing rumps..."
  "$PYTHON" -m pip install rumps --break-system-packages
fi

# Unload existing agent if present
launchctl unload "$PLIST_DEST" 2>/dev/null || true

# Copy plist
cp "$PLIST_SRC" "$PLIST_DEST"

# Load agent
launchctl load "$PLIST_DEST"

echo ""
echo "Done! The 📰 icon should now appear in your menu bar."
echo "It will auto-start every time you log in."
echo ""
echo "To uninstall:"
echo "  launchctl unload $PLIST_DEST && rm $PLIST_DEST"
