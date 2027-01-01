#!/bin/bash
# Tests the boot setup with a fake mixer, profile command and sysfs.
set -euo pipefail
source "$(dirname "$(realpath "$0")")/../build/config.sh"
mkdir -p "$WORK"
T="$(mktemp -d "$WORK/test-hwinit.XXXXXX")"
trap 'safe_rm -r "$T"' EXIT
SYS="$T/sys"
S="$TOP/overlay/usr/local/sbin/rg35xxh-hwinit"
mkdir -p "$T/bin" "$SYS/devices/platform" "$SYS/class/leds"

cat > "$T/bin/handtop-profile" <<'EOF'
#!/bin/sh
[ "$#" = 2 ] && [ "$1" = get ] || exit 2
case "$HWINIT_TEST_PROFILE:$2" in
  missing:*) echo 'handtop-profile: no usable profile' >&2; exit 3 ;;
  *:id) echo "$HWINIT_TEST_PROFILE" ;;
  rg35xx-h:platform.leds.power|rg40xx-v:platform.leds.power) echo power ;;
  rg35xx-h:platform.leds.status|rg40xx-v:platform.leds.status|status-only:platform.leds.status) echo status ;;
  rg40xx-v:outputs.rgb_leds) echo true ;;
  rg35xx-h:outputs.rgb_leds) echo false ;;
  rg35xx-h:outputs.hdmi_5v) echo true ;;
  *) echo 'handtop-profile: no such key' >&2; exit 3 ;;
esac
EOF
printf '#!/bin/sh\nexit 0\n' > "$T/bin/rfkill"
cat > "$T/bin/amixer" <<'EOF'
#!/bin/sh
echo "$*" >> "$RG35XXH_HWINIT_SYSFS/mixer"
[ "$1" = -c ] && [ "$2" = Codec ] || exit 2
case "$HWINIT_TEST_PROFILE" in
  late) [ "$(wc -l < "$RG35XXH_HWINIT_SYSFS/mixer")" -gt 1 ] ;;
  absent) exit 1 ;;
  *) exit 0 ;;
esac
EOF
printf '#!/bin/sh\necho "$*" >> "%s/modprobe.txt"\n' "$T" > "$T/bin/modprobe"
printf '#!/bin/sh\necho "$*" >> "%s/systemctl.txt"\n' "$T" > "$T/bin/systemctl"
chmod +x "$T/bin/"*

led() {
  mkdir -p "$SYS/class/leds/$1"
  printf '9\n' > "$SYS/class/leds/$1/brightness"
}

expect() {
  local value
  value=$(cat "$SYS/class/leds/$1/brightness")
  if [ "$value" != "$2" ]; then
    printf 'FAIL  %s: expected %s, got %s\n' "$1" "$2" "$value" >&2
    exit 1
  fi
}

hwinit() {
  local profile=$1
  shift
  HWINIT_TEST_PROFILE="$profile" RG35XXH_HWINIT_SYSFS="$SYS" PATH="$T/bin:$PATH" \
    dash "$@" > "$T/out.txt" 2>&1
}

run() {
  local profile=$1
  shift
  hwinit "$profile" "$@" "$S"
}

# Only the mixer may hold up tty1. An already present codec needs no retries.
hwinit rg35xx-h "$S" codec
[ ! -e "$T/modprobe.txt" ] && [ ! -e "$T/systemctl.txt" ] || exit 1
diff -u - "$SYS/mixer" <<'EOF'
-c Codec -q sset DAC on
-c Codec -q sset DAC 100%
-c Codec -q sset Line Out 100% on
-c Codec -q sset Speaker on
EOF
: > "$SYS/mixer"
hwinit late "$S" codec
[ "$(wc -l < "$SYS/mixer")" = 5 ]
grep -Fqx -- '-c Codec -q sset Speaker on' "$SYS/mixer"
: > "$SYS/mixer"
hwinit absent "$S" codec
grep -q 'Codec' "$T/out.txt"
[ "$(wc -l < "$SYS/mixer")" -le 10 ]
: > "$SYS/mixer"
unit="$TOP/overlay/etc/systemd/system/rg35xxh-hwinit.service"
grep -Eq '^Before=.*getty@tty1\.service' "$unit"
grep -Fxq 'Type=exec' "$unit"
grep -Eq '^ExecStartPre=.*timeout .*rg35xxh-hwinit codec$' "$unit"
echo "ok    the bounded pre-login mixer step targets Codec even when it arrives late or never"

led green:power
led red:status
led rgb:kbd_backlight
run rg35xx-h -x
# With no governor or rumble nodes present, the two traced numeric writes are the LEDs.
writes=$(sed -n 's/^+ echo \([01]\)$/\1/p' "$T/out.txt")
[ "$writes" = $'1\n0' ]
expect green:power 1
expect red:status 0
expect rgb:kbd_backlight 9
echo "ok    H profile powers green on then red off and leaves RGB alone"
[ "$(cat "$T/modprobe.txt")" = handtop-hdmi-5v ]
safe_rm "$T/modprobe.txt"
echo "ok    H profile loads the HDMI 5 V module"
[ ! -e "$T/systemctl.txt" ]
echo "ok    H profile starts no stick lights"

led green:power
led red:status
led amber:power
run missing
expect green:power 1
expect red:status 0
expect amber:power 9
expect rgb:kbd_backlight 9
[ "$(wc -l < "$T/out.txt")" = 1 ]
grep -Fqx 'rg35xxh-hwinit: profile unavailable, using RG35XX H LED defaults' "$T/out.txt"
echo "ok    missing profile keeps the exact legacy paths and logs once"

safe_rm -r "$SYS/class/leds/green:power" "$SYS/class/leds/red:status"
led blue:status
led white:kbd_backlight
led orange:backlight
run rg40xx-v
expect amber:power 1
expect blue:status 0
expect rgb:kbd_backlight 0
expect white:kbd_backlight 9
expect orange:backlight 9
echo "ok    profile selects power and status by function and switches off RGB"
grep -Fqx -- '--no-block start handtop-stick-lights.service' "$T/systemctl.txt"
echo "ok    then the stick lights come on as chosen, without waiting for them"

led green:power
led red:status
led amber:power
led blue:status
led rgb:kbd_backlight
run status-only
expect green:power 9
expect amber:power 9
expect red:status 0
expect blue:status 0
expect rgb:kbd_backlight 9
[ ! -s "$T/out.txt" ]
echo "ok    missing LED keys on a usable profile leave those functions alone"
[ ! -e "$T/modprobe.txt" ]
echo "ok    no other profile loads the HDMI 5 V module"

led red:status
led blue:status
run schema1
expect green:power 9
expect red:status 9
expect amber:power 9
expect blue:status 9
expect rgb:kbd_backlight 9
[ ! -s "$T/out.txt" ]
echo "ok    a usable profile without LED keys writes no LEDs"
[ ! -s "$SYS/mixer" ]
echo "ok    optional boot work never changes the mixer after login"
