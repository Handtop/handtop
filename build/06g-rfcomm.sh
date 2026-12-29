#!/bin/bash
# Build the kernel's RFCOMM socket layer for Bluetooth headset call signalling.
# ROCKNIX leaves RFCOMM out. Use its kernel tree from 06b and leave its config alone.
set -euo pipefail
source "$(dirname "$0")/config.sh"
assert_rootfs

K="$WORK/kernel"
T="$K/linux-$LINUX_VERSION-rocknix-$ROCKNIX_VERSION"
export ARCH=arm64 CROSS_COMPILE="$K/gcc15/bin/aarch64-none-linux-gnu-"
[ -s "$T/Module.symvers" ] || die "kernel tree $T not built: run 06b-cedrus.sh first"
[ -s "$K/rocknix.versions" ] || die "$K/rocknix.versions missing or empty: run 06b-cedrus.sh first"
grep -Fxq '# CONFIG_BT_RFCOMM is not set' "$K/rocknix.config" \
  || die "ROCKNIX's RFCOMM setting changed: check whether RFCOMM is now built in or a module"
grep -Fxq 'CONFIG_BT_BREDR=y' "$K/rocknix.config" \
  || die "RFCOMM needs ROCKNIX's Bluetooth BR/EDR support"

# The kernel's RFCOMM Makefile pairs core.o with sock.o. BlueZ uses sockets, so omit tty.o.
M="$K/rfcomm"
mkdir -p "$M"
cp "$T/net/bluetooth/rfcomm/"{core,sock}.c "$M/"
cat > "$M/Makefile" <<'MK'
obj-m := rfcomm.o
rfcomm-y := core.o sock.o
# Keep paths in kernel diagnostics relative to the corresponding source tree.
ccflags-y += -ffile-prefix-map=$(srctree)=. -ffile-prefix-map=$(src)=.
MK
make -C "$T" -s M="$M" modules
KO="$M/rfcomm.ko"

# Compare the symbol versions that occur in ROCKNIX's shipped modules as well.
versions=$(/sbin/modprobe --dump-modversions "$KO")
[ -n "$versions" ] || die "rfcomm.ko has no symbol versions"
bad=$(awk 'NR==FNR { r[$2]=$1; next } ($2 in r) && r[$2]!=$1' "$K/rocknix.versions" - <<< "$versions")
[ -z "$bad" ] || die "symbol version mismatch against the ROCKNIX kernel: $bad"
stock=$(find "$ROCKNIX_EX/modules/$KVER" -type f -name 'bluetooth.ko*' -print -quit)
[ -n "$stock" ] || die "ROCKNIX's bluetooth.ko missing: run 02-extract-rocknix.sh first"
vermagic=$(/sbin/modinfo -F vermagic "$KO")
stock_vermagic=$(/sbin/modinfo -F vermagic "$stock")
[ -n "$vermagic" ] && [ "$vermagic" = "$stock_vermagic" ] || die "vermagic mismatch"

# Opening an RFCOMM socket requests bt-proto-3. Index the target modules without loading them.
install -D -m644 "$KO" "$ROOTFS/usr/lib/modules/$KVER/extra/rfcomm.ko"
/sbin/depmod -b "$ROOTFS" "$KVER"
grep -Fxq 'alias bt-proto-3 rfcomm' "$ROOTFS/usr/lib/modules/$KVER/modules.alias" \
  || die "rfcomm's bt-proto-3 alias missing from modules.alias"
echo "RFCOMM module installed ($vermagic)."
