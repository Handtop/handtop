#!/bin/bash
# Cross-compile BlueZ's mpris-proxy (headphone buttons to players) from a newer release than Debian's,
# unchanged, for its --index option: Debian's 5.82 registers players with one Bluetooth adapter only.
# Without a player there, headphones on the other adapter send no "next" or "previous". See docs/desktop.md.
# Needs: gcc-aarch64-linux-gnu, pkg-config on the host.
set -euo pipefail
source "$(dirname "$0")/config.sh"
source "$(dirname "$0")/lib/chroot.sh"
trap chroot_umount EXIT

SRC="$WORK/src/bluez-mpris-proxy"
DEV_PKGS="libdbus-1-dev libglib2.0-dev"

[ -e "$SRC" ] && safe_rm -r "$SRC"
mkdir -p "$(dirname "$SRC")"
git clone -q --depth 1 -b "$MPRIS_PROXY_VERSION" https://github.com/bluez/bluez.git "$SRC" 2>/dev/null
[ "$(git -C "$SRC" rev-parse HEAD)" = "$MPRIS_PROXY_COMMIT" ] || die "BlueZ $MPRIS_PROXY_VERSION is not commit $MPRIS_PROXY_COMMIT"

# Temporary build dependencies inside the rootfs (removed again at the end).
chroot_mount
in_chroot "apt-get update -qq && apt-get install -y -qq --no-install-recommends $DEV_PKGS"
chroot_umount

export PKG_CONFIG_SYSROOT_DIR="$ROOTFS"
export PKG_CONFIG_LIBDIR="$ROOTFS/usr/lib/aarch64-linux-gnu/pkgconfig:$ROOTFS/usr/share/pkgconfig"
CFLAGS=$(pkg-config --cflags dbus-1 glib-2.0)
LIBS=$(pkg-config --libs dbus-1 glib-2.0)
(cd "$SRC" && aarch64-linux-gnu-gcc --sysroot="$ROOTFS" -O2 -Wall -fstack-protector-strong -D_FORTIFY_SOURCE=2 -s \
  -DVERSION="\"$MPRIS_PROXY_VERSION\"" -I. $CFLAGS -o mpris-proxy tools/mpris-proxy.c \
  gdbus/{mainloop,watch,object,client,polkit}.c -Wl,-z,relro,-z,now,--as-needed $LIBS)
file "$SRC/mpris-proxy" | grep -q 'ARM aarch64' || die "the build did not produce an arm64 program"
install -D -m755 -o root -g root "$SRC/mpris-proxy" "$ROOTFS/usr/local/bin/handtop-mpris-proxy"

chroot_mount
in_chroot "apt-get purge -y -qq $DEV_PKGS && apt-get autoremove -y -qq --purge && apt-get clean"
safe_rm -r "$ROOTFS"/var/lib/apt/lists/*
mkdir -p "$ROOTFS/var/lib/apt/lists/partial"
in_chroot "handtop-mpris-proxy --help" | grep -q -- '--index' || die "handtop-mpris-proxy does not run, or has no --index"
echo "mpris-proxy $MPRIS_PROXY_VERSION installed."
