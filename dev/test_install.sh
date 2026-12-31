#!/usr/bin/env bash
# Tests of install.sh / uninstall.sh without root and without Ubuntu: a fake root in a temp folder
# (METEORLINK_ROOT), a fake home, and stub commands first in the PATH (apt-get, dpkg-query, systemctl, loginctl,
# nmcli, git, make, cmake, sudo...). The stubs keep a small state (which unit is enabled, which package is
# installed...) so that a second run sees what the first one did. Nothing outside the temp folder is touched: the
# fake sudo refuses any real file command whose path is outside it.
#   dev/test_install.sh          run everything, exit code 1 at the first failed scenario list
#   KEEP=1 dev/test_install.sh   keep the temp folder (its path is printed) to look at the outputs
# Works with the bash 3.2 of macOS. What it cannot tell: whether the real commands of Ubuntu 26.04 accept these
# arguments and answer in the format the checks expect (see install/README.md, "What was tested").
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d "${TMPDIR:-/tmp}/meteorlink-test.XXXXXX")"
T="$(cd "$T" && pwd -P)"
[ "${KEEP:-0}" = 1 ] || trap 'chmod -R u+rwx "$T" 2> /dev/null; rm -rf "$T"' EXIT
STUBS="$T/stubs"; mkdir -p "$STUBS"
PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); printf '  ok    %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf '  FAIL  %s\n' "$1"; }
is()   { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2', expected '$3')"; fi; }
has()  { if grep -qE -- "$2" "$OUT"; then ok "$1"; else bad "$1 (no '$2' in the output)"; fi; }
hasnt(){ if grep -qE -- "$2" "$OUT"; then bad "$1 ('$2' in the output)"; else ok "$1"; fi; }
yes_f(){ if [ -e "$2" ]; then ok "$1"; else bad "$1 (missing: $2)"; fi; }
no_f() { if [ -e "$2" ]; then bad "$1 (still there: $2)"; else ok "$1"; fi; }

# ------------------------------------------------------------------------------------------------------------------ #
# Stubs. Each one logs its call in $STUB_LOG and keeps its state under $STUB (inside the scenario folder).
# ------------------------------------------------------------------------------------------------------------------ #
stub() { cat > "$STUBS/$1"; chmod +x "$STUBS/$1"; }
stub sudo << 'EOF'
#!/bin/bash
echo "sudo $*" >> "$STUB_LOG"
[ "$1" != -v ] || exit 0
cmd="$1"; shift
case "$cmd" in
    python3) cat "$STUB/gps_detect" 2> /dev/null; exit 0 ;;   # install/gps_detect.py: the receivers of the scenario
    install|cp|rm|cat|test|ls|chmod|rmdir)   # real commands: only inside the test folder, and without the owner (no such user here)
        args=(); skip=0
        for a in "$@"; do
            if [ "$skip" = 1 ]; then skip=0; continue; fi
            case "$a" in -o|-g) skip=1; continue ;; /*) case "$a" in "$STUB_T"/*) ;; *) echo "ESCAPE: sudo $cmd $a" >> "$STUB_LOG"; exit 99 ;; esac ;; esac
            args+=("$a")
        done
        exec "/usr/bin/env" "$cmd" "${args[@]}" ;;
    *) [ -x "$STUB_BIN/$cmd" ] || { echo "ESCAPE: sudo $cmd is not a stub" >> "$STUB_LOG"; exit 99; }
       exec "$STUB_BIN/$cmd" "$@" ;;
esac
EOF
stub dpkg-query << 'EOF'
#!/bin/bash
for a in "$@"; do p="$a"; done
[ -e "$STUB/dpkg/$p" ] && printf 'install ok installed' || exit 1
EOF
stub apt-get << 'EOF'
#!/bin/bash
echo "apt-get $*" >> "$STUB_LOG"
mkdir -p "$STUB/dpkg"
verb="$1"; shift
for p in "$@"; do
    case "$p" in -*) continue ;; esac
    case "$verb" in
        install) touch "$STUB/dpkg/$p"
            # what the Ubuntu packages bring: a gpsd configuration with no device, the NTP pools of chrony
            if [ "$p" = gpsd ] && [ ! -e "$METEORLINK_ROOT/etc/default/gpsd" ]; then
                mkdir -p "$METEORLINK_ROOT/etc/default"
                printf 'DEVICES=""\nGPSD_OPTIONS=""\nUSBAUTO="true"\n' > "$METEORLINK_ROOT/etc/default/gpsd"
            fi
            if [ "$p" = avahi-daemon ] && [ ! -e "$METEORLINK_ROOT/etc/avahi/avahi-daemon.conf" ]; then
                mkdir -p "$METEORLINK_ROOT/etc/avahi"
                printf '# See avahi-daemon.conf(5)\n[server]\n#host-name=foo\nuse-ipv4=yes\nuse-ipv6=yes\n#allow-interfaces=eth0\n#deny-interfaces=eth1\nratelimit-burst=1000\n\n[wide-area]\nenable-wide-area=yes\n\n[publish]\n#publish-aaaa-on-ipv4=yes\n#publish-a-on-ipv6=no\n\n[reflector]\n#enable-reflector=no\n' \
                    > "$METEORLINK_ROOT/etc/avahi/avahi-daemon.conf"
            fi
            if [ "$p" = chrony ] && [ ! -e "$METEORLINK_ROOT/etc/chrony/sources.d/ubuntu-ntp-pools.sources" ]; then
                mkdir -p "$METEORLINK_ROOT/etc/chrony/sources.d" "$METEORLINK_ROOT/etc/chrony/conf.d"
                printf '# comment\npool 1.ntp.ubuntu.com iburst maxsources 1 nts prefer\npool ntp-bootstrap.ubuntu.com iburst maxsources 1 nts certset 1\n' \
                    > "$METEORLINK_ROOT/etc/chrony/sources.d/ubuntu-ntp-pools.sources"
            fi ;;
        remove) rm -f "$STUB/dpkg/$p" ;;
    esac
done
EOF
stub systemctl << 'EOF'
#!/bin/bash
scope=system; args=()
while [ $# -gt 0 ]; do
    case "$1" in --user) scope=user ;; -M) scope="machine-$2"; shift ;; -q|--now|--no-pager) ;; *) args+=("$1") ;; esac
    shift
done
verb="${args[0]}"; d="$STUB/systemd/$scope"
case "$verb" in is-enabled|is-active) ;; *) echo "systemctl($scope) ${args[*]}" >> "$STUB_LOG" ;; esac
case "$verb" in enable|mask) mkdir -p "$d" ;; esac
rc=0
for u in "${args[@]:1}"; do
    case "$u" in *.*) ;; *) u="$u.service" ;; esac
    s="$(cat "$d/$u" 2> /dev/null)"
    case "$verb" in
        is-enabled) echo "${s:-disabled}"; [ "$s" = enabled ] || rc=1 ;;
        is-active) if [ "$s" = enabled ]; then echo active; else echo inactive; rc=3; fi ;;
        enable) echo enabled > "$d/$u" ;;
        mask) echo masked > "$d/$u" ;;
        disable|unmask) rm -f "$d/$u" ;;
    esac
done
exit $rc
EOF
stub loginctl << 'EOF'
#!/bin/bash
echo "loginctl $*" >> "$STUB_LOG"
case "$1" in
    enable-linger) mkdir -p "$METEORLINK_ROOT/var/lib/systemd/linger"; touch "$METEORLINK_ROOT/var/lib/systemd/linger/$2" ;;
    disable-linger) rm -f "$METEORLINK_ROOT/var/lib/systemd/linger/$2" ;;
esac
EOF
stub git << 'EOF'
#!/bin/bash
if [ "$1" = -C ]; then dir="$2"; shift 2; fi
case "$1 ${2:-} ${3:-}" in
    "rev-parse --abbrev-ref HEAD") echo main; exit 0 ;;
    "rev-parse --short HEAD") echo abc1234; exit 0 ;;
    "remote get-url origin") cat "$dir/.git/url"; exit 0 ;;
    "status --porcelain "*) exit 0 ;;
esac
echo "git $*" >> "$STUB_LOG"
if [ "$1" = clone ]; then
    for a in "$@"; do url="${dest:-}"; dest="$a"; done
    mkdir -p "$dest/.git"; echo "$url" > "$dest/.git/url"
    mkdir -p "$dest/lib/streampu"; touch "$dest/CMakeLists.txt" "$dest/lib/streampu/CMakeLists.txt"   # FMDT
fi
EOF
stub make << 'EOF'
#!/bin/bash
echo "make $*" >> "$STUB_LOG"
dir="$2"; for a in "$@"; do last="$a"; done
if [ "$last" = basler_acquire ]; then
    [ -x "${3#PYLON_ROOT=}/bin/pylon-config" ] || { echo "make: no pylon" >&2; exit 2; }
    printf '#!/bin/sh\n' > "$dir/basler_acquire"; chmod +x "$dir/basler_acquire"
else mkdir -p "$dir/bin"; printf '#!/bin/sh\n' > "$dir/bin/fmdt-detect-opt-no-fail"; chmod +x "$dir/bin/fmdt-detect-opt-no-fail"; fi
EOF
stub cmake << 'EOF'
#!/bin/bash
echo "cmake $*" >> "$STUB_LOG"
mkdir -p "$4"
EOF
stub nmcli << 'EOF'
#!/bin/bash
# a connection = a file of $STUB/nm: autoconnect, ssid, interface, address, type, ipv4.method, wireless mode
d="$STUB/nm"
for a in "$@"; do last="$a"; done
f() { sed -n "$1p" "$d/$last" 2> /dev/null; }
case "$*" in
    "-t -f NAME,TYPE connection show") for c in "$d"/*; do [ -e "$c" ] && echo "$(basename "$c"):$(sed -n 5p "$c" | grep . || echo 802-11-wireless)"; done
        echo "Wired connection 1:802-3-ethernet"; exit 0 ;;
    "-t -f NAME connection show") for c in "$d"/*; do [ -e "$c" ] && basename "$c"; done; echo "Wired connection 1"; exit 0 ;;
    "-g 802-11-wireless.mode connection show "*) f 7 | grep . || echo ap; exit 0 ;;
    "-g connection.autoconnect,"*) sed -n 1,4p "$d/$last"; exit 0 ;;
    "-g 802-11-wireless.ssid connection show "*) f 2; exit 0 ;;
    "-g connection.interface-name connection show "*) f 3; exit 0 ;;
    "-g connection.type,ipv4.method,ipv4.addresses connection show "*)
        if [ -e "$d/$last" ]; then f 5; f 6; f 4; else printf '802-3-ethernet\nauto\n\n'; fi; exit 0 ;;
    "-t -f DEVICE,TYPE device") printf 'eth0:ethernet\neth1:ethernet\nwlan7:wifi\n'; exit 0 ;;
    "-t -f DEVICE,TYPE,STATE device")   # Ubuntu Server until its reboot: what systemd-networkd holds
        for i in eth0:ethernet eth1:ethernet wlan7:wifi; do echo "$i:$(grep -qx "${i%%:*}" "$STUB/unmanaged" 2> /dev/null && echo unmanaged || echo connected)"; done; exit 0 ;;
    "-t general permissions") echo "org.freedesktop.NetworkManager.settings.modify.system:$(cat "$STUB/nm-perm" 2> /dev/null || echo yes)"; exit 0 ;;
    "-t -f DEVICE,STATE,CONNECTION device") printf 'eth0:connected:Wired connection 1\neth1:unavailable:\nwlan7:disconnected:\n'; exit 0 ;;
    "-t -f SSID,SIGNAL,SECURITY device wifi list "*) printf 'Observatory:78:WPA2\nObservatory:40:WPA2\n:30:WPA2\nNeighbour:22:WPA3\n'; exit 0 ;;
esac
echo "nmcli $*" >> "$STUB_LOG"
case "$1 $2" in
    "connection add"|"connection modify")
        if [ "$2" = modify ]; then name="$3"; 
            ac="$(sed -n 1p "$d/$name")"; ssid="$(sed -n 2p "$d/$name")"; ifc="$(sed -n 3p "$d/$name")"; addr="$(sed -n 4p "$d/$name")"
            ty="$(sed -n 5p "$d/$name")"; meth="$(sed -n 6p "$d/$name")"; mode="$(sed -n 7p "$d/$name")"
        else ac=yes; ssid=""; ifc=""; addr=""; ty=""; meth=""; mode=""; fi
        while [ $# -gt 1 ]; do
            case "$1" in con-name) name="$2" ;; ssid) ssid="$2" ;; ifname) ifc="$2" ;; ipv4.addresses) addr="$2" ;; ipv4.method) meth="$2" ;;
                802-11-wireless.mode) mode="$2" ;; type) case "$2" in wifi) ty=802-11-wireless ;; ethernet) ty=802-3-ethernet ;; esac ;; esac; shift
        done
        mkdir -p "$d"; printf '%s\n%s\n%s\n%s\n%s\n%s\n%s\n' "$ac" "$ssid" "$ifc" "$addr" "$ty" "$meth" "$mode" > "$d/$name" ;;
    "connection delete") rm -f "$d/$3" ;;
esac
EOF
stub iw << 'EOF'
#!/bin/bash
# the country of the radio: $STUB/regdom (00: none), as "iw reg get" shows it; "iw reg set" is logged and writes it
case "$*" in
    "reg get") printf 'global\ncountry %s: DFS-UNSET\n\t(2402 - 2472 @ 40), (6, 20), (N/A)\n\nphy#0\ncountry 99: DFS-UNSET\n' "$(cat "$STUB/regdom" 2> /dev/null || echo 00)" ;;
    "reg set "*) echo "iw $*" >> "$STUB_LOG"; echo "$3" > "$STUB/regdom" ;;
esac
EOF
stub ip << 'EOF'
#!/bin/bash
# the addresses of the machine: eth0 on the box, the access point once it exists
[ "$*" = "-o -4 addr show" ] || exit 0
printf '1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever\n2: eth0    inet 192.168.1.50/24 brd 192.168.1.255 scope global eth0\\       valid_lft forever\n'
[ ! -e "$STUB/nm/meteorlink-ap" ] || printf '4: wlan7    inet 10.42.0.1/24 brd 10.42.0.255 scope global wlan7\\       valid_lft forever\n'
EOF
stub id << 'EOF'
#!/bin/bash
if [ "$1" = -u ] && [ -n "${STUB_UID:-}" ]; then echo "$STUB_UID"; exit 0; fi
if [ "$1" = -nG ]; then echo "$(/usr/bin/id -nG) $(cat "$STUB/groups" 2> /dev/null)"; exit 0; fi
exec /usr/bin/id "$@"
EOF
stub netplan << 'EOF'
#!/bin/bash
echo "netplan $*" >> "$STUB_LOG"
if grep -qx yes "$STUB/netplan-bad" 2> /dev/null; then echo "Invalid YAML" >&2; exit 78; fi
EOF
stub usermod << 'EOF'
#!/bin/bash
echo "usermod $*" >> "$STUB_LOG"; echo "$2" >> "$STUB/groups"
EOF
stub lsblk << 'EOF'
#!/bin/bash
printf ' \nSSD1 /run/media/me/SSD1\nHDD\\x20Backup /run/media/me/HDD\\x20Backup\nroot /\n'
EOF
stub grdctl << 'EOF'
#!/bin/bash
echo "grdctl $*" >> "$STUB_LOG"
case "$*" in *set-credentials*) cat > /dev/null ;; esac
EOF
stub hostnamectl << 'EOF'
#!/bin/bash
echo "hostnamectl $*" >> "$STUB_LOG"
[ "$1" = set-hostname ] && echo "$2" > "$METEORLINK_ROOT/etc/hostname"
EOF
stub cc << 'EOF'
#!/bin/bash
echo "cc $*" >> "$STUB_LOG"
while [ $# -gt 0 ]; do [ "$1" != -o ] || { echo built > "$2"; exit 0; }; shift; done
exit 1
EOF
stub chronyc << 'EOF'
#!/bin/bash
echo "Reference ID    : 47505300 (GPS)"
EOF
for c in udevadm ufw gpasswd dconf; do printf '#!/bin/bash\necho "%s $*" >> "$STUB_LOG"\n' "$c" | stub "$c"; done
printf '#!/bin/bash\nexit 1\n' | stub tmux
printf '#!/bin/bash\nexit 2\n' | stub getent
printf '#!/bin/bash\necho testhost\n' | stub hostname
printf '#!/bin/bash\nexit 0\n' | stub ss
printf '#!/bin/bash\nexit 1\n' | stub python3          # "import numpy" fails: the package list decides

# ------------------------------------------------------------------------------------------------------------------ #
# A scenario = its own fake root, home, workspace and stub state
# ------------------------------------------------------------------------------------------------------------------ #
new_scn() {
    S="$T/$1"; mkdir -p "$S/root/etc" "$S/home" "$S/ws" "$S/stub" "$S/basler" "$S/decoder"
    echo source > "$S/decoder/fastpix.c"                  # meteorlink/recording
    touch "$S/basler/Makefile" "$S/basler/basler_acquire.cpp" "$S/basler/segz.hpp"   # drivers/basler
    printf 'PRETTY_NAME="Ubuntu 26.04 LTS"\n' > "$S/root/etc/os-release"
    echo testhost > "$S/root/etc/hostname"
    printf '127.0.0.1\tlocalhost\n127.0.1.1\ttesthost\n\n# The following lines are desirable for IPv6 capable hosts\n::1     ip6-localhost ip6-loopback\n' > "$S/root/etc/hosts"
    LOG="$T/$1.log"; : > "$LOG"; OUT="$T/$1.out"
}
# go [input] -- script args... : run a script of the worktree in the scenario; output in $OUT, exit code in $RC
go() {
    local input="${1:-}"; shift; [ "$1" != -- ] || shift
    local script="${FROM:-$HERE}/$1"; shift
    printf '%s\n' "$input" | env -i PATH="$STUBS:/usr/bin:/bin:/usr/sbin:/sbin" HOME="$S/home" METEORLINK_ROOT="$S/root" \
        METEORLINK_WORKSPACE="${WS:-$S/ws}" METEORLINK_BASLER_DIR="${BASLER:-$S/basler}" METEORLINK_DECODER_DIR="$S/decoder" STUB="$S/stub" STUB_LOG="$LOG" STUB_T="$T" STUB_BIN="$STUBS" TMPDIR="$T" ${EXTRA_ENV:-} \
        /bin/bash "$script" "$@" > "$OUT" 2>&1
    RC=$?
    { echo "=== $script $* (exit $RC)"; cat "$OUT"; } >> "$T/all.out"                # every output, for KEEP=1
}
# content and layout of the whole scenario (root, home, workspace, stub state): changes if anything is written
snap() { (cd "$S" && find . -print | LC_ALL=C sort && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 shasum 2> /dev/null) | shasum | cut -d' ' -f1; }
cmds() { grep -cE '^  [$#] ' "$OUT" || true; }           # number of commands printed by run
mutations() { grep -cE '^(sudo|apt-get|systemctl|loginctl|git|make|cmake|nmcli|usermod|udevadm|ufw|grdctl|gpasswd|hostnamectl)' "$LOG" || true; }

echo "1. --check and --dry-run on an empty system: nothing written"
new_scn empty
before="$(snap)"
go "" -- install/install.sh --check --profile campaign
is "--check campaign: exit code 1 (required steps missing)" "$RC" 1
is "--check campaign: the scenario is byte-identical afterwards" "$(snap)" "$before"
is "--check campaign: no sudo, no command that changes anything" "$(mutations)" 0
is "--check campaign: only python3, linger and the service are required" "$(grep -E '^[a-z-]+ +required ' "$OUT" | cut -d' ' -f1 | tr '\n' ' ')" "packages linger service "
is "--check campaign: the recommended steps are counted apart" "$(grep -cE '^[a-z-]+ +recommended +missing' "$OUT") $(grep -c 'recommended step(s) missing or different: MeteorLink runs without them' "$OUT")" "15 1"
is "--check campaign: FMDT, the GPS and the Basler driver are never required" "$(grep -cE '^(fmdt-src|fmdt-build|gps|chrony-gps|pylon|basler-build|usbfs|more-packages) +(recommended|optional) ' "$OUT")" 8
is "--check campaign: the two Basler steps are optional" "$(grep -cE '^(pylon|basler-build) +optional +missing' "$OUT")" 2
hasnt "--check campaign: no remote desktop step without a graphical interface" '^rdp '
has "--check campaign: wifi-ap is listed" '^wifi-ap +optional +missing'
hasnt "--check campaign: no step is reported installed by mistake" '^(packages|pylon|gps|linger|service|polkit-disks) +[a-z]+ +installed'
go "" -- install/install.sh --check --profile catalog
is "--check catalog: exit code 1" "$RC" 1
is "--check catalog: 3 required steps" "$(grep -cE '^[a-z-]+ +required ' "$OUT")" 3
hasnt "--check catalog: no camera, GPS, access point or remote desktop step" '^(pylon|basler-build|usbfs|gps|chrony-gps|wifi-ap|rdp) '
is "--check catalog: still byte-identical" "$(snap)" "$before"
go "" -- install/install.sh --dry-run --yes --optional --profile campaign
is "--dry-run campaign: byte-identical afterwards" "$(snap)" "$before"
is "--dry-run campaign: nothing run" "$(mutations)" 0
has "--dry-run campaign: commands are printed" '^  # sudo apt-get install -y python3'
has "--dry-run campaign: the clone is printed with its address" 'git clone --recurse-submodules --branch develop https://github.com/alsoc/fmdt.git'
go "" -- install/uninstall.sh
is "uninstall with no manifest: exit code 0, nothing to remove" "$RC" 0
is "uninstall with no manifest: byte-identical" "$(snap)" "$before"
EXTRA_ENV="STUB_UID=0"; go "" -- install/install.sh --check; EXTRA_ENV=""
is "run as root: refused" "$RC" 2
mkdir -p "$S/root/etc/polkit-1/rules.d"; chmod 000 "$S/root/etc/polkit-1/rules.d"
go "" -- install/install.sh --check --only polkit-disks
has "a folder that cannot be read without root gives 'unknown', not 'missing'" '^polkit-disks +recommended +unknown'
chmod 755 "$S/root/etc/polkit-1/rules.d"

echo "2. catalog profile: --yes, then a second run"
new_scn catalog
go "" -- install/install.sh --yes --profile catalog
is "catalog --yes: exit code 0" "$RC" 0
yes_f "catalog: the unit of the Catalog is installed" "$S/home/.config/systemd/user/meteorlink-catalog.service"
no_f "catalog: not the one of Campaign" "$S/home/.config/systemd/user/meteorlink-campaign.service"
is "catalog: the unit serves the catalog folder" "$(grep -c '^ExecStart=/usr/bin/python3 .*/catalog.py serve %h/catalog$' "$S/home/.config/systemd/user/meteorlink-catalog.service")" 1
yes_f "catalog: linger is on" "$S/root/var/lib/systemd/linger/$(id -un)"
is "catalog: the service is enabled" "$(cat "$S/stub/systemd/user/meteorlink-catalog.service")" enabled
has "catalog: no catalog.toml yet: the code of the first installation is in the journal" 'finish its installation there.*journalctl --user -u meteorlink-catalog'
yes_f "catalog: the packages of the accounts are installed (LDAP)" "$S/stub/dpkg/python3-ldap3"
yes_f "catalog: the packages of the accounts are installed (the groups of the LDAP)" "$S/stub/dpkg/python3-ldap3"
no_f "catalog: none of Campaign (udisks2)" "$S/stub/dpkg/udisks2"
no_f "catalog: FMDT is optional and was not cloned" "$S/ws/fmdt"
no_f "catalog: no sleep masking, no polkit rule (optional)" "$S/stub/systemd/system/sleep.target"
hasnt "catalog: no Pylon, camera, GPS or access point step at all" '^\[(pylon|basler-build|usbfs|gps|chrony-gps|wifi-ap|rdp)\]'
yes_f "catalog: the C module of the decoding is built (there is a compiler)" "$S/decoder/fastpix.so"
no_f "catalog: nothing half built is left" "$S/decoder/fastpix.so.new"
go "" -- install/install.sh --check --profile catalog
has "catalog: the decoder is reported installed" '^decoder +optional +installed'
is "catalog: --check is now clean" "$RC" 0
before="$(snap)"; : > "$LOG"
go "" -- install/install.sh --yes --profile catalog
is "catalog, second run: exit code 0" "$RC" 0
is "catalog, second run: no command at all" "$(cmds)" 0
is "catalog, second run: byte-identical" "$(snap)" "$before"
is "catalog, second run: nothing run by the stubs" "$(mutations)" 0
touch -t 203001010000 "$S/decoder/fastpix.c"
go "" -- install/install.sh --check --only decoder --profile catalog
has "decoder: a source newer than the library is said" '^decoder +optional +differs .*older than its source'
go "" -- install/install.sh --yes --profile catalog --only decoder
touch -t 203101010000 "$S/decoder/fastpix.so"
go "y" -- install/uninstall.sh --only decoder
no_f "decoder: uninstall removes the library it built" "$S/decoder/fastpix.so"
yes_f "decoder: not its source" "$S/decoder/fastpix.c"

echo "3. campaign profile: --yes, the steps --yes never does, then a second run"
new_scn campaign
mkdir -p "$S/root/dev/serial/by-id" "$S/root/sys/module/usbcore/parameters" "$S/root/usr/share/gdm/dconf"
touch "$S/root/dev/serial/by-id/usb-Some_GPS-if00-port0"; echo 16 > "$S/root/sys/module/usbcore/parameters/usbfs_memory_mb"
go "" -- install/install.sh --yes --profile campaign --only pylon,basler-build
is "no Basler camera: the Basler steps are skipped by --yes, nothing is left to do" "$RC/$(grep -c 'to do by hand' "$OUT")" 0/0
mkdir -p "$S/root/sys/bus/usb/devices/2-1"; echo 2676 > "$S/root/sys/bus/usb/devices/2-1/idVendor"   # a Basler camera is plugged in
printf '%s\n' "$S/root/dev/serial/by-id/usb-Some_GPS-if00-port0 9600 NMEA" > "$S/stub/gps_detect"
go "" -- install/install.sh --yes --profile campaign
is "campaign --yes without Pylon: exit code 0 (nothing required is left)" "$RC" 0
has "campaign: the recommended steps --yes could not do are listed" 'recommended steps that are not installed'
has "campaign: Pylon is reported as to do by hand" 'to do by hand'
has "campaign: Pylon is not downloaded, the way to get it is explained" 'does not download it'
hasnt "campaign: nothing from Basler is fetched" '(curl|wget) '
is "campaign: gpsd configuration of the package NOT replaced by --yes" "$(head -1 "$S/root/etc/default/gpsd")" 'DEVICES=""'
has "campaign: the diff of the gpsd configuration is shown" '\+DEVICES="/dev/serial/by-id/usb-Some_GPS-if00-port0"'
no_f "campaign: time sources untouched by --yes (dangerous)" "$S/root/etc/chrony/conf.d/gps.conf"
no_f "campaign: no access point made by --yes (dangerous)" "$S/stub/nm/meteorlink-ap"
has "campaign: the dangerous steps say why they were not run" 'a dangerous step is never run with --yes'
yes_f "campaign: FMDT cloned" "$S/ws/fmdt/.git"
yes_f "campaign: FMDT built" "$S/ws/fmdt/build/bin/fmdt-detect-opt-no-fail"
no_f "campaign: basler_acquire not built without Pylon" "$S/basler/basler_acquire"
is "campaign: nothing cloned but FMDT" "$(ls "$S/ws")" fmdt
is "campaign: polkit rule for the user, any external disk, never an internal one" "$(grep -cE 'subject.user == "'"$(id -un)"'"|filesystem-mount"|filesystem-mount-other-seat"' "$S/root/etc/polkit-1/rules.d/50-meteor-disks.rules")" 3
is "campaign: the rule does not allow the internal disks" "$(grep -v '^//' "$S/root/etc/polkit-1/rules.d/50-meteor-disks.rules" | grep -c 'filesystem-mount-system\|indexOf')" 0
is "campaign: sleep targets masked" "$(cat "$S/stub/systemd/system/suspend.target")" masked
is "campaign: logind ignores a short press of the power button" "$(grep -c '^HandlePowerKey=ignore$' "$S/root/etc/systemd/logind.conf.d/50-meteorlink-power-key.conf")" 1
is "campaign: the desktop sessions too (a dconf profile reading db/local)" "$(grep -c "^power-button-action='nothing'$" "$S/root/etc/dconf/db/local.d/50-meteorlink-power-key") $(grep -cx 'system-db:local' "$S/root/etc/dconf/profile/user")" "1 1"
is "campaign: the login screen too, its settings compiled again" "$(grep -c "^power-button-action='nothing'$" "$S/root/usr/share/gdm/dconf/95-meteorlink-power-key") $(grep -c '^sudo systemctl reload gdm.service' "$LOG")" "1 1"
is "campaign: optional steps not installed by --yes" "$(ls "$S/root/etc/udev/rules.d" 2> /dev/null | wc -l | tr -d ' ')" 0
grep -q -- "--acq-dir" "$S/home/.config/systemd/user/meteorlink-campaign.service" && bad "campaign: ExecStart has no --acq-dir (the drivers are in drivers/)" || ok "campaign: ExecStart has no --acq-dir (the drivers are in drivers/)"
grep -q -- "--fmdt-bin $S/ws/fmdt/build/bin/fmdt-detect-opt-no-fail" "$S/home/.config/systemd/user/meteorlink-campaign.service" && ok "campaign: ExecStart has --fmdt-bin" || bad "campaign: ExecStart has --fmdt-bin"
# the SDK is now installed by the operator
mkdir -p "$S/root/opt/pylon/bin"; printf '#!/bin/sh\necho 9.9.9\n' > "$S/root/opt/pylon/bin/pylon-config"; chmod +x "$S/root/opt/pylon/bin/pylon-config"
go "$(printf 'y\n\n\ny\n')" -- install/install.sh --profile campaign --only gps
is "gps, interactive, replacement confirmed: exit code 0" "$RC" 0
is "gps: the options have the speed found on the receiver" "$(grep -c '^GPSD_OPTIONS="-n -s 9600"$' "$S/root/etc/default/gpsd")" 1
is "gps: device written" "$(grep -c '^DEVICES="/dev/serial/by-id/usb-Some_GPS-if00-port0"' "$S/root/etc/default/gpsd")" 1
is "gps: the file of the package was backed up next to it" "$(cat "$S"/root/etc/default/gpsd.meteorlink-bak-* | head -1)" 'DEVICES=""'
go "$(printf 'y\n\ny\n')" -- install/install.sh --profile campaign --only chrony-gps
no_f "chrony-gps: 'y' is not enough for a dangerous step" "$S/root/etc/chrony/conf.d/gps.conf"
go "$(printf 'yes\n\ny\n')" -- install/install.sh --profile campaign --only chrony-gps
is "chrony-gps with the word yes: exit code 0" "$RC" 0
is "chrony-gps: GPS refclock with the default offset" "$(head -1 "$S/root/etc/chrony/conf.d/gps.conf")" 'refclock SHM 0 refid GPS precision 1e-1 offset 0.0 delay 0.2'
is "chrony-gps: the two pools are noselect, as done by hand" "$(grep -c -e 'nts noselect$' -e 'certset 1 noselect$' "$S/root/etc/chrony/sources.d/ubuntu-ntp-pools.sources")" 2
is "chrony-gps: the original pools file was backed up" "$(grep -c ' prefer$' "$S"/root/etc/chrony/sources.d/ubuntu-ntp-pools.sources.meteorlink-bak-*)" 1
TS="$S/root/usr/local/sbin/meteorlink-timesource"; TSR="$S/root/etc/polkit-1/rules.d/50-meteorlink-timesource.rules"
is "timesource (--yes): the program installed is the one of the repository, executable" "$(cmp -s "$TS" "$HERE/system/meteorlink-timesource" && [ -x "$TS" ] && echo yes)" yes
is "timesource: polkit lets this user run this program, as root only, and only it" "$(grep -c -e 'action.lookup("program") == "/usr/local/sbin/meteorlink-timesource"' -e 'action.lookup("user") == "root"' -e "subject.user == \"$(id -un)\"" "$TSR")" 3
TSD="$S/root/etc/NetworkManager/dispatcher.d/20-chrony-dhcp"
is "timesource: the DHCP script of NetworkManager is installed, executable (servers from DHCP only watched)" "$(cmp -s "$TSD" "$HERE/system/20-chrony-dhcp" && [ -x "$TSD" ] && echo yes)" yes
go "" -- install/install.sh --check --profile campaign --only timesource
has "timesource: --check sees it installed" '^timesource +recommended +installed'
echo "# older copy" >> "$TSD"
go "$(printf 'y\ny\n')" -- install/install.sh --profile campaign --only timesource
is "timesource: the backup of a DHCP script replaced is hidden and not executable (NetworkManager would run it)" \
   "$(ls -A "$(dirname "$TSD")" | grep -c '^\.20-chrony-dhcp\.meteorlink-bak-')/$(ls "$(dirname "$TSD")" | wc -l | tr -d ' ')/$(find "$(dirname "$TSD")" -name '.20-chrony-dhcp.meteorlink-bak-*' -perm -u+x | wc -l | tr -d ' ')" 1/1/0
mv "$TSD" "$TSD.aside"
go "" -- install/install.sh --check --profile campaign --only timesource
has "timesource: without the DHCP script it is not installed" '^timesource +recommended +missing +.*20-chrony-dhcp'
mv "$TSD.aside" "$TSD"
echo '# changed by hand' >> "$TS"
go "" -- install/install.sh --check --profile campaign --only timesource
has "timesource: a program changed since is seen ('differs')" '^timesource +recommended +differs'
go "$(printf 'y\ny\n')" -- install/install.sh --profile campaign --only timesource
has "timesource: the change made by hand is shown before it is replaced" '^ +-# changed by hand'
is "timesource: reinstalled after two confirmations, the program is the repository's again" "$(cmp -s "$TS" "$HERE/system/meteorlink-timesource" && echo yes)" yes
CPUP="$S/root/usr/local/sbin/meteorlink-cpu"; CPUR="$S/root/etc/polkit-1/rules.d/50-meteorlink-cpu.rules"; CPUU="$S/root/etc/systemd/system/meteorlink-cpu.service"
is "cpu (--yes): the program installed is the one of the repository, executable" "$(cmp -s "$CPUP" "$HERE/system/meteorlink-cpu" && [ -x "$CPUP" ] && echo yes)" yes
is "cpu: polkit lets this user run this program, as root only, and only it" "$(grep -c -e 'action.lookup("program") == "/usr/local/sbin/meteorlink-cpu"' -e 'action.lookup("user") == "root"' -e "subject.user == \"$(id -un)\"" "$CPUR")" 3
is "cpu: the choice is set again at boot" "$(grep -c '^ExecStart=/usr/local/sbin/meteorlink-cpu apply$' "$CPUU")" 1
go "" -- install/install.sh --check --profile campaign --only cpu
has "cpu: --check sees it installed" '^cpu +recommended +installed'
go "$(printf 'y\ny\ny\ny\n')" -- install/uninstall.sh --only cpu
no_f "uninstall --only cpu: the program is removed" "$CPUP"
no_f "uninstall --only cpu: the rule is removed" "$CPUR"
no_f "uninstall --only cpu: the unit is removed" "$CPUU"
go "" -- install/install.sh --yes --optional --profile campaign --only power
PWP="$S/root/usr/local/sbin/meteorlink-power"; PWU="$S/root/etc/systemd/system/meteorlink-power.service"
is "power: the program installed is the one of the repository, executable" "$(cmp -s "$PWP" "$HERE/system/meteorlink-power" && [ -x "$PWP" ] && echo yes)" yes
is "power: the service runs it" "$(grep -c '^ExecStart=/usr/local/sbin/meteorlink-power$' "$PWU")" 1
go "" -- install/install.sh --check --profile campaign --only power
has "power: --check sees it installed" '^power +optional +installed'
go "$(printf 'y\ny\ny\ny\n')" -- install/uninstall.sh --only power
no_f "uninstall --only power: the program is removed" "$PWP"
no_f "uninstall --only power: the unit is removed" "$PWU"
echo "# Written by meteorlink-timesource" > "$S/root/etc/chrony/sources.d/meteorlink.sources"   # as if Internet servers were chosen from the page
cp "$S/root/etc/chrony/conf.d/gps.conf" "$S/root/etc/chrony/conf.d/gps.conf.meteorlink-orig"
go "$(printf 'no\ny\ny\ny\ny\n')" -- install/uninstall.sh --only timesource
has "uninstall timesource: it offers to put chrony back on the GPS first (dangerous: the word yes)" 'Put chrony back on the GPS with the servers of Ubuntu'
no_f "uninstall timesource: the copy kept by the program is removed when asked" "$S/root/etc/chrony/conf.d/gps.conf.meteorlink-orig"
yes_f "uninstall timesource: without the word yes, chrony is left as it is" "$S/root/etc/chrony/sources.d/meteorlink.sources"
rm -f "$S/root/etc/chrony/sources.d/meteorlink.sources"
no_f "uninstall --only timesource: the rule is removed" "$TSR"
no_f "uninstall --only timesource: the DHCP script is removed (the one of the chrony package applies again)" "$TSD"
no_f "uninstall --only timesource: the program it created is removed" "$TS"
yes_f "uninstall --only timesource: chrony untouched" "$S/root/etc/chrony/conf.d/gps.conf"
go "" -- install/install.sh --yes --profile campaign --only timesource
is "timesource: installed again by --yes" "$(cmp -s "$TS" "$HERE/system/meteorlink-timesource" && echo yes)" yes
sed -i.x 's/delay 0.2$/delay 0.2 noselect/' "$S/root/etc/chrony/conf.d/gps.conf"; rm -f "$S/root/etc/chrony/conf.d/gps.conf.x"   # Internet chosen from the page
go "" -- install/install.sh --check --profile campaign --only chrony-gps
has "chrony-gps: Internet chosen from the Machine tab is not seen as a broken installation" '^chrony-gps +optional +installed +.*has chosen Internet'
sed -i.x 's/ noselect$//' "$S/root/etc/chrony/conf.d/gps.conf"; rm -f "$S/root/etc/chrony/conf.d/gps.conf.x"
hasnt "chrony-gps: nothing said of the hardware clock when chrony.conf is not there to read" 'rtcsync'
printf 'driftfile /var/lib/chrony/chrony.drift\n#rtcsync\nmakestep 1 3\n' > "$S/root/etc/chrony/chrony.conf"
go "" -- install/install.sh --check --profile campaign --only chrony-gps
has "chrony-gps: a chrony.conf without rtcsync is said with what to do (the hardware clock is not set), the step still installed" "^chrony-gps +optional +installed +.*WARNING: no 'rtcsync' in .*/etc/chrony/chrony.conf.*add that line.*not during a night"
printf 'driftfile /var/lib/chrony/chrony.drift\n  RTCsync\nmakestep 1 3\n' > "$S/root/etc/chrony/chrony.conf"
go "" -- install/install.sh --check --profile campaign --only chrony-gps
hasnt "chrony-gps: with rtcsync in chrony.conf nothing more is said" 'WARNING'
printf 'makestep 1 3\n' > "$S/root/etc/chrony/chrony.conf"; printf 'rtcsync\n' > "$S/root/etc/chrony/conf.d/rtc.conf"
go "" -- install/install.sh --check --profile campaign --only chrony-gps
has "chrony-gps: rtcsync in a file of conf.d that chrony.conf does not name does not count (chrony does not read it)" "WARNING: no 'rtcsync'"
printf 'makestep 1 3\nConfDir /etc/chrony/conf.d\n' > "$S/root/etc/chrony/chrony.conf"
go "" -- install/install.sh --check --profile campaign --only chrony-gps
hasnt "chrony-gps: rtcsync in a file of conf.d, named by confdir, counts" 'WARNING'
rm -f "$S/root/etc/chrony/conf.d/rtc.conf"; printf 'include /etc/chrony/more.conf\n' > "$S/root/etc/chrony/chrony.conf"
go "" -- install/install.sh --check --profile campaign --only chrony-gps
hasnt "chrony-gps: a chrony.conf that includes other files: nothing is said" 'WARNING'
printf 'makestep 1 3\nconfdir /etc/chrony/conf.d\n' > "$S/root/etc/chrony/chrony.conf"
go "" -- install/install.sh --check --profile campaign --only chrony-gps
has "chrony-gps: the confdir of the package changes nothing: no rtcsync is said" "WARNING: no 'rtcsync'"
printf 'makestep 1 3\nconfdir /etc/chrony/conf.d /srv/chrony\n' > "$S/root/etc/chrony/chrony.conf"
go "" -- install/install.sh --check --profile campaign --only chrony-gps
hasnt "chrony-gps: another confdir (more files than the ones read): nothing is said" 'WARNING'
rm -f "$S/root/etc/chrony/chrony.conf" "$S/root/etc/chrony/conf.d/rtc.conf"
PSK='s3cret Pass*phrase'
go "$(printf 'yes\n\n\n\n\n%s\n%s\nno\n' "$PSK" "$PSK")" -- install/install.sh --profile campaign --only wifi-ap
is "wifi-ap: exit code 0" "$RC" 0
is "wifi-ap: connection made on the detected interface, SSID = host name" "$(sed -n '2,3p' "$S/stub/nm/meteorlink-ap" | tr '\n' ' ')" 'testhost wlan7 '
hasnt "wifi-ap: the passphrase is not in the output" 's3cret'
has "wifi-ap: it is masked in the printed command" 'wifi-sec.psk \*{8}'
is "wifi-ap: the passphrase is in no file of the home (manifest, answers)" "$(grep -rl 's3cret' "$S/home" | wc -l | tr -d ' ')" 0
is "wifi-ap: nmcli was not run through sudo" "$(grep -c '^sudo nmcli' "$LOG")" 0
is "wifi-ap: not started without the word yes" "$(grep -c 'nmcli connection up' "$LOG")" 0
cp "$S/root/etc/hosts" "$S/hosts.before"; sed -i.x 's/^127.0.1.1	/127.0.1.1 /' "$S/root/etc/hosts"; rm -f "$S/root/etc/hosts.x"
go "$(printf 'yes\ntesthost\n')" -- install/install.sh --profile campaign --only hostname
is "hostname: the name kept as it is: /etc/hosts not rewritten for a space, nothing asked, the name saved" \
   "$RC/$(grep -c '^127.0.1.1 testhost$' "$S/root/etc/hosts")/$(grep -c 'Replace it' "$OUT")/$(grep -c '^hostnamectl' "$LOG")" 0/1/0/0
has "hostname: then installed" '^ +installed$|^hostname|done:'
cp "$S/hosts.before" "$S/root/etc/hosts"; sed -i.x '/^MACHINE_NAME=/d' "$S/home/.local/state/meteorlink/install-answers"; rm -f "$S/home/.local/state/meteorlink/install-answers.x"
go "$(printf 'yes\nMy Box\nMeteorLink\ny\n')" -- install/install.sh --profile campaign --only hostname
is "hostname: exit code 0" "$RC" 0
has "hostname: it says what the name is for (dashboard, SSH, Wi-Fi)" 'the dashboard: http://NAME.local +SSH: ssh .*@NAME.local +the Wi-Fi network takes this name'
has "hostname: a name with a space is refused, and asked again" "not a name: 'My Box'"
is "hostname: the machine is renamed (lower case) through hostnamectl" "$(cat "$S/root/etc/hostname")/$(grep -c '^hostnamectl set-hostname meteorlink$' "$LOG")" meteorlink/1
is "hostname: /etc/hosts gives 127.0.1.1 to the new name, the rest kept" "$(grep -c $'^127.0.1.1\tmeteorlink$' "$S/root/etc/hosts")/$(grep -c 'ip6-localhost' "$S/root/etc/hosts")" 1/1
has "hostname: the Wi-Fi network still has the former name: the way to rename it is given" "nmcli connection modify 'meteorlink-ap' 802-11-wireless.ssid 'meteorlink'"
is "hostname: the Wi-Fi network is not renamed by this step" "$(sed -n 2p "$S/stub/nm/meteorlink-ap")" testhost
go "" -- install/install.sh --check --profile campaign --only hostname,mdns,http-port
has "hostname: --check sees it installed and gives the addresses" '^hostname +recommended +installed +meteorlink: dashboard http://meteorlink.local, ssh .*@meteorlink.local'
has "mdns: not installed yet (the file of the package is there)" '^mdns +recommended +differs +.* does not publish the name in IPv4 only'
go "$(printf 'y\ny\ny\n')" -- install/install.sh --profile campaign --only mdns,http-port
A="$S/root/etc/avahi/avahi-daemon.conf"
is "mdns: Avahi on every network, IPv4 only" "$(grep -cxE 'use-ipv6=no|publish-aaaa-on-ipv4=no' "$A")/$(grep -c '^allow-interfaces=' "$A")/$(grep -c '^use-ipv6=yes' "$A")/$(grep -c '^#use-ipv6=yes' "$A")" 2/0/0/1
yes_f "mdns: the file of the package is kept aside" "$(ls "$S"/root/etc/avahi/avahi-daemon.conf.meteorlink-bak-* 2> /dev/null | head -1)"
is "http-port: port 80 of this machine only (not the web sites the clients open through it), from every network, sent to the dashboard" "$(grep -c '^	\{1,\}fib daddr type local tcp dport 80 redirect to :8765$' "$S/root/etc/meteorlink/http-redirect.nft" 2> /dev/null)/$(grep -c iifname "$S/root/etc/meteorlink/http-redirect.nft" 2> /dev/null)" 1/0
is "http-port: loaded at boot by its unit, enabled now" "$(grep -c '^ExecStart=/usr/sbin/nft -f /etc/meteorlink/http-redirect.nft$' "$S/root/etc/systemd/system/meteorlink-http.service" 2> /dev/null)/$(cat "$S/stub/systemd/system/meteorlink-http.service" 2> /dev/null)" 1/enabled
go "" -- install/install.sh --check --profile campaign --only mdns,http-port
has "mdns: --check sees it installed" '^mdns +recommended +installed +meteorlink.local answered on every network'
has "http-port: --check sees it installed" '^http-port +recommended +installed +port 80 sent to 8765, from every network: http://meteorlink.local/'
before="$(snap)"
go "" -- install/install.sh --yes --profile campaign --only mdns,http-port
is "mdns, http-port: a second run changes nothing (the Avahi file is not commented twice)" "$(snap)" "$before"
is "hostname: after a wrong name, the name proposed again is the default, not the wrong one" "$(grep -o 'Name of this machine (now: testhost) \[[^]]*\]' "$T/all.out" | sort -u)" 'Name of this machine (now: testhost) [meteorlink]'
go "$(for i in $(seq 20); do echo yes; done)" -- install/uninstall.sh --only hostname,mdns,http-port
is "uninstall: the machine has its former name again, /etc/hosts as it was" "$(cat "$S/root/etc/hostname")/$(grep -c $'^127.0.1.1\ttesthost$' "$S/root/etc/hosts")" testhost/1
is "uninstall: the configuration of Avahi as the package had it" "$(grep -c '^use-ipv6=yes' "$A")/$(grep -c '^allow-interfaces=' "$A")" 1/0
no_f "uninstall: the nftables file of the redirection is removed" "$S/root/etc/meteorlink/http-redirect.nft"
no_f "uninstall: its unit is disabled (stopping it removes the table)" "$S/stub/systemd/system/meteorlink-http.service"
printf '127.0.0.1\tlocalhost\n127.0.1.1\ttesthost.lab.example testhost loghost\n' > "$S/root/etc/hosts"
go "$(printf 'yes\nlocalhost\n\ny\n')" -- install/install.sh --profile campaign --only hostname
has "hostname: localhost is refused" "not a name: 'localhost'"
is "hostname: the domain and the other aliases of 127.0.1.1 are kept" "$(grep '^127.0.1.1' "$S/root/etc/hosts")" "$(printf '127.0.1.1\tmeteorlink.lab.example meteorlink loghost')"
go "$(printf 'y\nyes\nsecond\ny\n')" -- install/install.sh --profile campaign --only hostname
is "hostname: renamed a second time" "$(cat "$S/root/etc/hostname")" second
is "hostname: renamed twice, the manifest keeps the very first name only" "$(grep -c '^hostname|name|' "$S/home/.local/state/meteorlink/install-manifest")/$(grep '^hostname|name|' "$S/home/.local/state/meteorlink/install-manifest")" "1/hostname|name|testhost"
go "$(printf 'y\nyes\nmeteorlink\n\n')" -- install/install.sh --profile campaign --only hostname
is "hostname: /etc/hosts not replaced (default answer): the name is not changed either, nor saved" "$(cat "$S/root/etc/hostname")/$(grep '^MACHINE_NAME=' "$S/home/.local/state/meteorlink/install-answers")" "second/MACHINE_NAME=second"
go "$(printf 'y\nyes\nmeteorlink\ny\n')" -- install/install.sh --profile campaign --only hostname
go "" -- install/install.sh --yes --profile campaign --only mdns
has "mdns: --yes never replaces the configuration of Avahi (it shows the difference and keeps it)" '^ +kept: .*avahi-daemon.conf'
go "$(printf 'y\ny\ny\ny\n')" -- install/install.sh --profile campaign --only mdns,http-port
go "" -- install/install.sh --check --profile campaign --only hostname,mdns,http-port
is "hostname, mdns, http-port: installed again (the name chosen before is proposed)" "$(grep -cE '^(hostname|mdns|http-port) +recommended +installed' "$OUT")" 3
go "$(printf 'yes\n\n\n\n\n')" -- install/install.sh --profile campaign --only net-roles
is "net-roles: every interface kept as it is, the way back in proposed is none: nothing made" "$RC/$(grep -c '^nmcli connection' "$LOG")/$(grep -c '^rescue = "none"$' "$S/home/.config/meteorlink/network.toml")" 0/1/1
go "$(printf 'y\n')" -- install/install.sh --profile campaign --only rdp
has "rdp: refused on a machine without a graphical interface" 'needs the GNOME desktop'
no_f "rdp: nothing installed there" "$S/stub/dpkg/gnome-remote-desktop"
touch "$S/stub/dpkg/gnome-shell"
go "$(printf 'y\n\nrdp-pass\nrdp-pass\n')" -- install/install.sh --profile campaign --only rdp
is "rdp: exit code 0" "$RC" 0
hasnt "rdp: the password is not in the output" 'rdp-pass'
is "rdp: the password is not an argument of any command" "$(grep -c 'rdp-pass' "$LOG")" 0
go "" -- install/install.sh --yes --profile campaign
is "campaign --yes with Pylon and the interactive steps done: exit code 0" "$RC" 0
yes_f "campaign: basler_acquire built in drivers/basler" "$S/basler/basler_acquire"
# a machine whose program was built under its former name: built again under the new one, the former one gone when it is ours
MF="$(find "$S" -name install-manifest | head -1)"
mv "$S/basler/basler_acquire" "$S/basler/basler_meteor_night"; sed -i.bak 's#/basler_acquire$#/basler_meteor_night#' "$MF"; rm -f "$MF.bak"
go "" -- install/install.sh --check --profile campaign
has "former name: --check says it is used meanwhile" 'its former name, is used meanwhile'
go "" -- install/install.sh --yes --profile campaign --only basler-build
yes_f "former name: built under the new one" "$S/basler/basler_acquire"
no_f "former name: the one the installer had built is gone" "$S/basler/basler_meteor_night"
is "former name: the manifest names the new one only" "$(grep -c 'basler_meteor_night' "$MF")/$(grep -c '/basler_acquire$' "$MF")" 0/1
printf '#!/bin/sh\n' > "$S/basler/basler_meteor_night"; chmod +x "$S/basler/basler_meteor_night"; rm "$S/basler/basler_acquire"
go "" -- install/install.sh --yes --profile campaign --only basler-build
yes_f "former name: a program built by hand is left alone" "$S/basler/basler_meteor_night"
rm "$S/basler/basler_meteor_night"
go "" -- install/install.sh --check --profile campaign
is "campaign: --check is clean" "$RC" 0
is "campaign: no required step missing" "$(grep -cE ' required +(missing|differs|unknown)' "$OUT")" 0
is "nothing escaped the test folder" "$(grep -c ESCAPE "$LOG")" 0
before="$(snap)"; : > "$LOG"
go "" -- install/install.sh --yes --profile campaign
is "campaign, second run: exit code 0" "$RC" 0
is "campaign, second run: no command at all" "$(cmds)" 0
is "campaign, second run: byte-identical" "$(snap)" "$before"
is "campaign, second run: nothing run by the stubs" "$(mutations)" 0
f="$(grep -rlE '^PROFILE[= ]' "$S/home" | head -1)"
[ -n "$f" ] && ok "the profile is saved in the answers file" || bad "the profile is saved in the answers file"
go "$(printf 'p\n')" -- install/install.sh --profile campaign --only fmdt-src
has "an existing clone: pull is offered and is fast-forward only" 'git -C .*/ws/fmdt pull --ff-only'
is "an existing clone is never cloned again" "$(grep -c 'git clone' "$LOG")" 0

echo "4. a file edited by hand is not overwritten"
sed -i.orig 's/echo 1000/echo 2000/' "$S/root/etc/systemd/system/usbfs-memory.service"; rm -f "$S/root/etc/systemd/system/usbfs-memory.service.orig"
echo "# my own note" >> "$S/home/.config/systemd/user/meteorlink-campaign.service"
before="$(snap)"; : > "$LOG"
go "" -- install/install.sh --check --profile campaign
is "--check sees the two edited files" "$(grep -cE '^(usbfs +optional|service +required) +differs' "$OUT")" 2
is "--check: exit code 1" "$RC" 1
go "" -- install/install.sh --yes --profile campaign
is "--yes with edited files: exit code 3" "$RC" 3
has "--yes: the difference is shown" '\+ExecStart=/bin/sh -c .echo 1000'
is "--yes: the edited files are byte-identical afterwards" "$(snap)" "$before"
is "--yes: nothing run" "$(mutations)" 0
go "$(printf 'y\nn\n')" -- install/install.sh --profile campaign --only usbfs
is "interactive, replacement refused: still the hand-made file" "$(grep -c 'echo 2000' "$S/root/etc/systemd/system/usbfs-memory.service")" 1
go "$(printf 'y\ny\n')" -- install/install.sh --profile campaign --only usbfs
is "interactive, replacement confirmed: the file is rewritten" "$(grep -c 'echo 1000' "$S/root/etc/systemd/system/usbfs-memory.service")" 1
is "interactive, replacement confirmed: the hand-made file is in a backup" "$(grep -c 'echo 2000' "$S"/root/etc/systemd/system/usbfs-memory.service.meteorlink-bak-*)" 1
sed -i.orig '/# my own note/d' "$S/home/.config/systemd/user/meteorlink-campaign.service"; rm -f "$S/home/.config/systemd/user/meteorlink-campaign.service.orig"

echo "5. uninstall: only what the manifest lists, the data stay"
mkdir -p "$S/home/.local/state/meteorlink/ground_truth" "$S/home/.local/state/meteorlink/clip_cache" "$S/root/run/media/me/SSD1/meteors/12"
echo '{"labels": 1}' > "$S/home/.local/state/meteorlink/ground_truth/night_12.json"
echo clip > "$S/home/.local/state/meteorlink/clip_cache/c.mp4"
echo '{"labels": 1}' > "$S/root/run/media/me/SSD1/meteors/12/ground_truth.json"
echo raw > "$S/root/run/media/me/SSD1/meteors/12/segment_000.raw"
echo "by hand" > "$S/root/etc/polkit-1/rules.d/49-other.rules"
MF="$S/home/.local/state/meteorlink/install-manifest"
before="$(snap)"; : > "$LOG"
go "" -- install/uninstall.sh --list
is "--list: byte-identical" "$(snap)" "$before"
go "" -- install/uninstall.sh --purge-data
is "uninstall with no answer (every default): exit code 0" "$RC" 0
is "uninstall with no answer: nothing removed, byte-identical" "$(snap)" "$before"
is "uninstall with no answer: nothing run" "$(mutations)" 0
go "$(printf 'y\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\ny\n')" -- install/uninstall.sh --only linger,service,usbfs
no_f "uninstall --only: the unit is removed" "$S/home/.config/systemd/user/meteorlink-campaign.service"
no_f "uninstall --only: linger is off" "$S/root/var/lib/systemd/linger/$(id -un)"
yes_f "uninstall --only: the other steps are untouched" "$S/root/etc/polkit-1/rules.d/50-meteor-disks.rules"
yes_f "uninstall with 'y': a clone needs the word yes, it is still there" "$S/ws/fmdt/.git"
go "$(i=0; while [ $i -lt 60 ]; do echo yes; i=$((i + 1)); done)" -- install/uninstall.sh
is "uninstall, yes to everything: exit code 0" "$RC" 0
is "the manifest is empty" "$(wc -l < "$MF" | tr -d ' ')" 0
no_f "polkit rule removed" "$S/root/etc/polkit-1/rules.d/50-meteor-disks.rules"
yes_f "a polkit rule that install.sh did not write stays" "$S/root/etc/polkit-1/rules.d/49-other.rules"
is "gpsd configuration put back as the package had it" "$(head -1 "$S/root/etc/default/gpsd")" 'DEVICES=""'
is "NTP pools put back as they were" "$(grep -c ' prefer$' "$S/root/etc/chrony/sources.d/ubuntu-ntp-pools.sources")" 1
no_f "GPS refclock removed" "$S/root/etc/chrony/conf.d/gps.conf"
no_f "access point deleted" "$S/stub/nm/meteorlink-ap"
no_f "sleep targets unmasked" "$S/stub/systemd/system/suspend.target"
no_f "power key: the logind file removed" "$S/root/etc/systemd/logind.conf.d/50-meteorlink-power-key.conf"
no_f "power key: the login screen file removed" "$S/root/usr/share/gdm/dconf/95-meteorlink-power-key"
no_f "clone of FMDT deleted (it was cloned by install.sh)" "$S/ws/fmdt"
no_f "packages installed by install.sh removed" "$S/stub/dpkg/gpsd"
yes_f "the Pylon SDK is not touched" "$S/root/opt/pylon/bin/pylon-config"
yes_f "ground truth copies kept (no --purge-data)" "$S/home/.local/state/meteorlink/ground_truth/night_12.json"
yes_f "clip cache kept (no --purge-data)" "$S/home/.local/state/meteorlink/clip_cache/c.mp4"
yes_f "the night on the disk is kept" "$S/root/run/media/me/SSD1/meteors/12/segment_000.raw"
yes_f "its ground truth is kept" "$S/root/run/media/me/SSD1/meteors/12/ground_truth.json"
is "nothing escaped the test folder" "$(grep -c ESCAPE "$LOG")" 0
go "$(printf 'yes\nno\nno\nno\n')" -- install/uninstall.sh --purge-data
no_f "--purge-data: the item confirmed with yes is deleted" "$S/home/.local/state/meteorlink/clip_cache"
yes_f "--purge-data: the state directory refused stays, with the ground truth" "$S/home/.local/state/meteorlink/ground_truth/night_12.json"
yes_f "--purge-data never lists the nights of the disks" "$S/root/run/media/me/SSD1/meteors/12/segment_000.raw"

echo "6. what was there before the installation is not recorded, so never removed"
new_scn byhand
go "" -- install/install.sh --yes --profile catalog
cp "$S/home/.config/systemd/user/meteorlink-catalog.service" "$T/unit.ref"
new_scn byhand2
mkdir -p "$S/home/.config/systemd/user" "$S/root/var/lib/systemd/linger" "$S/stub/systemd/user" "$S/stub/dpkg"
cp "$T/unit.ref" "$S/home/.config/systemd/user/meteorlink-catalog.service"
touch "$S/root/var/lib/systemd/linger/$(id -un)" "$S/stub/dpkg/python3" "$S/stub/dpkg/git"
echo enabled > "$S/stub/systemd/user/meteorlink-catalog.service"
go "" -- install/install.sh --yes --profile catalog
is "by hand first: exit code 0" "$RC" 0
MF="$S/home/.local/state/meteorlink/install-manifest"
is "by hand first: only the packages that were missing are recorded" "$(grep '|pkg|' "$MF" | cut -d'|' -f1-3 | tr '\n' ' ')" 'packages|pkg|python3-numpy packages|pkg|python3-zstandard packages|pkg|python3-lz4 packages|pkg|ffmpeg packages|pkg|python3-ldap3 '
go "$(i=0; while [ $i -lt 20 ]; do echo yes; i=$((i + 1)); done)" -- install/uninstall.sh
yes_f "by hand first: the unit that was there before stays" "$S/home/.config/systemd/user/meteorlink-catalog.service"
yes_f "by hand first: linger that was on before stays" "$S/root/var/lib/systemd/linger/$(id -un)"
yes_f "by hand first: a package that was there before stays" "$S/stub/dpkg/git"
no_f "by hand first: a package installed by install.sh is removed" "$S/stub/dpkg/ffmpeg"

echo "7. a machine set up by hand as the first one was: seen as installed, nothing to do"
new_scn first
D="$S/home/workspace/meteorlink"; mkdir -p "$D" "$S/home/.config/systemd/user" "$S/root/etc/polkit-1/rules.d" "$S/stub/systemd/user" "$S/stub/systemd/system" "$S/root/var/lib/systemd/linger"
cp -R "$HERE/install" "$HERE/scripts" "$HERE/system" "$D/"
cp "$HERE/system/meteorlink-campaign.service" "$S/home/.config/systemd/user/meteorlink-campaign.service"   # start_dashboard.sh install
echo enabled > "$S/stub/systemd/user/meteorlink-campaign.service"
mkdir -p "$S/home/.local/state/meteorlink/ground_truth"                                     # its state folder
cat > "$S/root/etc/polkit-1/rules.d/50-meteor-disks.rules" << EOF    # the rule the first machine had, copied by hand
polkit.addRule(function(action, subject) {
    var labels = ["ExtremePro", "HDD Backup"];
    if (subject.user == "$(id -un)" &&
        action.id.indexOf("org.freedesktop.udisks2.filesystem-mount") == 0 &&
        labels.indexOf(action.lookup("id.label")) >= 0) {
        return polkit.Result.YES;
    }
});
EOF
touch "$S/root/var/lib/systemd/linger/$(id -un)"
for t in sleep suspend hibernate hybrid-sleep; do echo masked > "$S/stub/systemd/system/$t.target"; done
before="$(snap)"
FROM="$D"; WS="$S/home/workspace"; BASLER="$D/drivers/basler"   # where a copy of MeteorLink has its Basler driver
go "" -- install/install.sh --check --profile campaign --only linger,service,polkit-disks,sleep-off
is "by hand: the three steps done by hand are seen as installed" "$(grep -cE '^(linger +required|service +required|sleep-off +recommended) +installed' "$OUT")" 3
has "by hand: the older rule of the labels differs, and says which disks it allows" '^polkit-disks +recommended +differs .*only the disks labelled "ExtremePro", "HDD Backup"'
go "" -- install/install.sh --yes --profile campaign --only linger,service,sleep-off
is "by hand: --yes runs no command" "$(cmds)" 0
no_f "by hand: nothing recorded as installed by the script" "$S/home/.local/state/meteorlink/install-manifest"
FROM=""; WS=""; BASLER=""

echo "7b. the network: roles of the interfaces, the way back in, the rule of NetworkManager, the former Avahi file"
new_scn net
PSK='Obs3rv atory!'
go "$(printf 'yes\nclient\n192.168.5.20/24\n192.168.5.1\n\nserver\n\nclient\nObservatory\n%s\n%s\n\nno\nyes\nno\n' "$PSK" "$PSK")" -- install/install.sh --profile campaign --only net-roles
is "net-roles: exit code 0" "$RC" 0
has "net-roles: dangerous, the word yes is asked" 'DANGER: an interface may leave the network it is on'
has "net-roles: the role now of each interface is shown" "Ethernet eth0, now client, address given by the network \('Wired connection 1'\)"
is "net-roles: the networks seen are listed once each, the hidden one left out" "$(grep -c '^      Observatory ' "$OUT")/$(grep -c '^       ' "$OUT" | tr -d ' ')" 1/0
is "net-roles: eth0 client with a fixed address" "$(sed -n '3,6p' "$S/stub/nm/meteorlink-eth0" | tr '\n' ' ')" 'eth0 192.168.5.20/24 802-3-ethernet manual '
is "net-roles: eth1 serves a network, 10.44.0.1/24 proposed for the second port" "$(sed -n '3,6p' "$S/stub/nm/meteorlink-eth1" | tr '\n' ' ')" 'eth1 10.44.0.1/24 802-3-ethernet shared '
is "net-roles: the Wi-Fi joins the network chosen" "$(sed -n '2,3p;5p;7p' "$S/stub/nm/meteorlink-wlan7" | tr '\n' ' ')" 'Observatory wlan7 802-11-wireless infrastructure '
is "net-roles: the connections start at boot before those of the system" "$(grep -c '^nmcli connection add .*autoconnect yes connection.autoconnect-priority 100' "$LOG")" 3
is "net-roles: the router and the name server of the fixed address" "$(grep -c 'ipv4.gateway 192.168.5.1 ipv4.dns 192.168.5.1' "$LOG")" 1
hasnt "net-roles: the passphrase is not in the output" 'Obs3rv'
has "net-roles: it is masked in the printed command" 'wifi-sec.psk \*{8}'
is "net-roles: the passphrase is in no file of the home, nmcli not through sudo" "$(grep -rl 'Obs3rv' "$S/home" | wc -l | tr -d ' ')/$(grep -c '^sudo nmcli' "$LOG")" 0/0
is "net-roles: the way back in proposed is the port that serves" "$(sed -n 's/^rescue = //p' "$S/home/.config/meteorlink/network.toml")" '"eth1"'
is "net-roles: only the connection confirmed with the word yes is started" "$(grep '^nmcli connection up' "$LOG")" 'nmcli connection up meteorlink-eth1'
go "" -- install/install.sh --check --profile campaign --only net-roles
has "net-roles: --check sees it installed and gives the way back in" '^net-roles +optional +installed +way back in: eth1'
: > "$LOG"
go "$(printf 'y\nyes\nserver\n\nkeep\nkeep\n\nno\n')" -- install/install.sh --profile campaign --only net-roles
is "net-roles, again: the connection of eth0 is changed, not made twice" "$(grep -c '^nmcli connection modify meteorlink-eth0 ipv4.method shared ipv4.addresses 10.43.0.1/24' "$LOG")/$(grep -c '^nmcli connection add' "$LOG")/$(sed -n 6p "$S/stub/nm/meteorlink-eth0")" 1/0/shared
is "net-roles, again: the answers of the first run are proposed" "$(grep -c 'Wi-Fi wlan7, now not connected. Role (ap/client/keep) \[client\]' "$OUT")" 1
go "$(printf 'n\n')" -- install/install.sh --profile campaign --only net-roles
is "net-roles: run again only when asked" "$(grep -c '^nmcli connection modify' "$LOG")" 1
# nothing is made before every question is answered: a passphrase typed wrong, an address refused, a right missing
NCH() { grep -cE '^nmcli connection (add|modify|delete|up)' "$LOG" || true; }
N0="$(NCH)"
go "$(printf 'y\nyes\nclient\ndhcp\nkeep\nclient\nObservatory\nn\nabcd1234\ndifferent\n')" -- install/install.sh --profile campaign --only net-roles
is "net-roles: a passphrase typed wrong after a role was chosen: failure, and no connection made nor changed" "$((RC != 0))/$(($(NCH) - N0))/$(grep -c 'the two entries differ' "$OUT")" 1/0/1
go "$(printf 'y\nyes\nkeep\nserver\n10.44.0.1\n192.168.1.9/24\n8.8.8.1/24\n')" -- install/install.sh --profile campaign --only net-roles
has "net-roles: an address without its prefix is refused, and asked again" '10.44.0.1: not an IPv4 address with its prefix'
has "net-roles: a network served that overlaps the one of another interface is refused" '192.168.1.9/24: it overlaps 192.168.1.50/24, the network of eth0'
has "net-roles: a network served is private" '8.8.8.1/24: a network served has a private address'
is "net-roles: three refusals: failure, nothing made nor changed" "$((RC != 0))/$(($(NCH) - N0))" 1/0
echo auth > "$S/stub/nm-perm"
go "$(printf 'y\nyes\nserver\n\n')" -- install/install.sh --profile campaign --only net-roles
is "net-roles: NetworkManager would refuse this session (SSH without polkit-net): said before any question" "$((RC != 0))/$(grep -c 'install/install.sh --only polkit-net' "$OUT")/$(grep -c 'Role (' "$OUT")/$(($(NCH) - N0))" 1/1/0/0
rm "$S/stub/nm-perm"
# the way back in changed and a router dropped in a later run: written without a second question, no backup left
go "$(printf 'y\nyes\nclient\n192.168.5.20/24\nnone\nnone\nkeep\nkeep\neth0\nno\n')" -- install/install.sh --profile campaign --only net-roles
is "net-roles: the way back in typed is the one written (no second question that keeps the old one)" "$RC/$(sed -n 's/^rescue = //p' "$S/home/.config/meteorlink/network.toml")/$(ls "$S/home/.config/meteorlink" | wc -l | tr -d ' ')" '0/"eth0"/1'
is "net-roles: 'none' drops the router and the name servers saved by an earlier run" "$(grep -c '^nmcli connection modify meteorlink-eth0 ipv4.method manual ipv4.addresses 192.168.5.20/24 ipv4.gateway  ipv4.dns  ipv6.method auto' "$LOG")" 1
has "net-roles: a way back in that serves nothing is said" 'NOTE: eth0 neither serves a network nor is the access point'
printf 'rescue = "eth9"\n' > "$S/home/.config/meteorlink/network.toml"
go "" -- install/install.sh --check --profile campaign --only net-roles
has "net-roles: --check says a way back in that is not an interface protects nothing" '^net-roles +optional +differs +the way back in, eth9, is not an interface'
go "$(printf 'yes\nkeep\nkeep\nkeep\n\n')" -- install/install.sh --profile campaign --only net-roles
has "net-roles: a way back in saved that is gone is not proposed" 'the way back in saved, eth9, is not an interface of this machine any more'
is "net-roles: none is proposed instead" "$(sed -n 's/^rescue = //p' "$S/home/.config/meteorlink/network.toml")" '"none"'
go "$(printf 'y\n\n')" -- install/install.sh --profile campaign --only polkit-net
R2="$S/root/etc/polkit-1/rules.d/50-meteorlink-network.rules"
is "polkit-net: the rule is for this user and NetworkManager only, not the name of the machine" "$(grep -c "subject.user == \"$(id -un)\"" "$R2")/$(grep -c '"org.freedesktop.NetworkManager.' "$R2")/$(grep -v '^//' "$R2" | grep -c hostname)" 1/9/0
is "polkit-net: checkpoint-rollback allowed (a change undone by itself)" "$(grep -c '"org.freedesktop.NetworkManager.checkpoint-rollback"$' "$R2")" 1
go "" -- install/install.sh --check --profile campaign --only polkit-net,polkit-disks
has "polkit-net: --check sees it installed" '^polkit-net +recommended +installed'
hasnt "polkit-disks: the rule of the network is not taken for an older rule of the disks" 'only an older rule is there'
mkdir -p "$S/root/etc/avahi"
printf '[server]\n# MeteorLink (install step mdns): the name is published on the Wi-Fi of the access point only, in IPv4.\nallow-interfaces=wlan7\nuse-ipv6=no\n#use-ipv6=yes\n#allow-interfaces=eth0\n[publish]\npublish-aaaa-on-ipv4=no\n' > "$S/root/etc/avahi/avahi-daemon.conf"
mkdir -p "$S/stub/dpkg"; touch "$S/stub/dpkg/avahi-daemon" "$S/stub/dpkg/nftables"
go "" -- install/install.sh --check --profile campaign --only mdns,http-port
has "mdns: the file of the former version (Wi-Fi only) is seen as to change" 'avahi-daemon.conf publishes the name on wlan7 only'
go "$(printf 'y\ny\n')" -- install/install.sh --profile campaign --only mdns
A="$S/root/etc/avahi/avahi-daemon.conf"
is "mdns: the former mark and its allow-interfaces line are gone, the package's comment kept" "$(grep -c 'Wi-Fi of the access point only' "$A")/$(grep -c '^allow-interfaces=' "$A")/$(grep -c '^#allow-interfaces=eth0$' "$A")/$(grep -c 'every network of the machine' "$A")" 0/0/1/1
mkdir -p "$S/root/etc/meteorlink"
printf 'table ip meteorlink {\n\tchain prerouting {\n\t\tiifname "wlan7" fib daddr type local tcp dport 80 redirect to :8765\n\t}\n}\n' > "$S/root/etc/meteorlink/http-redirect.nft"
go "" -- install/install.sh --check --profile campaign --only http-port
has "http-port: the file of the former version (Wi-Fi only) is seen as to change" 'http-redirect.nft sends port 80 of wlan7 only'
rm "$S/stub/nm/meteorlink-wlan7"   # deleted from the Machine tab meanwhile
go "$(for i in $(seq 10); do echo yes; done)" -- install/uninstall.sh --only net-roles
has "uninstall net-roles: a connection deleted meanwhile is forgotten, not asked about for ever" "the connection 'meteorlink-wlan7' is gone already"
is "uninstall net-roles: the connections made are deleted, the way back in forgotten" "$(ls "$S/stub/nm" | tr '\n' ' ')/$(ls "$S/home/.config/meteorlink" 2> /dev/null | wc -l | tr -d ' ')" '/0'
is "nothing escaped the test folder" "$(grep -c ESCAPE "$LOG")" 0

echo "7c. Ubuntu Server (a Raspberry Pi 5): no desktop, the network held by systemd-networkd"
new_scn server
mkdir -p "$S/root/etc/netplan" "$S/root/etc/cloud" "$S/root/proc"
printf 'network:\n  version: 2\n  wifis:\n    wlan7:\n      dhcp4: true\n' > "$S/root/etc/netplan/50-cloud-init.yaml"
printf 'MemTotal:        4007812 kB\n' > "$S/root/proc/meminfo"
printf 'eth0\nwlan7\n' > "$S/stub/unmanaged"
go "" -- install/install.sh --check --profile campaign
has "server: the step network-manager says what it does not hold" '^network-manager +recommended +missing +not managed by NetworkManager: eth0 wlan7'
hasnt "server: no step of a desktop" '^(rdp|rfkill-udev|bt-audio-user|audio-greeter|audio-group|indexer-off) '
has "server: the sound is offered, as an option" '^audio +optional +missing +packages to install: pipewire pipewire-bin wireplumber libspa-0.2-bluetooth$'
has "server: the Bluetooth too, apart" '^bluetooth +optional +missing +packages to install: bluez$'
go "" -- install/install.sh --yes --profile campaign
is "server: --yes alone installs no sound" "$(grep -c 'apt-get install.*wireplumber' "$LOG")" 0
go "" -- install/install.sh --yes --optional --profile campaign --only bluetooth
is "bluetooth alone: BlueZ and its service, no sound system" "$(grep -c -e '^sudo apt-get install -y bluez$' -e '^sudo systemctl enable --now bluetooth.service' "$LOG")/$(grep -c 'pipewire' "$LOG")" '2/0'
go "" -- install/install.sh --check --profile campaign
has "bluetooth: installed, the sound still missing" '^bluetooth +optional +installed'
has "bluetooth: installed, the sound still missing (audio)" '^audio +optional +missing'
go "" -- install/install.sh --yes --optional --profile campaign --only audio
is "audio: the packages and the services of the user, BlueZ left alone" "$(grep -c -e '^sudo apt-get install -y pipewire pipewire-bin wireplumber libspa-0.2-bluetooth$' -e '^systemctl(user) enable pipewire.socket pipewire.service wireplumber.service' "$LOG")/$(grep -c 'apt-get install.*bluez' "$LOG")" '2/2'
yes_f "audio: Bluetooth speakers without a seat" "$S/home/.config/wireplumber/wireplumber.conf.d/51-bluez-no-seat.conf"
go "" -- install/install.sh --check --profile campaign
has "audio: installed" '^audio +optional +installed'
has "audio: the steps of the sound are offered now" '^audio-group +optional'
hasnt "audio: still no step of a desktop" '^(rdp|audio-greeter|indexer-off) '
go "$(for i in $(seq 10); do echo yes; done)" -- install/uninstall.sh --only audio,bt-audio-user
is "audio: removed with its packages, Bluetooth kept" "$(grep -c -e '^sudo apt-get remove -y pipewire pipewire-bin wireplumber libspa-0.2-bluetooth$' "$LOG")/$(grep -c 'disable.*bluetooth.service' "$LOG")/$(ls "$S/home/.config/wireplumber/wireplumber.conf.d" 2> /dev/null | wc -l | tr -d ' ')" '1/0/0'
go "$(for i in $(seq 10); do echo yes; done)" -- install/uninstall.sh --only bluetooth
is "bluetooth: removed with its package" "$(grep -c -e '^sudo apt-get remove -y bluez$' -e '^sudo systemctl disable.*bluetooth.service' "$LOG")" 2
WCU="$S/root/etc/systemd/system/meteorlink-wifi-country.service"
go "" -- install/install.sh --check --profile campaign
has "wifi-country: offered on a machine with a Wi-Fi card, no country yet" '^wifi-country +optional +missing +no country chosen with this script; the radio follows the rules common to every country now'
go "" -- install/install.sh --yes --optional --profile campaign --only wifi-country
no_f "wifi-country, --yes without a country known: nothing written" "$WCU"
has "wifi-country, --yes without a country known: said, the step is left out" 'give it in METEORLINK_WIFI_COUNTRY'
go "$(printf 'y\nfrance\nfr\n')" -- install/install.sh --optional --profile campaign --only wifi-country
has "wifi-country: a word is not a country" "not a country: 'france'"
is "wifi-country: the unit sets FR before NetworkManager" "$(grep -c -e '^ExecStart=/usr/sbin/iw reg set FR$' -e '^Before=NetworkManager.service' "$WCU")" 2
is "wifi-country: enabled, and run right away" "$(grep -c -e '^sudo systemctl enable meteorlink-wifi-country.service' -e '^sudo systemctl restart meteorlink-wifi-country.service' "$LOG")" 2
go "" -- install/install.sh --check --profile campaign
has "wifi-country: the radio does not follow it yet" '^wifi-country +optional +differs +the country chosen is FR, the radio follows no country now'
echo FR > "$S/stub/regdom"   # what the unit does when it runs
go "" -- install/install.sh --check --profile campaign
has "wifi-country: installed" '^wifi-country +optional +installed +country FR, set at every boot'
EXTRA_ENV="METEORLINK_WIFI_COUNTRY=be" go "" -- install/install.sh --yes --optional --profile campaign --only wifi-country
is "wifi-country: another country, given in advance" "$(grep -c '^ExecStart=/usr/sbin/iw reg set BE$' "$WCU")" 1
go "$(for i in $(seq 10); do echo yes; done)" -- install/uninstall.sh --only wifi-country
no_f "wifi-country: removed" "$WCU"
is "wifi-country: its unit disabled" "$(grep -c '^sudo systemctl disable.*meteorlink-wifi-country.service' "$LOG")" 1
rm -f "$S/stub/regdom"
go "" -- install/install.sh --yes --profile campaign
no_f "server: --yes does not touch the network" "$S/root/etc/netplan/90-meteorlink.yaml"
yes_f "server: the power button through logind" "$S/root/etc/systemd/logind.conf.d/50-meteorlink-power-key.conf"
no_f "server: ... and nothing for a desktop" "$S/root/etc/dconf/db/local.d/50-meteorlink-power-key"
is "server: ... dconf is never called" "$(grep -c 'dconf' "$LOG")" 0
is "server: FMDT built by 2 compilers at most with 4 GB of memory" "$(grep -c '^make -C .*fmdt.* -j [12]$' "$LOG")" 1
go "" -- install/install.sh --check --profile campaign
has "server: the power button seen as done" '^power-key +recommended +installed +.*\(logind\)'
go "yes
" -- install/install.sh --only wifi-ap --profile campaign
has "server: no access point before NetworkManager is in charge" 'install the step network-manager first'
echo yes > "$S/stub/netplan-bad"
go "yes
" -- install/install.sh --only network-manager --profile campaign
is "server: a netplan configuration that is refused: exit code 1" "$RC" 1
no_f "server: ... and the file is taken out again" "$S/root/etc/netplan/90-meteorlink.yaml"
echo no > "$S/stub/netplan-bad"
go "yes
" -- install/install.sh --only network-manager --profile campaign
is "server: NetworkManager for every interface, a file only root reads" "$(grep -c '^  renderer: NetworkManager$' "$S/root/etc/netplan/90-meteorlink.yaml") $(ls -l "$S/root/etc/netplan/90-meteorlink.yaml" | cut -c1-10)" "1 -rw-------"
yes_f "server: the file of cloud-init is left alone" "$S/root/etc/netplan/50-cloud-init.yaml"
is "server: never applied at once" "$(grep -cE 'netplan (apply|try)' "$LOG")" 0
has "server: a reboot is asked for" 'reboot the machine \(sudo reboot\)'
is "server: not done before the reboot: said, and not a failure (the step is recommended)" "$RC $(grep -c 'recommended steps that are not installed' "$OUT")" "0 1"
echo none > "$S/stub/unmanaged"   # the reboot: NetworkManager holds every interface
go "" -- install/install.sh --check --only network-manager --profile campaign
is "server: after the reboot, installed" "$RC" 0
go "yes
meteor-pi
y
" -- install/install.sh --only hostname --profile campaign
yes_f "server: cloud-init does not give the former name back" "$S/root/etc/cloud/cloud-init.disabled"
go "yes
" -- install/uninstall.sh --only network-manager
no_f "server: uninstall takes the netplan file out" "$S/root/etc/netplan/90-meteorlink.yaml"
is "server: ... never a package that may hold the network" "$(grep 'apt-get remove' "$LOG" | grep -vc -e wireplumber -e bluez -e wireless-regdb)" 0
is "server: nothing escaped the test folder" "$(grep -c ESCAPE "$LOG")" 0

echo "8. optional steps of the campaign profile (Bluetooth, audio, indexer, firewall), then their removal"
new_scn optional
mkdir -p "$S/root/var/lib/gdm3/seat0/config" "$S/root/etc/ufw" "$S/stub/systemd/user" "$S/root/dev"
echo 'ENABLED=yes' > "$S/root/etc/ufw/ufw.conf"; echo enabled > "$S/stub/systemd/user/localsearch-3.service"; touch "$S/root/dev/rfkill"
OPT=rfkill-udev,bt-audio-user,audio-greeter,audio-group,indexer-off
go "" -- install/install.sh --yes --profile campaign --only "$OPT"
is "optional steps are not installed by --yes alone" "$(cmds)" 0
go "" -- install/install.sh --yes --optional --profile campaign --only "$OPT"
is "--yes --optional: exit code 0" "$RC" 0
is "rfkill rule as written by hand" "$(cat "$S/root/etc/udev/rules.d/71-rfkill-plugdev.rules")" 'KERNEL=="rfkill", SUBSYSTEM=="misc", GROUP="plugdev", MODE="0664"'
yes_f "user WirePlumber file" "$S/home/.config/wireplumber/wireplumber.conf.d/51-bluez-no-seat.conf"
is "greeter WirePlumber file: Bluetooth and sound card left to the user" "$(grep -c -e 'monitor.bluez = disabled' -e 'monitor.alsa = disabled' "$S/root/var/lib/gdm3/seat0/config/wireplumber/wireplumber.conf.d/51-no-bluez.conf")" 2
is "greeter WirePlumber file: owner asked for the greeter user" "$(grep -c 'sudo install -m 600 -o gdm -g nogroup' "$LOG")" 1
is "user added to group audio" "$(grep -c 'usermod -aG audio' "$LOG")" 2
is "indexer masked, autostart hidden" "$(cat "$S/stub/systemd/user/localsearch-3.service") $(tail -1 "$S/home/.config/autostart/localsearch-3.desktop")" 'masked Hidden=true'
go "" -- install/install.sh --check --profile campaign --only "$OPT"
is "four optional steps are installed" "$(grep -cE '^[a-z-]+ +optional +installed' "$OUT")" 4
has "rfkill: the rule is there but /dev/rfkill has not changed group (the fake udevadm does nothing): reported" '^rfkill-udev +optional +differs +the rule is there but /dev/rfkill still belongs'
go "" -- install/install.sh --yes --optional --profile campaign --only firewall
is "firewall: never with --yes" "$(grep -c 'ufw allow' "$LOG")" 0
go "$(printf 'yes\ny\n')" -- install/install.sh --profile campaign --only firewall
is "firewall, interactive: the dashboard port is opened" "$(grep -c '^sudo ufw allow 8765/tcp' "$LOG")" 1
go "$(i=0; while [ $i -lt 30 ]; do echo yes; i=$((i + 1)); done)" -- install/uninstall.sh
is "optional steps: the manifest is empty after uninstall" "$(wc -l < "$S/home/.local/state/meteorlink/install-manifest" | tr -d ' ')" 0
no_f "rfkill rule removed" "$S/root/etc/udev/rules.d/71-rfkill-plugdev.rules"
no_f "greeter file removed" "$S/root/var/lib/gdm3/seat0/config/wireplumber/wireplumber.conf.d/51-no-bluez.conf"
is "firewall rule closed again" "$(grep -c '^sudo ufw delete allow 8765/tcp' "$LOG")" 1
no_f "indexer autostart override removed" "$S/home/.config/autostart/localsearch-3.desktop"
is "indexer unmasked" "$(cat "$S/stub/systemd/user/localsearch-3.service" 2> /dev/null)" ''
is "nothing escaped the test folder" "$(grep -c ESCAPE "$LOG")" 0

echo "9. the least of a Campaign machine: no GPS, no Basler camera; what is recommended can be refused"
new_scn least
go "" -- install/install.sh --yes --profile campaign
is "least: --yes ends well" "$RC" 0
is "least: no GPS receiver in sight: gpsd is not installed, the time sources are left alone" "$(grep -cE 'apt-get install .*gpsd' "$LOG") $(ls "$S/root/etc/chrony/conf.d" 2> /dev/null | wc -l | tr -d ' ')" "0 0"
no_f "least: no Basler camera nor Pylon: no usbfs unit" "$S/root/etc/systemd/system/usbfs-memory.service"
no_f "least: ... and no Basler program" "$S/basler/basler_acquire"
yes_f "least: FMDT is recommended: built by --yes" "$S/ws/fmdt/build/bin/fmdt-detect-opt-no-fail"
go "" -- install/install.sh --check --profile campaign
is "least: --check is clean without GPS nor Basler" "$RC $(grep -cE '^(gps|chrony-gps|usbfs|pylon|basler-build) +optional +missing' "$OUT")" "0 5"
new_scn refuse
go "$(printf 'y\nn\nn\nn\ny\ny\n')" -- install/install.sh --profile campaign --only packages,more-packages,fmdt-src,fmdt-build,linger,service
is "refused: python3, linger and the service alone: exit code 0" "$RC" 0
is "refused: only python3 was asked to apt" "$(grep -E '^(sudo )?apt-get install' "$LOG" | grep -cvE 'install( -y)? python3$')" 0
no_f "refused: FMDT is not cloned" "$S/ws/fmdt"
has "refused: what was refused is listed, as recommended" 'recommended steps that are not installed'
go "" -- install/install.sh --check --profile campaign --only packages,more-packages,fmdt-src,fmdt-build,linger,service
is "refused: --check is clean, the three refused steps shown as recommended and missing" "$RC $(grep -cE '^(more-packages|fmdt-src|fmdt-build) +recommended +missing' "$OUT")" "0 3"

echo
echo "$PASS passed, $FAIL failed"
[ "${KEEP:-0}" != 1 ] || echo "kept: $T"
[ "$FAIL" = 0 ]
