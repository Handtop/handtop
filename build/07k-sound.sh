#!/bin/bash
# Install Sound. The launcher, WirePlumber's scripts and the test sound come from the overlay.
set -euo pipefail
source "$(dirname "$(realpath "$0")")/config.sh"
assert_rootfs
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$TOP/src/sound" python3 -m pytest -q -p no:cacheprovider \
  "$TOP/src/sound/tests" --ignore="$TOP/src/sound/tests/test_app.py"

lib="$ROOTFS/usr/local/lib/handtop-sound"
[ ! -e "$lib" ] || safe_rm -r "$lib"
install -d -m755 -o root -g root "$lib"
rsync -a --chown=root:root --chmod=D755,F644 --exclude __pycache__ "$TOP/src/sound/handtop_sound" "$lib/"
install -D -m644 -o root -g root "$TOP/overlay/usr/local/share/rg35xxh/icons/app-sound.png" \
  "$ROOTFS/usr/local/share/icons/hicolor/scalable/apps/handtop-sound.png"
echo "Sound installed."
