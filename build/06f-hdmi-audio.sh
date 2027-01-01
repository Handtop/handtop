#!/bin/bash
# HDMI audio: build the H616/H700 audio hub driver (three snd_soc_sunxi_*.ko), which ROCKNIX
# disabled at its 6.19 kernel. ROCKNIX's device trees still describe the hardware, so nothing on
# the boot partition changes. See docs/kernel.md and build/kernel/hdmi-audio/README.md.
#
# Needs the ROCKNIX kernel tree built by 06b-cedrus.sh (same tree, so symbol versions match).
# The driver is built out of tree; ROCKNIX's .config stays as it is.
set -euo pipefail
source "$(dirname "$0")/config.sh"
source "$(dirname "$0")/lib/chroot.sh"
trap chroot_umount EXIT
assert_rootfs

K="$WORK/kernel"
T="$K/linux-$LINUX_VERSION-rocknix-$ROCKNIX_VERSION"
P="$TOP/build/kernel/hdmi-audio"
export ARCH=arm64 CROSS_COMPILE="$K/gcc15/bin/aarch64-none-linux-gnu-"
[ -f "$T/Module.symvers" ] || die "kernel tree $T not built: run 06b-cedrus.sh first"
[ -s "$K/rocknix.versions" ] || die "$K/rocknix.versions missing: run 06b-cedrus.sh first"
[ ! -e "$T/sound/soc/sunxi_v2" ] || die "ROCKNIX's kernel has the audio hub driver again: drop this step"
grep -q "allwinner,sunxi-snd-plat-ahub" "$T/arch/arm64/boot/dts/allwinner/sun50i-h616.dtsi" \
  || die "ROCKNIX's device tree no longer describes the audio hub (its patch 0204)"

# 1. Source: only the driver's own directory out of the upstream patch (its Kconfig and Makefile
# hooks into sound/soc are not needed out of tree), then our patch.
S="$K/hdmi-audio"
[ ! -e "$S" ] || safe_rm -r "$S"
mkdir -p "$S"
sed -n '/^diff .*\/sunxi_v2\/drv_hdmi\.h$/,$p' "$P/2411-sound-soc-add-sunxi_v2-for-h616-ahub.patch" \
  | patch -d "$S" -p1 -s --forward --fuzz=0
M="$S/sound/soc/sunxi_v2"
patch -d "$M" -p1 -s --forward --fuzz=0 < "$P/0001-rates-and-playback-only.patch"
patch -d "$M" -p1 -s --forward --fuzz=0 < "$P/0002-ahub-provider-lifetime.patch"
patch -d "$M" -p1 -s --forward --fuzz=0 < "$P/0003-ahub-pcm-order.patch"
patch -d "$M" -p1 -s --forward --fuzz=0 < "$P/0004-ahub-sleep.patch"

# 2. Build
make -C "$T" -s M="$M" CONFIG_SND_SOC_SUNXI_AHUB_DAM=m CONFIG_SND_SOC_SUNXI_AHUB=m \
  CONFIG_SND_SOC_SUNXI_MACH=m KCFLAGS=-Wno-missing-prototypes modules
KO=()
for m in ahub_dam ahub machine; do
  [ -f "$M/snd_soc_sunxi_$m.ko" ] || die "snd_soc_sunxi_$m.ko was not built"
  KO+=("$M/snd_soc_sunxi_$m.ko")
done

# 3. Same kernel interface as ROCKNIX's modules (as for the others)
stock=$(find "$ROCKNIX_EX/modules/$KVER" -type f -name '*.ko*' -print -quit)
want=$(/sbin/modinfo -F vermagic "$stock")
for m in "${KO[@]}"; do
  versions=$(/sbin/modprobe --dump-modversions "$m")
  [ -n "$versions" ] || die "$m has no symbol versions"
  bad=$(awk 'NR==FNR{r[$2]=$1; next} ($2 in r) && r[$2]!=$1' "$K/rocknix.versions" - <<< "$versions")
  [ -z "$bad" ] || die "$m: symbol version mismatch against the ROCKNIX kernel: $bad"
  actual=$(/sbin/modinfo -F vermagic "$m")
  [ -n "$want" ] && [ "$actual" = "$want" ] || die "vermagic mismatch: $m"
done

# 4. Install. udev loads them at boot through their device tree aliases.
install -m644 -D -t "$ROOTFS/usr/lib/modules/$KVER/extra" "${KO[@]}"
chroot_mount
in_chroot "depmod -a $KVER"
for c in snd-plat-ahub_dam snd-plat-ahub snd-mach; do
  grep -q "^alias of:.*allwinner,sunxi-$c " "$ROOTFS/usr/lib/modules/$KVER/modules.alias" \
    || die "no module alias for allwinner,sunxi-$c"
done
echo "HDMI audio modules installed ($want)."
