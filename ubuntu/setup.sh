#!/bin/bash
# One-time setup for Ubuntu: creates a private Python environment in .venv and adds
# "Spectro Demo" and "Spectro Simple" to the applications menu.
# Run from a terminal:  ./setup.sh
set -e
cd "$(dirname "$(readlink -f "$0")")"
HERE="$PWD"

if ! python3 -c "import venv, ensurepip" 2>/dev/null; then
    echo "Installing python3-venv (needs your password)…"
    sudo apt-get install -y python3-venv
fi
# Qt's X11 plugin needs libxcb-cursor0 (harmless if you're on Wayland).
if ! dpkg -s libxcb-cursor0 >/dev/null 2>&1; then
    echo "Installing libxcb-cursor0 (needs your password)…"
    sudo apt-get install -y libxcb-cursor0
fi

if [ ! -x .venv/bin/python ]; then
    echo "Creating Python environment (takes a couple of minutes)…"
    python3 -m venv .venv
fi
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

APPS="$HOME/.local/share/applications"
mkdir -p "$APPS"
for app in "Spectro Demo:spectro_gui.py:Live spectrometer: blackbody radiation lessons" \
           "Spectro Simple:spectro_simple.py:Live spectrometer viewer"; do
    IFS=: read -r name script comment <<< "$app"
    file="$APPS/$(echo "$name" | tr 'A-Z ' 'a-z-').desktop"
    cat > "$file" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$name
Comment=$comment
Exec="$HERE/.venv/bin/python" "$HERE/$script"
Path=$HERE
Icon=applications-science
Terminal=false
Categories=Education;Science;
DESKTOP
    echo "Added $name to the applications menu."
done

for dev in /dev/video*; do
    if [ -e "$dev" ] && [ ! -r "$dev" ]; then
        echo
        echo "You can't read $dev yet. Run:  sudo usermod -aG video $USER"
        echo "then log out and back in."
        break
    fi
done
echo
echo "Done. Start it from the applications menu, or with ./spectro-demo.sh"
