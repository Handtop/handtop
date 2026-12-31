#!/bin/bash
# USB Bluetooth adapters: build the kernel's own driver, which ROCKNIX leaves out
# (build/kernel/usb-bluetooth/config.txt), and add the firmware Realtek's adapters load
# (build/kernel/usb-bluetooth/firmware.txt). See docs/usb-bluetooth.md and docs/kernel.md.
#
# Needs the ROCKNIX kernel tree built by 06b-cedrus.sh (same tree, so symbol versions match).
# The driver is built out of tree, unchanged; ROCKNIX's .config stays as it is.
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
mapfile -t OPTS < <(sed 's/#.*//; /^[[:space:]]*$/d' "$P/config.txt")
for o in "${OPTS[@]}"; do
  [[ $o =~ ^CONFIG_[A-Za-z0-9_]+=[my]$ ]] || die "$P/config.txt: not an option: $o"
  ! grep -q "^${o%=*}=" "$K/rocknix.config" \
    || die "ROCKNIX's kernel has ${o%=*} now: check whether this step is still needed"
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
[ "$want" = "$(printf '%s\n' "${KO[@]##*/}" | sort)" ] || die "built modules differ from build/pkg/modules.txt"

# 4. Same kernel interface as ROCKNIX's modules (as for the others)
stock=$(find "$ROCKNIX_EX/modules/$KVER" -type f -name 'bluetooth.ko*' -print -quit)
[ -n "$stock" ] || die "ROCKNIX's bluetooth.ko missing: run 02-extract-rocknix.sh first"
vermagic=$(/sbin/modinfo -F vermagic "$stock")
for m in "${KO[@]}"; do
  versions=$(/sbin/modprobe --dump-modversions "$m")
  [ -n "$versions" ] || die "$m has no symbol versions"
  bad=$(awk 'NR==FNR { r[$2]=$1; next } ($2 in r) && r[$2]!=$1' "$K/rocknix.versions" - <<< "$versions")
  [ -z "$bad" ] || die "$m: symbol version mismatch against the ROCKNIX kernel: $bad"
  [ "$(/sbin/modinfo -F vermagic "$m")" = "$vermagic" ] || die "vermagic mismatch: $m"
done

# 5. The firmware, out of Debian's package (apt checks its signature)
FW="$ROOTFS/usr/lib/firmware/$KVER"
D="$ROOTFS/tmp/usb-bluetooth"
[ ! -e "$D" ] || safe_rm -r "$D"
[ ! -e "$FW" ] || safe_rm -r "$FW"
mkdir -p "$D/x" "$FW/licenses"
chroot_mount
in_chroot "apt-get update -qq" || die "apt-get update failed (needed for the adapters' firmware)"
in_chroot "cd /tmp/usb-bluetooth && apt-get download -qq -t $DEBIAN_SUITE-backports firmware-realtek" \
  || die "can't download firmware-realtek"
debs=("$D"/firmware-realtek_*.deb)
[ "${#debs[@]}" = 1 ] && [ -f "${debs[0]}" ] || die "expected one firmware-realtek package in $D"
dpkg-deb -x "${debs[0]}" "$D/x"
gzip -9n < "$D/x/usr/share/doc/firmware-realtek/copyright" > "$FW/licenses/firmware-realtek.gz"
chmod 644 "$FW/licenses/firmware-realtek.gz"
mapfile -t FILES < <(sed 's/#.*//; /^[[:space:]]*$/d' "$P/firmware.txt")
for f in "${FILES[@]}"; do
  [ -s "$D/x/usr/lib/firmware/$f" ] || die "firmware-realtek has no $f any more: update $P/firmware.txt"
  install -D -m644 "$D/x/usr/lib/firmware/$f" "$FW/$f"         # follows Debian's links
done
version=$(dpkg-deb -f "${debs[0]}" Version)
safe_rm -r "$D"

# 6. The modules. udev loads them when an adapter is plugged in.
install -m644 -D -t "$ROOTFS/usr/lib/modules/$KVER/extra/usb-bluetooth" "${KO[@]}"
in_chroot "depmod -a $KVER"
grep -Eq '^alias usb:v\*p\*d\*dcE0dsc01dp01ic\*isc\*ip\*in\* btusb$' "$ROOTFS/usr/lib/modules/$KVER/modules.alias" \
  || die "no module alias for USB Bluetooth adapters"
echo "USB Bluetooth: ${#KO[@]} modules ($vermagic), ${#FILES[@]} firmware files (firmware-realtek $version)."
