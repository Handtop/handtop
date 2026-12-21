#!/bin/bash
# Cross-compile the volume / brightness pop-up (src/osd) and the Christmas snow (src/seasonal), both
# plain C Wayland clients, for arm64 on the build host, using the rootfs as sysroot. Needs: gcc-aarch64-linux-gnu, pkg-config and
# wayland-scanner (libwayland-bin) on the host.
set -euo pipefail
source "$(dirname "$0")/config.sh"
source "$(dirname "$0")/lib/chroot.sh"
trap chroot_umount EXIT

TEMP_PKGS="libwayland-dev wayland-protocols"
OUT="$WORK/src/osd"
OUT_SEASONAL="$WORK/src/seasonal"    # next to $OUT: its Makefile uses ../osd/protocol

# Install the headers and crt files even when rebuilding against an older rootfs.
chroot_mount
in_chroot "apt-get update -qq && apt-get install -y -qq --no-install-recommends libc6-dev $TEMP_PKGS"
chroot_umount

[ -e "$OUT" ] && safe_rm -r "$OUT"
[ -e "$OUT_SEASONAL" ] && safe_rm -r "$OUT_SEASONAL"
mkdir -p "$OUT" "$OUT_SEASONAL"
rsync -a --exclude gen --exclude rg35xxh-osd "$TOP/src/osd/" "$OUT/"
rsync -a --exclude gen --exclude handtop-seasonal --exclude tests "$TOP/src/seasonal/" "$OUT_SEASONAL/"
make -C "$OUT" -s CC=aarch64-linux-gnu-gcc SYSROOT="$ROOTFS" LDFLAGS=-s
make -C "$OUT_SEASONAL" -s CC=aarch64-linux-gnu-gcc SYSROOT="$ROOTFS" LDFLAGS=-s
for b in "$OUT/rg35xxh-osd" "$OUT_SEASONAL/handtop-seasonal"; do
  file "$b" | grep -q 'ARM aarch64' || { echo "Build did not produce an arm64 binary: $b" >&2; exit 1; }
done
install -Dm755 "$OUT/rg35xxh-osd" "$ROOTFS/usr/local/bin/rg35xxh-osd"
install -Dm755 "$OUT_SEASONAL/handtop-seasonal" "$ROOTFS/usr/local/bin/handtop-seasonal"

chroot_mount
# libc6-dev stays because the shipped build-essential depends on it.
in_chroot "apt-get purge -y -qq $TEMP_PKGS && apt-get autoremove -y -qq --purge && apt-get clean"
safe_rm -r "$ROOTFS"/var/lib/apt/lists/*
mkdir -p "$ROOTFS/var/lib/apt/lists/partial"
for b in rg35xxh-osd handtop-seasonal; do
  in_chroot "ldd /usr/local/bin/$b | grep -q 'not found' && exit 1 || true"
done
echo "rg35xxh-osd and handtop-seasonal installed."
