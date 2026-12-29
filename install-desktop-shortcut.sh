#!/usr/bin/env bash
# Installs a Linux desktop shortcut that runs raxxla-launcher.sh.
#
# The .desktop file is *generated* rather than tracked, because Exec/Icon/Path
# must be absolute and every install lives somewhere different. Re-run this
# after moving the project folder.
#
#   ./install-desktop-shortcut.sh            # menu entry + desktop icon
#   ./install-desktop-shortcut.sh --uninstall
set -e
cd "$(dirname "$0")"
APP_DIR="$PWD"

MENU_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
[ -d "$DESKTOP_DIR" ] || DESKTOP_DIR="$HOME/Desktop"
FILE=raxxla-hunter.desktop

if [ "$1" = "--uninstall" ]; then
  rm -f "$MENU_DIR/$FILE" "$DESKTOP_DIR/$FILE"
  command -v update-desktop-database >/dev/null && update-desktop-database "$MENU_DIR" || true
  echo "Removed $MENU_DIR/$FILE and $DESKTOP_DIR/$FILE"
  exit 0
fi

mkdir -p "$MENU_DIR"
cat >"$MENU_DIR/$FILE" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Raxxla Hunter
GenericName=Elite Dangerous journal dashboard
Comment=Open the Raxxla Hunter dashboard in your browser
Exec=$APP_DIR/raxxla-launcher.sh
Path=$APP_DIR
Icon=$APP_DIR/static/icons/icon-256.png
Terminal=false
Categories=Game;
Keywords=elite;dangerous;raxxla;journal;exploration;
StartupNotify=true
EOF
chmod +x "$MENU_DIR/$FILE"

if [ -d "$DESKTOP_DIR" ]; then
  cp "$MENU_DIR/$FILE" "$DESKTOP_DIR/$FILE"
  chmod +x "$DESKTOP_DIR/$FILE"
  # GNOME/Cinnamon refuse to launch a desktop icon that isn't marked trusted.
  command -v gio >/dev/null && gio set "$DESKTOP_DIR/$FILE" metadata::trusted true 2>/dev/null || true
  touch "$DESKTOP_DIR/$FILE"
fi

command -v update-desktop-database >/dev/null && update-desktop-database "$MENU_DIR" || true

echo "Installed:"
echo "  $MENU_DIR/$FILE"
[ -f "$DESKTOP_DIR/$FILE" ] && echo "  $DESKTOP_DIR/$FILE"
exit 0
