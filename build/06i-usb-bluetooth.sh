#!/bin/bash
# USB Bluetooth adapters: build the kernel's own driver, which ROCKNIX leaves out
# (build/kernel/usb-bluetooth/config.txt), and add the firmware Realtek's adapters load
# (build/kernel/usb-bluetooth/firmware.txt). See docs/usb-bluetooth.md and docs/kernel.md.
#
# Needs the ROCKNIX kernel tree built by 06b-cedrus.sh (same tree, so symbol versions match).
# Use ROCKNIX's patched sources out of tree and leave its .config as it is.
set -euo pipefail
source "$(dirname "$0")/config.sh"
source "$(dirname "$0")/lib/chroot.sh"
trap chroot_umount EXIT
assert_rootfs

K="$WORK/kernel"
T="$K/linux-$LINUX_VERSION-rocknix-$ROCKNIX_VERSION"
P="$TOP/build/kernel/usb-bluetooth"
export ARCH=arm64 CROSS_COMPILE="$K/gcc15/bin/aarch64-none-linux-gnu-"
[ -s "$T/Module.symvers" ] || die "kernel tree $T not built: run 06b-cedrus.sh first"
[ -s "$K/rocknix.versions" ] || die "$K/rocknix.versions missing or empty: run 06b-cedrus.sh first"

# 1. The options: none of them may be on in ROCKNIX's kernel, and what the driver builds on must be.
options=$(sed 's/#.*//; /^[[:space:]]*$/d' "$P/config.txt")
mapfile -t OPTS <<< "$options"
# The module names and the generic USB alias alone don't prove vendor support.
required=("CONFIG_BT_HCIBTUSB=m" "CONFIG_BT_HCIBTUSB_BCM=y" "CONFIG_BT_HCIBTUSB_MTK=y"
          "CONFIG_BT_HCIBTUSB_RTL=y" "CONFIG_BT_BCM=m" "CONFIG_BT_INTEL=m" "CONFIG_BT_MTK=m")
[ "${#OPTS[@]}" = "${#required[@]}" ] || die "$P/config.txt: unexpected option count"
for o in "${required[@]}"; do
  grep -Fxq "$o" <<< "$options" || die "$P/config.txt: missing $o"
  if grep "^${o%=*}=" "$K/rocknix.config" >/dev/null; then
    die "ROCKNIX's kernel has ${o%=*} now: check whether this step is still needed"
  elif [ "$?" != 1 ]; then
    die "could not check $K/rocknix.config"
  fi
done
for o in CONFIG_BT=m CONFIG_BT_RTL=m; do
  grep -Fxq "$o" "$K/rocknix.config" || die "ROCKNIX's kernel no longer has $o, which the driver needs"
done

# 2. The driver and its helpers for each chip maker (Realtek's, btrtl, is ROCKNIX's)
M="$K/usb-bluetooth"
[ ! -e "$M" ] || safe_rm -r "$M"
mkdir -p "$M"
cp "$T/drivers/bluetooth/"{btusb,btintel,btbcm,btmtk}.c "$T/drivers/bluetooth/"{btintel,btbcm,btmtk,btrtl}.h "$M/"
cat > "$M/Makefile" <<'MK'
obj-m := btusb.o btintel.o btbcm.o btmtk.o
# Keep paths in kernel diagnostics relative to the corresponding source tree.
ccflags-y += -ffile-prefix-map=$(srctree)=. -ffile-prefix-map=$(src)=.
MK
# What the options are to the C code (the kernel's own come from ROCKNIX's .config)
for o in "${OPTS[@]}"; do
  case "$o" in *=m) echo "#define ${o%=*}_MODULE 1" ;; *) echo "#define ${o%=*} 1" ;; esac
done > "$M/options.h"

# 3. Build
make -C "$T" -s M="$M" KCFLAGS="-include $M/options.h" modules
KO=("$M"/*.ko)
"${CROSS_COMPILE}strip" --strip-debug "${KO[@]}"
want=$(sed -n 's|^extra/usb-bluetooth/||p' "$TOP/build/pkg/modules.txt" | sort)
built=$(printf '%s\n' "${KO[@]##*/}" | sort)
[ "$want" = "$built" ] || die "built modules differ from build/pkg/modules.txt"

# 4. Same kernel interface as ROCKNIX's modules (as for the others)
stock=$(find "$ROCKNIX_EX/modules/$KVER" -type f -name 'bluetooth.ko*' -print -quit)
[ -n "$stock" ] || die "ROCKNIX's bluetooth.ko missing: run 02-extract-rocknix.sh first"
vermagic=$(/sbin/modinfo -F vermagic "$stock")
for m in "${KO[@]}"; do
  versions=$(/sbin/modprobe --dump-modversions "$m")
  [ -n "$versions" ] || die "$m has no symbol versions"
  bad=$(awk 'NR==FNR { r[$2]=$1; next } ($2 in r) && r[$2]!=$1' "$K/rocknix.versions" - <<< "$versions")
  [ -z "$bad" ] || die "$m: symbol version mismatch against the ROCKNIX kernel: $bad"
  actual=$(/sbin/modinfo -F vermagic "$m")
  [ -n "$vermagic" ] && [ "$actual" = "$vermagic" ] || die "vermagic mismatch: $m"
done

# 5. Keep the verified Debian archive across builds. A newer backport can
# change both the firmware bytes and the licence under the same filenames.
version=20261124-1~bpo13+1
sha=90d8823e68334d25f9f95687d9ade80ae7323c4f4be0bd047d8f7f6a24189d4a
cache="$WORK/download/firmware-realtek_${version}_all.deb"
FW="$ROOTFS/usr/lib/firmware/$KVER"
D="$ROOTFS/tmp/usb-bluetooth"
files=$(sed 's/#.*//; /^[[:space:]]*$/d' "$P/firmware.txt")
[ -n "$files" ] || die "empty firmware list"
mapfile -t FILES <<< "$files"
[ ! -e "$D" ] || safe_rm -r "$D"
mkdir -p "$D/x" "$WORK/download"
chroot_mount
deb="$cache"
if [ ! -f "$cache" ]; then
  in_chroot "timeout 300 apt-get update -qq" || die "apt-get update failed (needed for the adapters' firmware)"
  in_chroot "cd /tmp/usb-bluetooth && timeout 300 apt-get download -qq firmware-realtek=$version" \
    || die "can't download firmware-realtek $version: restore the verified package at $cache"
  debs=("$D"/firmware-realtek_*.deb)
  [ "${#debs[@]}" = 1 ] && [ -f "${debs[0]}" ] || die "expected one firmware-realtek package in $D"
  deb="${debs[0]}"
fi
echo "$sha  $deb" | sha256sum -c --quiet - || die "checksum mismatch: $deb"
actual=$(dpkg-deb -f "$deb" Version)
[ "$actual" = "$version" ] || die "expected firmware-realtek $version in $deb"
[ "$deb" = "$cache" ] || mv -T "$deb" "$cache"
dpkg-deb -x "$cache" "$D/x"
[ ! -e "$FW" ] || safe_rm -r "$FW"
mkdir -p "$FW/licenses"
install -m644 "$P/btmtk-ISC" "$FW/licenses/btmtk-ISC"
gzip -9n < "$D/x/usr/share/doc/firmware-realtek/copyright" > "$FW/licenses/firmware-realtek.gz"
chmod 644 "$FW/licenses/firmware-realtek.gz"
for f in "${FILES[@]}"; do
  [ -s "$D/x/usr/lib/firmware/$f" ] || die "firmware-realtek has no $f any more: update $P/firmware.txt"
  install -D -m644 "$D/x/usr/lib/firmware/$f" "$FW/$f"         # follows Debian's links
done
safe_rm -r "$D"

# 6. The modules. udev loads them when an adapter is plugged in.
install -m644 -D -t "$ROOTFS/usr/lib/modules/$KVER/extra/usb-bluetooth" "${KO[@]}"
in_chroot "depmod -a $KVER"
grep -Eq '^alias usb:v\*p\*d\*dcE0dsc01dp01ic\*isc\*ip\*in\* btusb$' "$ROOTFS/usr/lib/modules/$KVER/modules.alias" \
  || die "no module alias for USB Bluetooth adapters"
echo "USB Bluetooth: ${#KO[@]} modules ($vermagic), ${#FILES[@]} firmware files (firmware-realtek $version)."
