#!/bin/bash
# HDMI 5 V on battery: build Handtop's own module (build/kernel/hdmi-5v/), which feeds the HDMI
# port from the power chip's booster. rg35xxh-hwinit loads it on the models whose profile says so.
# See docs/kernel.md and docs/hardware-safety.md (6.4).
#
# Needs the ROCKNIX kernel tree built by 06b-cedrus.sh (same tree, so symbol versions match).
set -euo pipefail
source "$(dirname "$0")/config.sh"
assert_rootfs

K="$WORK/kernel"
T="$K/linux-$LINUX_VERSION-rocknix-$ROCKNIX_VERSION"
export ARCH=arm64 CROSS_COMPILE="$K/gcc15/bin/aarch64-none-linux-gnu-"
[ -f "$T/Module.symvers" ] || die "kernel tree $T not built: run 06b-cedrus.sh first"
[ -f "$K/rocknix.versions" ] || die "$K/rocknix.versions missing: run 06b-cedrus.sh first"
DTSI="$T/arch/arm64/boot/dts/allwinner/sun50i-h700-anbernic-rg35xx-2024.dts"
grep -q 'regulator-name = "boost"' "$DTSI" || die "ROCKNIX's device tree has no booster named boost any more"
if grep "hdmi-pwr-supply" "$T/arch/arm64/boot/dts/allwinner/"sun50i-h700-anbernic-*.dts* >/dev/null; then
  die "ROCKNIX's device tree feeds the HDMI port itself now: check whether this step is still needed"
elif [ "$?" != 1 ]; then
  die "could not check the H700 device trees for an HDMI supply"
fi

M="$K/hdmi-5v"
[ ! -e "$M" ] || safe_rm -r "$M"
mkdir -p "$M"
cp "$TOP/build/kernel/hdmi-5v/"{handtop-hdmi-5v.c,logic.h} "$M/"
cat > "$M/Makefile" <<'MK'
obj-m := handtop-hdmi-5v.o
# Keep paths in kernel diagnostics relative to the corresponding source tree.
ccflags-y += -ffile-prefix-map=$(srctree)=. -ffile-prefix-map=$(src)=.
MK
make -C "$T" -s M="$M" modules
KO="$M/handtop-hdmi-5v.ko"

# Same kernel interface as ROCKNIX's modules, as for the others. ROCKNIX's modules use only some of
# its imports; the kernel checks the rest when loading it.
versions=$(/sbin/modprobe --dump-modversions "$KO")
[ -n "$versions" ] || die "handtop-hdmi-5v.ko has no symbol versions"
bad=$(awk 'NR==FNR { r[$2]=$1; next } ($2 in r) && r[$2]!=$1' "$K/rocknix.versions" - <<< "$versions")
[ -z "$bad" ] || die "symbol version mismatch against the ROCKNIX kernel: $bad"
want="$(/sbin/modinfo -F vermagic "$(find "$ROCKNIX_EX/modules/$KVER" -name '*.ko*' -print -quit)")"
[ -n "$want" ] && [ "$(/sbin/modinfo -F vermagic "$KO")" = "$want" ] || die "vermagic mismatch"

install -D -m644 "$KO" "$ROOTFS/usr/lib/modules/$KVER/extra/handtop-hdmi-5v.ko"
/sbin/depmod -b "$ROOTFS" "$KVER"
echo "HDMI 5 V module installed ($want)."
