# shellcheck shell=bash
# Step definitions shared by install.sh and uninstall.sh (sourced, never run). One table, STEPS, and for each step id
# three functions (dashes become underscores): check_<id> (read-only: sets ST and DETAIL), apply_<id>, remove_<id>.
# Kept compatible with bash 3.2 (no associative array, no mapfile) so that the tests also run on macOS.
#
# Rules every function below follows:
#   - a command that CHANGES something goes through run (printed first; only printed with --dry-run; refused in
#     --check mode: this is what guarantees that --check is read-only);
#   - a command that only READS goes through probe (or read_file for a file that may need root);
#   - a file is written through write_file: unchanged when identical, diff + confirmation (default: keep) when it
#     differs, backup next to it before it is replaced, entry in the manifest;
#   - whatever is put in place is recorded with mf_add: uninstall.sh removes only what the manifest lists.
# The caller sets: HERE (folder of the dashboard), MODE (check | install | uninstall), DRY, YES, SUDO_READ, PROFILE.

# id | title | campaign | catalog | root | danger        (req = required, opt = optional, - = not for this profile)
STEPS='
packages|Base packages (Campaign: python3 alone; Catalog: python3, numpy, zstandard, lz4, ffmpeg, git, ldap3)|req|req|root|
more-packages|Packages Campaign uses when they are there (numpy, zstandard, lz4, ffmpeg, git, udisks2, usbutils, v4l-utils, iw, iproute2, dnsmasq-base)|rec|-|root|
build-tools|Compiler, cmake and OpenCV headers|rec|opt|root|
decoder|Fast decoding of the recorded images (a small C module: meteorlink/recording/fastpix.c)|opt|opt||
pylon|Basler Pylon SDK (Basler cameras only; checked, never downloaded)|opt|-||
basler-build|Basler camera driver: build basler_acquire (Basler cameras only; drivers/basler)|opt|-||
fmdt-src|Detection software FMDT: sources (git clone)|rec|opt||
fmdt-build|Detection software FMDT: build (cmake)|rec|opt||
usbfs|usbfs memory for the USB3 camera (1000 MB, at every boot)|opt|-|root|
video-group|USB webcams opened by the service, without a desktop session (group video)|rec|-|root|
gps|GPS receiver served by gpsd|opt|-|root|
chrony-gps|Clock on the GPS only (chrony sources)|opt|-|root|danger
timesource|Time source chosen from the Machine tab (a root program run through pkexec)|rec|-|root|
cpu|Speed of the processor chosen from the Machine tab (a root program run through pkexec, and at boot)|rec|-|root|
power|Power used by the machine, shown in Monitor (a root service that only measures)|opt|-|root|
linger|Linger: user services start at boot and survive log out|req|req||
service|MeteorLink service (systemd user unit)|req|req||
polkit-disks|Mount the data disks without a desktop session (polkit)|rec|opt|root|
network-manager|NetworkManager in charge of the network (Ubuntu Server comes with systemd-networkd)|rec|-|root|danger
polkit-net|Change the network from the Machine tab without a password (polkit, NetworkManager)|rec|-|root|
sleep-off|Sleep and hibernation disabled|rec|opt|root|
power-key|A short press of the power button does nothing (system, login screen, desktop)|rec|-|root|
hostname|Name of the machine: how a computer or a phone on its networks reaches it (NAME.local)|rec|-|root|danger
ssh|SSH server|rec|opt|root|
rdp|Remote desktop (GNOME Remote Desktop, RDP, system mode; only with a graphical interface)|opt|-|root|
wifi-country|Country of the Wi-Fi radio: the channels and the power its law allows, the 5 GHz band for the access point|opt|-|root|
wifi-ap|Wi-Fi access point (NetworkManager)|opt|-||danger
net-roles|Role of each network interface (serves a network or is a client of one) and the way back in|opt|-||danger
mdns|The name of the machine published on every network of the machine (Avahi, mDNS)|rec|-|root|
http-port|Port 80 sent to the dashboard: http://NAME.local without :8765 (nftables)|rec|-|root|
firewall|Firewall (ufw): open the ports of the services above|opt|opt|root|danger
bluetooth|Bluetooth on a machine without a graphical interface: a keyboard, a mouse, a speaker (BlueZ)|opt|-|root|
audio|Sound on a machine without a graphical interface: HDMI, USB, a Bluetooth speaker (PipeWire, WirePlumber)|opt|-|root|
rfkill-udev|Bluetooth panel usable in a remote session (/dev/rfkill)|opt|-|root|
bt-audio-user|Bluetooth audio without a local seat (user WirePlumber)|opt|-||
audio-greeter|Audio left to the user by the login screen (greeter WirePlumber)|opt|-|root|
audio-group|Jack / HDMI outputs in a remote session (group audio)|opt|-|root|
indexer-off|GNOME file indexer disabled|opt|opt||
'

# ---------------------------------------------------------------------------------------------------------------- #
# Paths. METEORLINK_ROOT prefixes every system path (tests: a fake root in a temp folder); the home is $HOME.
# ---------------------------------------------------------------------------------------------------------------- #
R="${METEORLINK_ROOT:-}"; R="${R%/}"
ETC="$R/etc"
ME="$(id -un)"
STATE_DIR="$HOME/.local/state/meteorlink"               # the state directory of campaign.py
SHARE_DIR="$HOME/.local/share/meteorlink"               # frames prepared for the demo
MANIFEST="$STATE_DIR/install-manifest"
ANSWERS="$STATE_DIR/install-answers"                    # non-secret answers (device names, labels...), reused as defaults
WORKSPACE="${METEORLINK_WORKSPACE:-$(dirname "$HERE")}"  # campaign.py looks for ../fmdt by default
# the Basler driver, in this folder; METEORLINK_BASLER_DIR: tests only
ACQ_DIR="${METEORLINK_BASLER_DIR:-$HERE/drivers/basler}"
DECODER_DIR="${METEORLINK_DECODER_DIR:-$HERE/meteorlink/recording}"   # METEORLINK_DECODER_DIR: tests only
FMDT_DIR="$WORKSPACE/fmdt"
FMDT_REPO="${FMDT_REPO:-https://github.com/alsoc/fmdt.git}"
FMDT_REF="${FMDT_REF-develop}"                   # the branch that builds fmdt-detect-opt-no-fail; empty = default branch
PYLON_DIR="$R${PYLON_ROOT:-/opt/pylon}"                 # same variable as the Makefile of drivers/basler
# the service of the profile (step service): known once the profile is, so asked through functions
dash_unit() { if [ "$PROFILE" = catalog ]; then echo meteorlink-catalog.service; else echo meteorlink-campaign.service; fi; }
dash_unit_file() { printf '%s' "$HOME/.config/systemd/user/$(dash_unit)"; }
POLKIT_FILE="$ETC/polkit-1/rules.d/50-meteor-disks.rules"
NET_RULE="$ETC/polkit-1/rules.d/50-meteorlink-network.rules"
NETPLAN_FILE="$ETC/netplan/90-meteorlink.yaml"           # NetworkManager in charge of every interface (Ubuntu Server)
CLOUD_OFF="$ETC/cloud/cloud-init.disabled"             # cloud-init does nothing at boot when this file exists
NET_CONF="${XDG_CONFIG_HOME:-$HOME/.config}/meteorlink/network.toml"   # the way back in, read by Campaign
USBFS_UNIT="$ETC/systemd/system/usbfs-memory.service"
USBFS_PARAM="$R/sys/module/usbcore/parameters/usbfs_memory_mb"
GPSD_FILE="$ETC/default/gpsd"
CHRONY_GPS="$ETC/chrony/conf.d/gps.conf"
CHRONY_POOLS="$ETC/chrony/sources.d/ubuntu-ntp-pools.sources"
TS_PROG=/usr/local/sbin/meteorlink-timesource            # the path polkit sees (without the test prefix)
TS_HELPER="$R$TS_PROG"
TS_RULE="$ETC/polkit-1/rules.d/50-meteorlink-timesource.rules"
TS_DHCP="$ETC/NetworkManager/dispatcher.d/20-chrony-dhcp"   # takes the place of the one of /usr/lib (chrony package)
CPU_PROG=/usr/local/sbin/meteorlink-cpu
CPU_HELPER="$R$CPU_PROG"
CPU_RULE="$ETC/polkit-1/rules.d/50-meteorlink-cpu.rules"
CPU_UNIT=meteorlink-cpu.service
CPU_UNIT_FILE="$ETC/systemd/system/$CPU_UNIT"
POWER_PROG=/usr/local/sbin/meteorlink-power
POWER_HELPER="$R$POWER_PROG"
POWER_UNIT=meteorlink-power.service
POWER_UNIT_FILE="$ETC/systemd/system/$POWER_UNIT"
HOSTS_FILE="$ETC/hosts"
AVAHI_CONF="$ETC/avahi/avahi-daemon.conf"
HTTP_NFT_PATH=/etc/meteorlink/http-redirect.nft                 # the path the unit names (without the test prefix)
HTTP_NFT="$R$HTTP_NFT_PATH"
HTTP_UNIT=meteorlink-http.service
HTTP_UNIT_FILE="$ETC/systemd/system/$HTTP_UNIT"
NAME_DEFAULT=meteorlink
WIFI_COUNTRY_UNIT=meteorlink-wifi-country.service
WIFI_COUNTRY_UNIT_FILE="$ETC/systemd/system/$WIFI_COUNTRY_UNIT"
ZONE_TAB="$R/usr/share/zoneinfo/zone1970.tab"
RFKILL_RULE="$ETC/udev/rules.d/71-rfkill-plugdev.rules"
WP_USER_CONF="$HOME/.config/wireplumber/wireplumber.conf.d/51-bluez-no-seat.conf"
IDX_UNITS="localsearch-3.service localsearch-control-3.service localsearch-writeback-3.service"
IDX_AUTOSTART="$HOME/.config/autostart/localsearch-3.desktop"
SLEEP_TARGETS="sleep.target suspend.target hibernate.target hybrid-sleep.target"
PK_LOGIND="$ETC/systemd/logind.conf.d/50-meteorlink-power-key.conf"
PK_GDM_DIR="$R/usr/share/gdm/dconf"                        # compiled into the settings of the login screen (gdm3)
PK_GDM="$PK_GDM_DIR/95-meteorlink-power-key"
PK_PROFILE="$ETC/dconf/profile/user"                    # the desktop sessions: user settings over the system ones
PK_LOCAL="$ETC/dconf/db/local.d/50-meteorlink-power-key"
STAMP="$(date +%Y%m%d-%H%M%S)"
TMPD=""
APT_UPDATED=0
NEXT=""                                                 # what the operator has to do after the run, one per line
PKGS_MIN="python3"                                        # all that Campaign needs to run
PKGS_BASE="python3 python3-numpy python3-zstandard python3-lz4 ffmpeg git"   # zstandard, lz4: the compressed segments (.binz)
PKGS_CAMPAIGN="udisks2 usbutils v4l-utils iw iproute2 dnsmasq-base"   # iw, ip: the network as the Machine tab reads it; dnsmasq: the addresses of a network served
PKGS_AUDIO="pipewire pipewire-bin wireplumber libspa-0.2-bluetooth"   # pw-cat, pw-dump; wpctl; the sound of a Bluetooth speaker
PKGS_BLUETOOTH="bluez"                                   # bluetoothd, bluetoothctl
PKGS_CATALOG="python3-ldap3"                               # the accounts: groups from the LDAP
PKGS_BUILD="build-essential cmake libopencv-dev libzstd-dev zlib1g-dev"   # libzstd-dev: the zstd segments (Basler driver, decoder); zlib1g-dev: their CRC

# ---------------------------------------------------------------------------------------------------------------- #
# Output, questions
# ---------------------------------------------------------------------------------------------------------------- #
say()  { printf '%s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '(WW) %s\n' "$*" >&2; }
die()  { printf '(EE) %s\n' "$*" >&2; exit 2; }
next() { case "$NEXT" in *"$1"*) ;; *) NEXT="$NEXT$1
";; esac; }
cleanup() { [ -z "$TMPD" ] || rm -rf "$TMPD"; }
trap cleanup EXIT
# scratch files (new content of a file before it is installed): made by the drivers, never in --check mode
init_tmp() { TMPD="$(mktemp -d "${TMPDIR:-/tmp}/meteorlink.XXXXXX")"; }
tmpf() { [ -n "$TMPD" ] || die "BUG: no scratch folder"; printf '%s/%s' "$TMPD" "$1"; }

# confirm "question" y|n : 0 = yes. With --yes, or when the input is closed, the default is the answer.
confirm() {
    local ans=""
    if [ "$YES" = 1 ]; then say "$1 -> $([ "$2" = y ] && echo yes || echo no) (--yes)"; [ "$2" = y ]; return; fi
    printf '%s %s ' "$1" "$([ "$2" = y ] && echo '[Y/n]' || echo '[y/N]')"
    IFS= read -r ans || echo
    case "$ans" in y|Y|yes|YES) return 0 ;; n|N|no|NO) return 1 ;; *) [ "$2" = y ] ;; esac
}
# Dangerous actions: never with --yes, and the whole word has to be typed.
confirm_danger() {
    local ans=""
    if [ "$YES" = 1 ]; then say "$1 -> no (a dangerous step is never run with --yes)"; return 1; fi
    printf '%s Type yes to go on: ' "$1"
    IFS= read -r ans || echo
    [ "$ans" = yes ]
}
# Non-secret answers: environment METEORLINK_<KEY>, else the value saved by a previous run, else the detected default.
answer_saved() { [ ! -f "$ANSWERS" ] || sed -n "s/^$1=//p" "$ANSWERS" | tail -1; }
answer_get() {
    local v=""
    eval "v=\${METEORLINK_$1-}"
    [ -n "$v" ] || v="$(answer_saved "$1")"
    [ -n "$v" ] && printf '%s' "$v"
}
answer_set() {
    [ "$DRY" = 0 ] && [ "$MODE" = install ] || return 0
    [ "$(answer_saved "$1")" != "$2" ] || return 0      # unchanged: the file is not rewritten
    mkdir -p "$STATE_DIR"
    { [ ! -f "$ANSWERS" ] || grep -v "^$1=" "$ANSWERS" || true; printf '%s=%s\n' "$1" "$2"; } > "$ANSWERS.tmp"
    mv "$ANSWERS.tmp" "$ANSWERS"
}
# ask_value KEY "question" default : the answer is in VALUE (and saved)
ask_value() {
    local def ans=""
    def="$(answer_get "$1")" || def="$3"
    if [ "$YES" = 1 ]; then VALUE="$def"; info "$2: ${def:-(empty)} (--yes)"
    else
        printf '    %s [%s]: ' "$2" "$def"
        IFS= read -r ans || echo
        VALUE="${ans:-$def}"
    fi
    answer_set "$1" "$VALUE"
}
# ask_secret "what" min max : typed twice, never echoed; the value is in SECRET (never printed, never stored)
ask_secret() {
    local a="" b=""
    SECRET=""
    [ "$YES" = 0 ] || { info "$1: a secret is never taken from --yes"; return 1; }
    printf '    %s (%s to %s characters, not shown): ' "$1" "$2" "$3"; IFS= read -r -s a || a=""; echo
    printf '    again: '; IFS= read -r -s b || b=""; echo
    [ "$a" = "$b" ] || { info "the two entries differ"; return 1; }
    [ "${#a}" -ge "$2" ] && [ "${#a}" -le "$3" ] || { info "it must have $2 to $3 characters"; return 1; }
    SECRET="$a"
}

# ---------------------------------------------------------------------------------------------------------------- #
# The only two ways to call an external command
# ---------------------------------------------------------------------------------------------------------------- #
probe() { "$@"; }                                       # reads only; also runs in --check and --dry-run
RUN_REDACT=""                                           # an argument equal to this value is printed as ********
run() {                                                 # run [--root] [--stdin] command...
    local root=0 stdin=0 line="" a
    while :; do case "${1:-}" in --root) root=1; shift ;; --stdin) stdin=1; shift ;; *) break ;; esac; done
    [ "$MODE" != check ] || die "BUG: --check reached a command that changes the system: $*"
    for a in "$@"; do
        if [ -n "$RUN_REDACT" ] && [ "$a" = "$RUN_REDACT" ]; then line="$line ********"; else line="$line $(printf '%q' "$a")"; fi
    done
    if [ "$root" = 1 ]; then say "  # sudo$line"; else say "  \$$line"; fi
    if [ "$DRY" = 1 ]; then [ "$stdin" = 0 ] || cat > /dev/null; return 0; fi
    if [ "$root" = 1 ]; then sudo "$@"; else "$@"; fi
}
sudo_probe() { printf '  # sudo %s   (read only)\n' "$*" >&2; sudo "$@"; }
have() { command -v "$1" > /dev/null 2>&1; }

# path_state FILE : yes | no | unknown (a folder on the way cannot be entered without root)
path_state() {
    local d
    if [ -e "$1" ]; then echo yes; return; fi
    d="$(dirname "$1")"
    while [ ! -e "$d" ]; do d="$(dirname "$d")"; done
    if [ -x "$d" ]; then echo no; else echo unknown; fi
}
# read_file FILE : content on stdout. 0 = read, 1 = no such file, 2 = cannot tell without root (sudo is used, for
# reading only, when SUDO_READ=1: install.sh when it is not a dry run, --check --sudo).
read_file() {
    case "$(path_state "$1")" in
        yes) if [ -r "$1" ]; then cat "$1"; elif [ "$SUDO_READ" = 1 ]; then sudo_probe cat "$1"; else return 2; fi ;;
        no) return 1 ;;
        *) [ "$SUDO_READ" = 1 ] || return 2
           if sudo_probe test -e "$1"; then sudo_probe cat "$1"; else return 1; fi ;;
    esac
}
# file_cmp FILE "expected content" : 0 = same, 1 = differs, 2 = no such file, 3 = cannot tell without root
file_cmp() {
    local cur rc=0
    cur="$(read_file "$1")" || rc=$?
    case "$rc" in 1) return 2 ;; 2) return 3 ;; esac
    [ "$cur" = "$2" ]
}

# ---------------------------------------------------------------------------------------------------------------- #
# Manifest: one line per thing put in place, step|kind|arguments... Only the first entry for a given thing is kept:
# it describes the state before the installation (e.g. the backup of the original file).
# ---------------------------------------------------------------------------------------------------------------- #
mf_add() {
    local line l
    line="$(IFS='|'; printf '%s' "$*")"
    if [ "$DRY" = 1 ]; then info "(would be recorded in the manifest: $line)"; return 0; fi
    mkdir -p "$STATE_DIR"
    [ -f "$MANIFEST" ] || : > "$MANIFEST"
    while IFS= read -r l; do case "$l|" in "$1|$2|$3|"*) return 0 ;; esac; done < "$MANIFEST"
    printf '%s\n' "$line" >> "$MANIFEST"
}
mf_lines() {                                            # mf_lines step [kind] : the matching lines
    local l
    [ -f "$MANIFEST" ] || return 0
    while IFS= read -r l; do case "$l" in "$1|${2:-}"*) printf '%s\n' "$l" ;; esac; done < "$MANIFEST"
}
mf_del() {                                              # mf_del "exact line"
    [ "$DRY" = 0 ] || return 0
    { grep -vxF -- "$1" "$MANIFEST" || true; } > "$MANIFEST.tmp"
    mv "$MANIFEST.tmp" "$MANIFEST"
}

# show_diff FILE "new content" : what would change in an existing file (used before the question of a step that
# "differs", so that the difference is seen even when the answer is to keep the file, and with --yes)
DIFF_SHOWN=""
show_diff() {
    local cur rc=0
    cur="$(read_file "$1")" || rc=$?
    [ "$rc" = 0 ] && [ "$cur" != "$2" ] || return 0
    info "$1 differs from what this script writes (- existing, + new):"
    diff -u <(printf '%s\n' "$cur") <(printf '%s\n' "$2") | sed -e '1,2d' -e 's/^/      /' || true
    DIFF_SHOWN="$DIFF_SHOWN|$1|"
}

# write_file [--root] [--owner user:group] [--replace] STEP SOURCE DEST MODE
# 0 = written or already identical (WF=written|same), 10 = the existing file was kept (WF=kept), 1 = failure.
# --replace: a file of our own whose content was just chosen by an answer: replaced without a second question and
# without a backup.
WF=""
write_file() {
    local rootopt="" root=0 owner="" force=0 step src dest mode cur rc=0 bak="-"
    while :; do case "$1" in --root) rootopt=--root; root=1; shift ;; --owner) owner="$2"; shift 2 ;; --replace) force=1; shift ;; *) break ;; esac; done
    step="$1"; src="$2"; dest="$3"; mode="$4"; WF=""
    cur="$(tmpf current)"
    read_file "$dest" > "$cur" || rc=$?
    if [ "$rc" = 2 ]; then info "$dest cannot be read without root: a real run compares it first, and asks before replacing it"; fi
    if [ "$rc" = 0 ]; then
        if cmp -s "$cur" "$src"; then WF=same; info "$dest is already as expected: not rewritten"; return 0; fi
        case "$DIFF_SHOWN" in
            *"|$dest|"*) ;;
            *) info "$dest exists and differs from what this script writes (- existing, + new):"
               diff -u "$cur" "$src" | sed -e '1,2d' -e 's/^/      /' || true ;;
        esac
        if [ "$force" = 0 ] && ! confirm "    Replace it (a backup is made next to it first)?" n; then WF=kept; info "kept: $dest"; return 10; fi
        if [ "$force" = 0 ]; then
            bak="$dest.meteorlink-bak-$STAMP"
            case "$(dirname "$dest")" in   # a folder whose every file is run: the backup hidden (dot) and not executable
                */dispatcher.d|*/dispatcher.d/*) bak="$(dirname "$dest")/.$(basename "$dest").meteorlink-bak-$STAMP" ;;
            esac
            run $rootopt cp -p "$dest" "$bak" || return 1
            case "$bak" in */.*) run $rootopt chmod a-x "$bak" || return 1 ;; esac
        fi
    fi
    if [ ! -d "$(dirname "$dest")" ]; then run $rootopt install -d "$(dirname "$dest")" || return 1; fi
    if [ -n "$owner" ]; then run $rootopt install -m "$mode" -o "${owner%:*}" -g "${owner#*:}" "$src" "$dest" || return 1
    else run $rootopt install -m "$mode" "$src" "$dest" || return 1; fi
    mf_add "$step" file "$dest" "$bak" "$root"
    WF=written
}

# ---------------------------------------------------------------------------------------------------------------- #
# Small probes shared by the steps
# ---------------------------------------------------------------------------------------------------------------- #
st() { ST="$1"; DETAIL="$2"; }
pkg_installed() {
    [ "$(probe dpkg-query -W -f='${Status}' "$1" 2> /dev/null || true)" = "install ok installed" ] && return 0
    # numpy may also come from somewhere else than the Ubuntu package: what matters is that campaign.py can import it
    [ "$1" = python3-numpy ] && probe python3 -B -c 'import numpy' > /dev/null 2>&1
}
pkgs_missing() { local p; for p in "$@"; do pkg_installed "$p" || printf '%s ' "$p"; done; }
pkgs_state() {
    local miss; miss="$(pkgs_missing "$@")"
    if [ -z "$miss" ]; then st installed "packages $*"; else st missing "packages to install: ${miss% }"; fi
}
apt_install() {                                         # apt_install STEP package...
    local step="$1" miss p; shift
    miss="$(pkgs_missing "$@")"
    [ -n "$miss" ] || { info "packages already installed: $*"; return 0; }
    if [ "$APT_UPDATED" = 0 ]; then run --root apt-get update || return 1; APT_UPDATED=1; fi
    # shellcheck disable=SC2086
    run --root apt-get install -y $miss || return 1
    for p in $miss; do mf_add "$step" pkg "$p"; done
}
unit_state() { probe systemctl "$@" 2> /dev/null | head -1 || true; }   # unit_state [--user] is-enabled UNIT
# enable_units STEP user|system [--now] unit... : only the units that were not enabled before go to the manifest
enable_units() {
    local step="$1" scope="$2" now="" opt="" u new=""
    shift 2
    if [ "$1" = --now ]; then now=--now; shift; fi
    [ "$scope" != user ] || opt=--user
    for u in "$@"; do [ "$(unit_state $opt is-enabled "$u")" = enabled ] || new="$new $u"; done
    if [ "$scope" = user ]; then run systemctl --user enable $now "$@" || return 1
    else run --root systemctl enable $now "$@" || return 1; fi
    [ -z "$new" ] || mf_add "$step" unit-enable "$scope" "${new# }"
}
git_desc() {                                            # one line about a clone: branch @ commit, origin
    local d="$1" b c o
    b="$(probe git -C "$d" rev-parse --abbrev-ref HEAD 2> /dev/null || true)"
    c="$(probe git -C "$d" rev-parse --short HEAD 2> /dev/null || true)"
    o="$(probe git -C "$d" remote get-url origin 2> /dev/null || true)"
    printf '%s @ %s, origin %s' "${b:-?}" "${c:-?}" "${o:-?}"
}

# ================================================================================================================ #
# packages, build-tools
# ================================================================================================================ #
pkgs_of_profile() { if [ "$PROFILE" = campaign ]; then echo "$PKGS_MIN"; else echo "$PKGS_BASE $PKGS_CATALOG"; fi; }
check_packages() { pkgs_state $(pkgs_of_profile); }
apply_packages() { apt_install packages $(pkgs_of_profile); }
remove_packages() { rm_pkgs packages; }

# Campaign runs with python3 alone and adapts: no sound and slower images without numpy, no compressed segment without
# zstandard or lz4, no video, clip nor demo camera without ffmpeg, no external disk mounted without udisks2...
pkgs_more() { local p; for p in $PKGS_BASE $PKGS_CAMPAIGN; do [ "$p" = python3 ] || printf '%s ' "$p"; done; }
check_more_packages() { pkgs_state $(pkgs_more); }
apply_more_packages() { apt_install more-packages $(pkgs_more); }
remove_more_packages() { rm_pkgs more-packages; }

check_build_tools() { pkgs_state $PKGS_BUILD; }
apply_build_tools() { apt_install build-tools $PKGS_BUILD; }
remove_build_tools() { rm_pkgs build-tools; }

# decoder: the C module of the decoding; without it the pages show the same images, more slowly
check_decoder() {
    if [ ! -e "$DECODER_DIR/fastpix.so" ]; then st missing "no $DECODER_DIR/fastpix.so: the frames are decoded by Python, more slowly"
    elif [ "$DECODER_DIR/fastpix.so" -ot "$DECODER_DIR/fastpix.c" ]; then st differs "$DECODER_DIR/fastpix.so is older than its source: rebuild"
    else st installed "$DECODER_DIR/fastpix.so"; fi
}
apply_decoder() {
    local so="$DECODER_DIR/fastpix.so" had=0
    if [ "$DRY" = 0 ] && ! have cc; then info "no C compiler (cc): the step build-tools comes first"; return 11; fi
    [ ! -e "$so" ] || had=1
    # built apart, then moved: a server that runs keeps the file it has open
    if ! run cc -O3 -shared -fPIC -DFASTPIX_ZSTD -o "$so.new" "$DECODER_DIR/fastpix.c" -lzstd -lz; then
        info "without the zstd library (step build-tools: libzstd-dev): the part that does not need it is built"
        run cc -O3 -shared -fPIC -o "$so.new" "$DECODER_DIR/fastpix.c" || return 1
    fi
    run mv -f "$so.new" "$so" || return 1
    [ "$had" = 1 ] || mf_add decoder build "$so"
    [ "$(unit_state --user is-active "$(dash_unit)")" != active ] || next "Decoding: restart the service to use it: systemctl --user restart $(dash_unit)"
}
remove_decoder() { rm_builds decoder; }
wanted_decoder() { have cc; }

# ================================================================================================================ #
# pylon: the SDK is under a Basler licence, it is only looked for
# ================================================================================================================ #
pylon_config() {                                        # path of pylon-config, or nothing
    if [ -x "$PYLON_DIR/bin/pylon-config" ]; then printf '%s' "$PYLON_DIR/bin/pylon-config"
    elif have pylon-config; then command -v pylon-config; fi
}
check_pylon() {
    local pc; pc="$(pylon_config)"
    if [ -n "$pc" ]; then st installed "$pc, version $(probe "$pc" --version 2> /dev/null | head -1 || echo '?')"
    elif [ -d "$PYLON_DIR" ]; then st differs "$PYLON_DIR exists but has no bin/pylon-config (incomplete installation?)"
    else st missing "no $PYLON_DIR and no pylon-config in the PATH"; fi
}
apply_pylon() {
    info "The Pylon SDK is distributed by Basler under its own licence: this script does not download it."
    info "  1. download the 'pylon Software Suite' for Linux $(case "$(probe uname -m)" in (aarch64|arm64) echo 'ARM 64 bit' ;; (*) echo 'x86 64 bit' ;; esac) (Debian package) from the Basler web site;"
    info "  2. install it as its INSTALL file says (it goes to /opt/pylon); log out and in again, or replug the"
    info "     camera, so that the udev rule that gives the camera to the user applies;"
    info "  3. run this script again: /opt/pylon/bin/pylon-config must exist (or pylon-config be in the PATH;"
    info "     another place: PYLON_ROOT=/path install/install.sh)."
    return 11
}
remove_pylon() { :; }
wanted_pylon() { basler_seen; }                         # wanted_<id>: an optional step proposed as a required one here
basler_seen() { cat "$R"/sys/bus/usb/devices/*/idVendor 2> /dev/null | grep -qx 2676; }   # a Basler USB camera is plugged in

# ================================================================================================================ #
# FMDT: cloned, never re-cloned or reset; an existing folder is kept, pulled (fast-forward) or skipped
# ================================================================================================================ #
clone_state() {                                         # clone_state DIR FILE_THAT_MUST_EXIST URL
    if [ ! -e "$1" ]; then st missing "no $1 (would be cloned from $3)"
    elif [ ! -e "$1/$2" ]; then st differs "$1 exists but has no $2"
    elif [ -e "$1/.git" ]; then st installed "$1: $(git_desc "$1")"
    else st installed "$1 (not a git clone: copied by hand, left as it is)"; fi
}
clone_apply() {                                         # clone_apply STEP DIR URL REF [git clone options]
    local step="$1" dir="$2" url="$3" ref="$4"; shift 4
    if [ -e "$dir" ]; then info "$dir already exists: it is never cloned over or reset (move it away yourself to clone again)"; return 10; fi
    if [ ! -d "$(dirname "$dir")" ]; then run mkdir -p "$(dirname "$dir")" || return 1; fi
    if ! run git clone "$@" ${ref:+--branch "$ref"} "$url" "$dir"; then
        info "the clone failed. A git@ address needs an SSH key of this machine registered on that server;"
        info "another address: --fmdt-repo (or FMDT_REPO), branch: FMDT_REF"
        return 1
    fi
    mf_add "$step" clone "$dir"
}
clone_installed() {                                     # the folder is there: keep / pull / skip
    local dir="$1" ans=""
    if [ ! -e "$dir/.git" ]; then info "not a git clone: kept as it is"; return 10; fi
    if [ "$YES" = 1 ]; then info "kept as it is (--yes)"; return 10; fi
    printf '    [k]eep as it is / [p]ull (fast-forward only) / [s]kip (default: keep): '
    IFS= read -r ans || echo
    case "$ans" in
        p|P|pull) run git -C "$dir" pull --ff-only || return 1
                  if [ -f "$dir/.gitmodules" ]; then run git -C "$dir" submodule update --init --recursive || return 1; fi
                  info "pulled: run the build step again if the sources changed" ;;
        *) info "kept as it is"; return 10 ;;
    esac
}
clone_remove() {                                        # clone_remove STEP : a clone may hold work that exists nowhere else
    local l dir n
    while IFS= read -r l <&3; do
        dir="${l#*|clone|}"
        [ -n "$l" ] && [ -d "$dir" ] || { [ -z "$l" ] || mf_del "$l"; continue; }
        n="$(probe git -C "$dir" status --porcelain 2> /dev/null | wc -l | tr -d ' ')"
        info "$dir was cloned by install.sh; $n file(s) changed or untracked in it; commits that were not pushed would be lost too"
        if confirm_danger "    Delete the whole folder $dir?"; then run rm -rf "$dir" && mf_del "$l" && did "removed $dir"
        else kept "$dir"; fi
    done 3<< EOF
$(mf_lines "$1" clone)
EOF
}

# ================================================================================================================ #
# The Basler driver: its sources are in this folder (drivers/basler), only its acquisition program is built here.
# ================================================================================================================ #
BASLER_WAS=basler_meteor_night                          # the name of basler_acquire before December 2026
check_basler_build() {
    local b="$ACQ_DIR/basler_acquire"
    if [ ! -x "$b" ] && [ -x "$ACQ_DIR/$BASLER_WAS" ]; then st missing "no $b; $ACQ_DIR/$BASLER_WAS, its former name, is used meanwhile"
    elif [ ! -x "$b" ]; then st missing "no $b"
    elif [ "$b" -ot "$ACQ_DIR/basler_acquire.cpp" ] || [ "$b" -ot "$ACQ_DIR/segz.hpp" ]; then
        st differs "$b is older than its sources: rebuild"
    else st installed "$b"; fi
}
apply_basler_build() {
    local pc l had=0; pc="$(pylon_config)"
    if [ "$DRY" = 0 ]; then
        [ -f "$ACQ_DIR/Makefile" ] || { info "no $ACQ_DIR/Makefile: this copy of MeteorLink has no Basler driver"; return 1; }
        [ -n "$pc" ] || { info "the Pylon SDK is missing (step pylon): basler_acquire cannot be built without it"; return 11; }
    fi
    pc="${pc:-$PYLON_DIR/bin/pylon-config}"
    [ ! -e "$ACQ_DIR/basler_acquire" ] || had=1     # a binary that was there before is not ours to remove later
    run make -C "$ACQ_DIR" PYLON_ROOT="$(dirname "$(dirname "$pc")")" basler_acquire || return 1
    [ "$had" = 1 ] || mf_add basler-build build "$ACQ_DIR/basler_acquire"
    # the one of the former name, when the installer built it: the new one takes its place
    if [ -e "$ACQ_DIR/$BASLER_WAS" ]; then
        l="$(mf_lines basler-build build | grep -F -- "|$ACQ_DIR/$BASLER_WAS" | head -1 || true)"
        if [ -n "$l" ]; then run rm -f "$ACQ_DIR/$BASLER_WAS" && mf_del "$l"
        else info "$ACQ_DIR/$BASLER_WAS, not built by this installer, is no longer used: remove it when you like"; fi
    fi
}
remove_basler_build() { rm_builds basler-build; }
wanted_basler_build() { [ -n "$(pylon_config)" ]; }     # whoever installed the SDK has such a camera

check_fmdt_src() {
    clone_state "$FMDT_DIR" CMakeLists.txt "$FMDT_REPO${FMDT_REF:+, branch $FMDT_REF}"
    if [ "$ST" = installed ] && [ ! -e "$FMDT_DIR/lib/streampu/CMakeLists.txt" ]; then
        st differs "$FMDT_DIR: the git submodules (lib/streampu...) are not fetched"
    fi
}
apply_fmdt_src() {
    if [ -e "$FMDT_DIR/.git" ]; then run git -C "$FMDT_DIR" submodule update --init --recursive; return; fi
    clone_apply fmdt-src "$FMDT_DIR" "$FMDT_REPO" "$FMDT_REF" --recurse-submodules
}
installed_fmdt_src() { clone_installed "$FMDT_DIR"; }
remove_fmdt_src() { clone_remove fmdt-src; }

build_jobs() {                                          # as many compilers as cores, and 1.5 GB of memory for each (Raspberry Pi)
    local n m
    n="$(probe getconf _NPROCESSORS_ONLN 2> /dev/null || echo 4)"
    m="$(sed -n 's/^MemTotal: *\([0-9]*\) kB$/\1/p' "$R/proc/meminfo" 2> /dev/null || true)"
    [ -z "$m" ] || { m=$((m / 1500000)); [ "$m" -ge 1 ] || m=1; [ "$n" -le "$m" ] || n="$m"; }
    printf '%s' "$n"
}
FMDT_BIN_REL=build/bin/fmdt-detect-opt-no-fail          # what campaign.py starts by default (--fmdt-bin)
check_fmdt_build() {
    if [ -x "$FMDT_DIR/$FMDT_BIN_REL" ]; then st installed "$FMDT_DIR/$FMDT_BIN_REL"
    elif [ -d "$FMDT_DIR/build" ]; then st differs "$FMDT_DIR/build exists but has no bin/fmdt-detect-opt-no-fail (other branch, or build not finished)"
    else st missing "no $FMDT_DIR/$FMDT_BIN_REL"; fi
}
apply_fmdt_build() {
    local jobs had=0 opt="-O3 -g" warn_flags="-Wall -funroll-loops -fstrict-aliasing -march=native"
    [ ! -e "$FMDT_DIR/build" ] || had=1
    if [ "$DRY" = 0 ] && [ ! -f "$FMDT_DIR/CMakeLists.txt" ]; then info "no $FMDT_DIR/CMakeLists.txt: the step fmdt-src comes first"; return 1; fi
    jobs="$(build_jobs)"
    # the options of the README of FMDT (OpenCV for the text drawn in the clips, StreamPU runtime)
    run cmake -S "$FMDT_DIR" -B "$FMDT_DIR/build" -DFMDT_OPENCV_LINK=ON -DFMDT_SPU_RUNTIME=ON -DCMAKE_BUILD_TYPE=RelWithDebInfo \
        "-DCMAKE_CXX_FLAGS_RELWITHDEBINFO=$opt" "-DCMAKE_C_FLAGS_RELWITHDEBINFO=$opt" \
        "-DCMAKE_CXX_FLAGS=$warn_flags" "-DCMAKE_C_FLAGS=$warn_flags" || return 1
    run make -C "$FMDT_DIR/build" -j "$jobs" || return 1
    [ "$had" = 1 ] || mf_add fmdt-build build "$FMDT_DIR/build"
}
remove_fmdt_build() { rm_builds fmdt-build; }

# ================================================================================================================ #
# wifi-country: the country the Wi-Fi radio is used in (its regulatory domain). Without one Linux follows the rules
# common to every country: fewer channels, less power, and on most cards no access point on the 5 GHz band. Set at
# every boot by a unit of its own (iw reg set), before NetworkManager starts the access point. A card that takes its
# rules from what it hears around (Intel) does not follow it.
# ================================================================================================================ #
gen_wifi_country_unit() {
    cat << EOF
[Unit]
Description=MeteorLink: country of the Wi-Fi radio ($1)
Before=NetworkManager.service wpa_supplicant.service
[Service]
Type=oneshot
ExecStart=/usr/sbin/iw reg set $1
[Install]
WantedBy=multi-user.target
EOF
}
country_ok() { case "$1" in [A-Z][A-Z]) return 0 ;; esac; return 1; }
country_now() { probe iw reg get 2> /dev/null | sed -n '/^global/,/^$/s/^country \([A-Z][A-Z]\):.*/\1/p' | head -1 || true; }
country_of_timezone() {                                # the country of the time zone of the machine, when it names one
    local tz; tz="$(probe timedatectl show -p Timezone --value 2> /dev/null || true)"
    [ -n "$tz" ] && [ -r "$ZONE_TAB" ] || return 0
    awk -F'\t' -v tz="$tz" '$3 == tz { split($1, c, ","); print c[1]; exit }' "$ZONE_TAB"
}
offered_wifi_country() { [ -n "$(probe nmcli -t -f DEVICE,TYPE device 2> /dev/null | sed -n '/:wifi$/p' | head -1 || true)" ]; }
check_wifi_country() {
    local want now rc=0
    want="$(answer_get WIFI_COUNTRY || true)"; now="$(country_now)"
    if ! country_ok "$want"; then st missing "no country chosen with this script; the radio follows ${now:-the rules common to every country} now"; return; fi
    file_cmp "$WIFI_COUNTRY_UNIT_FILE" "$(gen_wifi_country_unit "$want")" || rc=$?
    case "$rc" in
        0) if [ "$(unit_state is-enabled "$WIFI_COUNTRY_UNIT")" != enabled ]; then st differs "$WIFI_COUNTRY_UNIT is not enabled"
           elif [ "$now" != "$want" ]; then st differs "the country chosen is $want, the radio follows ${now:-no country} now"
           else st installed "country $want, set at every boot"; fi ;;
        1) st differs "$WIFI_COUNTRY_UNIT_FILE does not set the country $want" ;;
        2) st missing "no $WIFI_COUNTRY_UNIT_FILE (country chosen: $want)" ;;
        *) st unknown "$WIFI_COUNTRY_UNIT_FILE cannot be read without root" ;;
    esac
}
apply_wifi_country() {
    local def ans cc src old rep="" tries=0
    info "The country this machine is used in: its two letters (ISO 3166: FR, BE, CH, DE, ES, IT, GB, US...). The Wi-Fi radio"
    info "then uses the channels and the power its law allows, and may start an access point on the 5 GHz band."
    info "Abroad for a campaign: run this step again there."
    while :; do   # asked here and not through ask_value: a country is saved only once it is valid
        def="$(answer_get WIFI_COUNTRY || true)"; [ -n "$def" ] || def="$(country_now)"; [ -n "$def" ] || def="$(country_of_timezone)"
        if [ "$YES" = 1 ] && [ -z "$def" ]; then
            info "no country is known and none is guessed (--yes): give it in METEORLINK_WIFI_COUNTRY, or run this step without --yes"; return 10
        fi
        if [ "$YES" = 1 ]; then ans="$def"; info "Country of the Wi-Fi radio: $def (--yes)"
        else printf '    %s [%s]: ' "Country of the Wi-Fi radio" "$def"; ans=""; IFS= read -r ans || echo; ans="${ans:-$def}"; fi
        cc="$(printf '%s' "$ans" | tr 'a-z' 'A-Z')"
        if country_ok "$cc"; then break; fi
        info "not a country: '$ans' (two letters)"; tries=$((tries + 1))
        if [ "$YES" = 1 ] || [ "$tries" -ge 3 ]; then return 1; fi
    done
    command -v iw > /dev/null 2>&1 || { info "iw is not installed: it comes with the step more-packages (install/install.sh --only more-packages)"; return 1; }
    apt_install wifi-country wireless-regdb || return 1   # the rules of each country
    answer_set WIFI_COUNTRY "$cc"
    src="$(tmpf wifi-country)"; gen_wifi_country_unit "$cc" > "$src"
    # the unit of another country, as this script wrote it: replaced without a question nor a backup
    old="$(read_file "$WIFI_COUNTRY_UNIT_FILE" 2> /dev/null | sed -n 's|^ExecStart=/usr/sbin/iw reg set \([A-Z][A-Z]\)$|\1|p' | head -1 || true)"
    if [ -n "$old" ] && file_cmp "$WIFI_COUNTRY_UNIT_FILE" "$(gen_wifi_country_unit "$old")"; then rep=--replace; fi
    write_file --root $rep wifi-country "$src" "$WIFI_COUNTRY_UNIT_FILE" 644 || return $?
    run --root systemctl daemon-reload || return 1
    enable_units wifi-country system "$WIFI_COUNTRY_UNIT" || return 1
    run --root systemctl restart "$WIFI_COUNTRY_UNIT" || return 1   # set right away too; the access point is not restarted
    info "Restart the machine before you change the access point: some radios (that of the Raspberry Pi) list the"
    info "channels of the new country only after a restart, and until then accept channels they then refuse."
    next "After a restart: Machine tab, Network, the Wi-Fi card, Change: the band 5 GHz is offered when the card allows it in $cc."
}
remove_wifi_country() {
    local before; before="$(mf_lines wifi-country file)"
    rm_units wifi-country; rm_files wifi-country
    if [ "$before" != "$(mf_lines wifi-country file)" ]; then
        run --root systemctl daemon-reload || true
        info "the radio keeps its country until the next start of the machine"
    fi
    rm_pkgs wifi-country
}

# ================================================================================================================ #
# usbfs memory: Pylon needs more than the 16 MB default to stream in USB3
# ================================================================================================================ #
gen_usbfs_unit() {
    cat << 'EOF'
[Unit]
Description=Increase usbfs memory for Basler USB3 cameras
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'echo 1000 > /sys/module/usbcore/parameters/usbfs_memory_mb'
[Install]
WantedBy=multi-user.target
EOF
}
wanted_usbfs() { basler_seen || [ -n "$(pylon_config)" ]; }   # for the USB 3 cameras of pylon
check_usbfs() {
    local rc=0 mb en
    mb="$(cat "$USBFS_PARAM" 2> /dev/null || echo '?')"
    en="$(unit_state is-enabled usbfs-memory.service)"
    file_cmp "$USBFS_UNIT" "$(gen_usbfs_unit)" || rc=$?
    case "$rc" in
        0) if [ "$en" = enabled ]; then st installed "usbfs-memory.service enabled; now $mb MB"
           else st differs "$USBFS_UNIT is there but the service is '${en:-not enabled}'; now $mb MB"; fi ;;
        1) st differs "$USBFS_UNIT differs from what this script writes; now $mb MB" ;;
        2) st missing "no $USBFS_UNIT; now $mb MB (the Pre-flight tab wants 1000 or more)" ;;
        *) st unknown "$USBFS_UNIT cannot be read without root" ;;
    esac
}
apply_usbfs() {
    local src; src="$(tmpf usbfs)"; gen_usbfs_unit > "$src"
    write_file --root usbfs "$src" "$USBFS_UNIT" 644 || return $?
    run --root systemctl daemon-reload || return 1
    enable_units usbfs system --now usbfs-memory.service   # --now: the value is also set right away
}
remove_usbfs() {
    local before; before="$(mf_lines usbfs file)"
    rm_units usbfs; rm_files usbfs
    if [ "$before" != "$(mf_lines usbfs file)" ]; then run --root systemctl daemon-reload || true; fi
}
preview_usbfs() { show_diff "$USBFS_UNIT" "$(gen_usbfs_unit)"; }

# ================================================================================================================ #
# gps: gpsd on one fixed device (setup_meteor_root.sh)
# ================================================================================================================ #
gps_conf_value() { read_file "$GPSD_FILE" 2> /dev/null | sed -n "s/^$1=\"\\(.*\\)\"\$/\\1/p" | tail -1; }
gen_gpsd() { printf 'START_DAEMON="true"\nUSBAUTO="false"\nDEVICES="%s"\nGPSD_OPTIONS="%s"\n' "$1" "$2"; }
wanted_gps() { [ -n "$(gps_conf_value DEVICES || true)" ] || ls "$R"/dev/serial/by-id/* > /dev/null 2>&1; }   # a serial device: maybe a receiver
check_gps() {
    local miss dev en want_dev want_opt
    miss="$(pkgs_missing gpsd gpsd-clients)"
    [ -z "$miss" ] || { st missing "packages missing: ${miss% }"; return; }
    dev="$(gps_conf_value DEVICES || true)"
    en="$(unit_state is-enabled gpsd.service)"
    if [ -z "$dev" ]; then st missing "$GPSD_FILE names no device (DEVICES is empty)"; return; fi
    want_dev="$(answer_get GPS_DEVICE || true)"; want_opt="$(answer_get GPS_OPTIONS || true)"
    if [ -n "$want_dev" ] && [ -n "$want_opt" ] && ! file_cmp "$GPSD_FILE" "$(gen_gpsd "$want_dev" "$want_opt")"; then
        st differs "$GPSD_FILE differs from the saved answers (device $want_dev, options $want_opt)"
    elif [ "$en" != enabled ]; then st differs "gpsd.service is '${en:-not enabled}'; device $dev"
    elif [ ! -e "$R$dev" ]; then st installed "device $dev (NOT plugged in now), gpsd enabled"
    else st installed "device $dev, options $(gps_conf_value GPSD_OPTIONS || true), gpsd enabled"; fi
}
# the receivers found by listening to the serial devices: lines "DEVICE SPEED PROTOCOL" (install/gps_detect.py)
gps_detect() {
    local f; set --
    for f in "$R"/dev/serial/by-id/*; do [ ! -e "$f" ] || set -- "$@" "$f"; done
    [ $# -gt 0 ] && [ "$DRY" = 0 ] || return 0
    sudo_probe python3 "$HERE/install/gps_detect.py" "$@" | sed "s|^$R/|/|"
}
apply_gps() {
    local def n src dev opts found="" speed="" rc=0
    apt_install gps gpsd gpsd-clients || return 1
    def="$(gps_conf_value DEVICES || true)"
    if [ -z "$def" ]; then
        n="$(ls "$R/dev/serial/by-id/" 2> /dev/null | wc -l | tr -d ' ')"
        if [ "$n" != 0 ]; then
            info "looking for a GPS receiver on the $n serial device(s), up to 15 s each (nothing is sent to them)"
            run --root systemctl stop gpsd.socket gpsd.service || true   # it would read the device at the same time
            found="$(gps_detect)" || found=""
        fi
        if [ -n "$found" ]; then
            info "GPS receiver(s) found (device, speed, protocol):"; printf '%s\n' "$found" | sed 's/^/      /'
            def="$(printf '%s\n' "$found" | head -1 | cut -d' ' -f1)"
        elif [ "$n" = 1 ]; then def="/dev/serial/by-id/$(ls "$R/dev/serial/by-id/")"; info "nothing recognized on the only serial device: check that it is the receiver"
        elif [ "$n" != 0 ]; then info "no receiver recognized; serial devices seen:"; ls "$R/dev/serial/by-id/" | sed 's|^|      /dev/serial/by-id/|'; fi
    fi
    ask_value GPS_DEVICE "Device of the GPS receiver (a /dev/serial/by-id/ name stays the same from one boot to the next)" "$def"
    dev="$VALUE"
    [ -n "$dev" ] || { info "no device given: plug the GPS in and run the step again (or METEORLINK_GPS_DEVICE=...)"; run --root systemctl start gpsd.socket || true; return 1; }
    speed="$(printf '%s\n' "$found" | awk -v d="$dev" '$1 == d { print $2; exit }')"
    case "$(readlink "$R$dev" 2> /dev/null || true)" in *ttyACM*) speed="" ;; esac   # a USB device with no serial line: no speed
    def="$(gps_conf_value GPSD_OPTIONS || true)"
    # -n: gpsd reads the receiver without waiting for a client (chrony needs it); -s: the speed found above, else gpsd
    # looks for it by itself at each start
    ask_value GPS_OPTIONS "Options of gpsd (-n is needed by chrony; -s SPEED = fixed speed of the receiver, without it gpsd looks for it)" "${def:--n${speed:+ -s $speed}}"
    opts="$VALUE"
    src="$(tmpf gpsd)"; gen_gpsd "$dev" "$opts" > "$src"
    write_file --root gps "$src" "$GPSD_FILE" 644 || rc=$?
    if [ "$rc" != 0 ]; then [ "$rc" != 10 ] || run --root systemctl start gpsd.socket || true; return "$rc"; fi
    enable_units gps system gpsd.socket gpsd.service || return 1
    run --root systemctl restart gpsd || return 1
    next "GPS: check the fix with 'cgps -s' (or gpsmon) under an open sky."
}
preview_gps() {
    local d o; d="$(answer_get GPS_DEVICE || true)"; o="$(answer_get GPS_OPTIONS || true)"
    [ -z "$d" ] || [ -z "$o" ] || show_diff "$GPSD_FILE" "$(gen_gpsd "$d" "$o")"
}
remove_gps() { rm_units gps; rm_files gps; rm_pkgs gps; }

# ================================================================================================================ #
# chrony-gps (dangerous: the time sources): GPS as the only selected source, the NTP pools only watched
# ================================================================================================================ #
gen_chrony_gps() { printf 'refclock SHM 0 refid GPS precision 1e-1 offset %s delay 0.2\nmakestep 1 -1\n' "$1"; }
pools_noselect() { awk '/^(pool|server) / && !/noselect/ { sub(/ prefer$/, ""); $0 = $0 " noselect" } { print }'; }
wanted_chrony_gps() { [ -n "$(gps_conf_value DEVICES || true)" ]; }   # gpsd serves a receiver (step gps)
danger_chrony_gps() {
    info "DANGER: the system clock then follows the GPS only. The NTP servers stay polled as a check but are never"
    info "selected: without a GPS fix the clock is no longer corrected. chrony is restarted (not during a night)."
}
# What a check says more when chrony does not set the clock the machine keeps while it is off: the chrony.conf of the
# package has 'rtcsync', and the night runner counts on it after a restart. Nothing is said when a file cannot be
# read, when chrony reads more files than these (include, another confdir), or on a machine without such a clock.
CHRONY_MAIN="$ETC/chrony/chrony.conf"
chrony_rtc_note() {
    [ -r "$CHRONY_MAIN" ] || return 0
    if [ -z "$R" ] && ! ls /sys/class/rtc/rtc* > /dev/null 2>&1; then return 0; fi
    local f d=""
    # chrony reads the files of conf.d only when chrony.conf names that folder; any other confdir: not known
    if grep -siE '^[[:space:]]*confdir[[:space:]]' "$CHRONY_MAIN" | grep -qviE '^[[:space:]]*confdir[[:space:]]+/etc/chrony/conf\.d/?[[:space:]]*$'; then return 0; fi
    if grep -qsiE '^[[:space:]]*confdir[[:space:]]' "$CHRONY_MAIN"; then
        d="$ETC/chrony/conf.d"
        for f in "$d"/*.conf; do [ ! -e "$f" ] || [ -r "$f" ] || return 0; done
        if grep -qsiE '^[[:space:]]*confdir[[:space:]]' "$d"/*.conf; then return 0; fi
    fi
    if grep -qsiE '^[[:space:]]*(rtcsync|rtcfile|include)([[:space:]]|$)' "$CHRONY_MAIN" ${d:+"$d"/*.conf}; then return 0; fi
    printf "; WARNING: no 'rtcsync' in %s: chrony does not set the hardware clock, after a restart the machine may start from a wrong time (add that line, then restart chrony, not during a night)" "$CHRONY_MAIN"
}
chrony_rtc_next() {   # $1: the note
    [ -z "$1" ] || next "Add a line 'rtcsync' to $CHRONY_MAIN, then restart chrony (sudo systemctl restart chrony, not during a night): the hardware clock then follows the synchronized clock."
}
check_chrony_gps() {
    local cur rc=0 off want ref pools sel="" note
    pkg_installed chrony || { st missing "package chrony missing"; return; }
    cur="$(read_file "$CHRONY_GPS")" || rc=$?
    case "$rc" in 1) st missing "no $CHRONY_GPS"; return ;; 2) st unknown "$CHRONY_GPS cannot be read without root"; return ;; esac
    off="$(printf '%s\n' "$cur" | sed -n 's/^refclock SHM 0 .*offset \([^ ]*\).*/\1/p' | head -1)"
    [ -n "$off" ] || { st differs "$CHRONY_GPS has no 'refclock SHM 0 ... offset' line"; return; }
    if pools="$(read_file "$CHRONY_POOLS")"; then sel="$(printf '%s\n' "$pools" | grep -E '^(pool|server) ' | grep -vc noselect || true)"; fi
    ref="$(probe chronyc -n tracking 2> /dev/null | sed -n 's/^Reference ID *: *//p' || true)"   # what the Machine tab shows
    want="$(answer_get GPS_OFFSET || true)"
    if printf '%s\n' "$cur" | grep -qE '^refclock .* noselect( |$)'; then
        # the Machine tab chose the Internet servers (install step timesource): the GPS is set up, only watched now
        note="$(chrony_rtc_note)"; chrony_rtc_next "$note"
        st installed "GPS offset $off set up; the Machine tab has chosen Internet as the time source (section Time); chrony reference now: ${ref:-unknown}$note"
    elif [ "${sel:-0}" != 0 ]; then st differs "$sel NTP source(s) of $CHRONY_POOLS can still be selected instead of the GPS"
    elif [ -n "$want" ] && [ "$want" != "$off" ]; then st differs "GPS offset $off, the saved answer is $want"
    else note="$(chrony_rtc_note)"; chrony_rtc_next "$note"; st installed "GPS offset $off, NTP sources noselect; chrony reference now: ${ref:-unknown}$note"; fi
}
apply_chrony_gps() {
    local def src rc=0 changed=0
    apt_install chrony-gps chrony || return 1
    def="$(read_file "$CHRONY_GPS" 2> /dev/null | sed -n 's/^refclock SHM 0 .*offset \([^ ]*\).*/\1/p' | head -1 || true)"
    # the delay of the serial output, which depends on the receiver (and on what gpsd already removes for its model)
    info "Without a pulse per second, the time of a receiver is off by a constant of its own, up to some tenths of a second."
    info "0.0 = not measured yet: see 'What to do next' at the end to measure it."
    ask_value GPS_OFFSET "Offset of the GPS time, in seconds, measured for this receiver" "${def:-0.0}"
    src="$(tmpf chrony_gps)"; gen_chrony_gps "$VALUE" > "$src"
    write_file --root chrony-gps "$src" "$CHRONY_GPS" 644 || rc=$?
    case "$rc" in 0) [ "$WF" != written ] || changed=1 ;; 10) ;; *) return 1 ;; esac
    if [ "$(path_state "$CHRONY_POOLS")" = no ]; then
        info "no $CHRONY_POOLS on this system: add 'noselect' by hand to the pool / server lines of the chrony configuration"
    else
        src="$(tmpf chrony_pools)"
        read_file "$CHRONY_POOLS" | pools_noselect > "$src" || { [ "$DRY" = 1 ] || return 1; }
        if [ -s "$src" ]; then
            rc=0; write_file --root chrony-gps "$src" "$CHRONY_POOLS" 644 || rc=$?
            case "$rc" in 0) [ "$WF" != written ] || changed=1 ;; 10) ;; *) return 1 ;; esac
        fi
    fi
    if [ "$changed" = 1 ]; then run --root systemctl restart chrony || return 1; else info "nothing changed: chrony is not restarted"; return "$rc"; fi
    next "GPS offset ($(answer_get GPS_OFFSET || true) s now): with Internet, choose Internet as the time source (Machine > Time), wait 10 minutes, and read\
 the line GPS of 'chronyc sources': add the number before the brackets, with its sign, to the offset (step chrony-gps again), then go back to GPS."
    next "Clock: 'chronyc sources' must show '#* GPS' once the GPS has a fix (a few minutes). A later update of the chrony\
 package may offer to replace ubuntu-ntp-pools.sources: keep the local version."
}
preview_chrony_gps() {
    local o pools; o="$(answer_get GPS_OFFSET || true)"
    [ -z "$o" ] || show_diff "$CHRONY_GPS" "$(gen_chrony_gps "$o")"
    if pools="$(read_file "$CHRONY_POOLS")"; then show_diff "$CHRONY_POOLS" "$(printf '%s\n' "$pools" | pools_noselect)"; fi
}
remove_chrony_gps() {
    local before; before="$(mf_lines chrony-gps file)"
    [ -z "$before" ] || info "DANGER: the time sources change again and chrony is restarted (not during a night)."
    rm_files chrony-gps danger
    if [ -n "$before" ] && [ "$before" != "$(mf_lines chrony-gps file)" ]; then run --root systemctl restart chrony || true; fi
    rm_pkgs chrony-gps
}

# ================================================================================================================ #
# timesource: the Machine tab chooses the time source (GPS, NTP servers, or none: the clock is then set by hand).
# Only this program, installed as root, writes in /etc/chrony and sets the clock; a polkit rule lets this user, and
# nobody else, run it through pkexec without a password. Installing it changes no time source and no clock: it only
# makes the choice possible from the page.
# ================================================================================================================ #
gen_ts_rule() {
    cat << EOF
// Allow user $ME to run $TS_PROG as root through pkexec, without a password: the Machine tab of MeteorLink chooses
// the time source of chrony with it (GPS, NTP servers, or none: the clock is then set by hand, with this program
// too). That program accepts nothing else (see its header).
// Written by the install.sh of MeteorLink; polkit reloads its rules by itself.
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.policykit.exec" &&
        action.lookup("program") == "$TS_PROG" &&
        action.lookup("user") == "root" &&
        subject.user == "$ME") {
        return polkit.Result.YES;
    }
});
EOF
}
check_timesource() {
    local cur rc=0
    pkg_installed pkexec || { st missing "package pkexec missing"; return; }
    [ -e "$TS_HELPER" ] || { st missing "no $TS_HELPER"; return; }
    if ! cmp -s "$TS_HELPER" "$HERE/system/meteorlink-timesource"; then st differs "$TS_HELPER is not the one of this copy of MeteorLink"; return; fi
    if [ -z "$R" ]; then   # on the real system only (the tests have no root): the program and its folder belong to root
        local own
        own="$(probe stat -c '%U:%a' "$TS_HELPER" 2> /dev/null || true)"
        if [ "$own" != root:755 ]; then st differs "$TS_HELPER is ${own:-?} (owner:mode), not root:755"; return; fi
        if [ -w "$TS_HELPER" ] || [ -w "$(dirname "$TS_HELPER")" ]; then st differs "$TS_HELPER or its folder can be changed by $ME"; return; fi
    fi
    [ -e "$TS_DHCP" ] || { st missing "no $TS_DHCP (the NTP servers given by a network could be followed)"; return; }
    if ! cmp -s "$TS_DHCP" "$HERE/system/20-chrony-dhcp"; then st differs "$TS_DHCP is not the one of this copy of MeteorLink"; return; fi
    if [ -z "$R" ] && [ "$(probe stat -c '%U:%a' "$TS_DHCP" 2> /dev/null || true)" != root:755 ]; then
        st differs "$TS_DHCP must be root:755, or NetworkManager does not run it"; return
    fi
    cur="$(read_file "$TS_RULE")" || rc=$?
    case "$rc" in
        1) st missing "no $TS_RULE" ;;
        2) st unknown "/etc/polkit-1/rules.d cannot be read without root (--check --sudo reads it)" ;;
        *) if [ "$cur" = "$(gen_ts_rule)" ]; then st installed "$TS_PROG, run through pkexec by $ME; NTP servers from DHCP only watched"
           else st differs "$TS_RULE differs from what this script writes"; fi ;;
    esac
}
apply_timesource() {
    local src
    apt_install timesource pkexec || return 1
    src="$(tmpf timesource)"; cp "$HERE/system/meteorlink-timesource" "$src"
    write_file --root timesource "$src" "$TS_HELPER" 755 || return $?
    src="$(tmpf timesource_rule)"; gen_ts_rule > "$src"
    write_file --root timesource "$src" "$TS_RULE" 644 || return $?
    src="$(tmpf timesource_dhcp)"; cp "$HERE/system/20-chrony-dhcp" "$src"
    write_file --root timesource "$src" "$TS_DHCP" 755 || return $?
    info "NTP servers given by a network (DHCP) are now written 'noselect': only watched. Those written before stay"
    info "selectable until the network comes back, or until a choice is made again in the Machine tab (section Time)."
    info "polkit reloads its rules by itself. Test, from SSH, changing nothing: pkexec $TS_PROG check"
    info "(answers {\"ok\": true, \"root\": true} without asking for a password)"
}
preview_timesource() { show_diff "$TS_RULE" "$(gen_ts_rule)"; }
remove_timesource() {
    local f
    # Before the program goes: chrony as the install step chrony-gps left it (GPS, servers of Ubuntu), and the copies
    # the program kept of the files as they were before its first change.
    if [ -e "$TS_HELPER" ] && [ -e "$ETC/chrony/sources.d/meteorlink.sources" -o -n "$(ls "$ETC"/chrony/*/*.meteorlink-orig 2> /dev/null)" ]; then
        info "the time source was chosen from the Machine tab: without this program the page cannot change it any more"
        if confirm_danger "    Put chrony back on the GPS with the servers of Ubuntu (chrony is restarted; not during a night)?"; then
            if [ -n "$R" ]; then run "$TS_HELPER" set gps ubuntu || true   # the tests: no root, no chrony
            else run --root "$TS_PROG" set gps ubuntu || true; fi
        fi
    fi
    for f in "$ETC"/chrony/conf.d/*.meteorlink-orig "$ETC"/chrony/sources.d/*.meteorlink-orig; do
        [ -e "$f" ] || continue
        if confirm "    Remove $f (the file as it was before the Machine tab first changed it, kept by the program)?" n; then
            run --root rm -f "$f" && did "removed $f"
        else kept "$f"; fi
    done
    rm_files timesource
    rm_pkgs timesource
}

# ================================================================================================================ #
# cpu: the Machine tab chooses the mode of the processor and its highest frequency. Same construction as timesource: one
# program installed as root, that one user may run through pkexec; a unit runs it at boot, since Linux forgets the choice.
# Installing it changes nothing: until something is chosen in the page, the unit does nothing.
# ================================================================================================================ #
gen_cpu_rule() {
    cat << EOF
// Allow user $ME to run $CPU_PROG as root through pkexec, without a password: the Machine tab of MeteorLink chooses
// the speed of the processor with it. That program accepts nothing else (see its header).
// Written by the install.sh of MeteorLink; polkit reloads its rules by itself.
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.policykit.exec" &&
        action.lookup("program") == "$CPU_PROG" &&
        action.lookup("user") == "root" &&
        subject.user == "$ME") {
        return polkit.Result.YES;
    }
});
EOF
}
gen_cpu_unit() {
    cat << EOF
[Unit]
Description=MeteorLink: speed of the processor chosen in the Machine tab
After=power-profiles-daemon.service tuned.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$CPU_PROG apply
[Install]
WantedBy=multi-user.target
EOF
}
check_cpu() {
    local cur rc=0
    pkg_installed pkexec || { st missing "package pkexec missing"; return; }
    [ -e "$CPU_HELPER" ] || { st missing "no $CPU_HELPER"; return; }
    if ! cmp -s "$CPU_HELPER" "$HERE/system/meteorlink-cpu"; then st differs "$CPU_HELPER is not the one of this copy of MeteorLink"; return; fi
    if [ -z "$R" ]; then
        local own
        own="$(probe stat -c '%U:%a' "$CPU_HELPER" 2> /dev/null || true)"
        if [ "$own" != root:755 ]; then st differs "$CPU_HELPER is ${own:-?} (owner:mode), not root:755"; return; fi
        if [ -w "$CPU_HELPER" ] || [ -w "$(dirname "$CPU_HELPER")" ]; then st differs "$CPU_HELPER or its folder can be changed by $ME"; return; fi
    fi
    file_cmp "$CPU_UNIT_FILE" "$(gen_cpu_unit)" || rc=$?
    if [ "$rc" = 2 ]; then st missing "no $CPU_UNIT_FILE"; return; fi
    if [ "$rc" != 0 ]; then st differs "$CPU_UNIT_FILE differs from what this script writes"; return; fi
    if [ "$(unit_state is-enabled "$CPU_UNIT")" != enabled ]; then st differs "$CPU_UNIT is not enabled"; return; fi
    cur="$(read_file "$CPU_RULE")" || rc=$?
    case "$rc" in
        1) st missing "no $CPU_RULE" ;;
        2) st unknown "/etc/polkit-1/rules.d cannot be read without root (--check --sudo reads it)" ;;
        *) if [ "$cur" = "$(gen_cpu_rule)" ]; then st installed "$CPU_PROG, run through pkexec by $ME, and at boot"
           else st differs "$CPU_RULE differs from what this script writes"; fi ;;
    esac
}
preview_cpu() { show_diff "$CPU_UNIT_FILE" "$(gen_cpu_unit)"; show_diff "$CPU_RULE" "$(gen_cpu_rule)"; }
apply_cpu() {
    local src
    apt_install cpu pkexec || return 1
    src="$(tmpf cpu)"; cp "$HERE/system/meteorlink-cpu" "$src"
    write_file --root cpu "$src" "$CPU_HELPER" 755 || return $?
    src="$(tmpf cpu_rule)"; gen_cpu_rule > "$src"
    write_file --root cpu "$src" "$CPU_RULE" 644 || return $?
    src="$(tmpf cpu_unit)"; gen_cpu_unit > "$src"
    write_file --root cpu "$src" "$CPU_UNIT_FILE" 644 || return $?
    [ "$WF" != written ] || run --root systemctl daemon-reload || return 1
    [ "$(unit_state is-enabled "$CPU_UNIT")" = enabled ] || enable_units cpu system "$CPU_UNIT" || return 1
    info "nothing is changed until a mode is chosen: Machine tab, section Processor"
}
remove_cpu() {
    if [ -e "$CPU_HELPER" ] && [ -e "$ETC/meteorlink/cpu.json" ]; then   # chosen from the page: back to the system's own
        if confirm "    Put the processor back in automatic mode, at full speed?" y; then
            if [ -n "$R" ]; then run "$CPU_HELPER" set automatic full || true   # the tests: no root
            else run --root "$CPU_PROG" set automatic full || true; fi
        fi
        run --root rm -f "$ETC/meteorlink/cpu.json" && did "removed $ETC/meteorlink/cpu.json"
    fi
    rm_units cpu
    rm_files cpu
    rm_pkgs cpu
}

# ================================================================================================================ #
# power: Linux gives the measures of power to root only. A small service reads them and writes one file that everybody
# can read; it changes nothing. The group of the user may only tell it how often to measure (0.5 to 5 s).
# ================================================================================================================ #
gen_power_unit() {
    cat << EOF
[Unit]
Description=MeteorLink: power used by the machine, measured for Monitor
[Service]
ExecStart=$POWER_PROG
Group=$(id -gn)
Restart=on-failure
RestartSec=30
RuntimeDirectory=meteorlink-power
RuntimeDirectoryPreserve=yes
CapabilityBoundingSet=
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateNetwork=yes
ProtectKernelTunables=yes
[Install]
WantedBy=multi-user.target
EOF
}
check_power() {
    local rc=0
    [ -e "$POWER_HELPER" ] || { st missing "no $POWER_HELPER: the tile Power of Monitor has no measure (a laptop on its battery does not need it)"; return; }
    if ! cmp -s "$POWER_HELPER" "$HERE/system/meteorlink-power"; then st differs "$POWER_HELPER is not the one of this copy of MeteorLink"; return; fi
    if [ -z "$R" ] && [ "$(probe stat -c '%U:%a' "$POWER_HELPER" 2> /dev/null || true)" != root:755 ]; then st differs "$POWER_HELPER must be root:755"; return; fi
    file_cmp "$POWER_UNIT_FILE" "$(gen_power_unit)" || rc=$?
    if [ "$rc" = 2 ]; then st missing "no $POWER_UNIT_FILE"
    elif [ "$rc" != 0 ]; then st differs "$POWER_UNIT_FILE differs from what this script writes"
    elif [ "$(unit_state is-enabled "$POWER_UNIT")" != enabled ]; then st differs "$POWER_UNIT is not enabled"
    else st installed "$POWER_UNIT (it ends by itself on a machine without a sensor)"; fi
}
preview_power() { show_diff "$POWER_UNIT_FILE" "$(gen_power_unit)"; }
apply_power() {
    local src changed=0
    src="$(tmpf power)"; cp "$HERE/system/meteorlink-power" "$src"
    write_file --root power "$src" "$POWER_HELPER" 755 || return $?
    [ "$WF" != written ] || changed=1
    src="$(tmpf power_unit)"; gen_power_unit > "$src"
    write_file --root power "$src" "$POWER_UNIT_FILE" 644 || return $?
    [ "$WF" != written ] || { changed=1; run --root systemctl daemon-reload || return 1; }
    if [ "$(unit_state is-enabled "$POWER_UNIT")" = enabled ]; then
        [ "$changed" = 0 ] || run --root systemctl restart "$POWER_UNIT" || return 1
    else enable_units power system --now "$POWER_UNIT" || return 1; fi
    info "one measure now, by hand: sudo $POWER_PROG once"
}
remove_power() {
    rm_units power
    rm_files power
}

# ================================================================================================================ #
# linger, dashboard service
# ================================================================================================================ #
check_linger() {                                        # same criterion as the Machine tab
    if [ -e "$R/var/lib/systemd/linger/$ME" ]; then st installed "$R/var/lib/systemd/linger/$ME"
    else st missing "linger is off for $ME: the service would not start at boot, and logging out of every session could kill a night"; fi
}
apply_linger() {
    if [ -e "$R/var/lib/systemd/linger/$ME" ]; then info "linger is already on"; return 0; fi
    run loginctl enable-linger "$ME" || return 1
    mf_add linger linger "$ME"
}
remove_linger() {
    local l
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        info "without linger the dashboard no longer starts at boot, and logging out of every session can kill a running night"
        if confirm "    Disable linger for ${l##*|}?" n; then run loginctl disable-linger "${l##*|}" && mf_del "$l" && did "linger disabled"
        else kept "linger"; fi
    done 3<< EOF
$(mf_lines linger linger)
EOF
}

# The unit is the one of the repository (system/): meteorlink-campaign.service for Campaign, meteorlink-catalog.service
# for the Catalog. Only its ExecStart line follows where this copy really is (and, for the Catalog, the catalog
# folder), with the arguments asked for, so that a machine installed by hand is seen as already installed.
home_rel() { case "$1" in "$HOME"/*) printf '%%h/%s' "${1#"$HOME"/}" ;; *) printf '%s' "$1" ;; esac; }
catalog_dir() { local d; d="$(answer_get CATALOG_DIR || true)"; printf '%s' "${d:-$HOME/catalog}"; }
gen_dashboard_unit() {
    local p args
    if [ "$PROFILE" = catalog ]; then
        p="$(home_rel "$HERE/catalog.py")"; args="$(answer_get CATALOG_ARGS || true)"
        sed "s|^ExecStart=.*|ExecStart=/usr/bin/python3 $p serve $(home_rel "$(catalog_dir)")${args:+ $args}|" "$HERE/system/$(dash_unit)"
        return
    fi
    p="$(home_rel "$HERE/campaign.py")"; args="$(answer_get SERVER_ARGS || true)"
    if [ "$WORKSPACE" != "$(dirname "$HERE")" ]; then args="--fmdt-bin $FMDT_DIR/$FMDT_BIN_REL${args:+ $args}"; fi
    sed "s|^ExecStart=.*|ExecStart=/usr/bin/python3 $p serve${args:+ $args}|" "$HERE/system/$(dash_unit)"
}
check_service() {
    local rc=0 en u uf
    u="$(dash_unit)"; uf="$(dash_unit_file)"
    en="$(unit_state --user is-enabled "$u")"
    file_cmp "$uf" "$(gen_dashboard_unit)" || rc=$?
    case "$rc" in
        0) if [ "$en" = enabled ]; then st installed "$u enabled, $(probe systemctl --user is-active "$u" 2> /dev/null || true)"
           else st differs "$uf is there but the service is '${en:-not enabled}'"; fi ;;
        1) st differs "$uf differs from what this script writes (service: ${en:-not enabled})" ;;
        *) st missing "no $uf" ;;
    esac
}
preview_service() { show_diff "$(dash_unit_file)" "$(gen_dashboard_unit)"; }
apply_service() {
    local src rc=0 was u uf dir
    u="$(dash_unit)"; uf="$(dash_unit_file)"
    was="$(unit_state --user is-active "$u")"
    case "$HERE" in *[[:space:]]*) info "the path of MeteorLink contains a space: the unit cannot be written for it"; return 1 ;; esac
    if [ "$PROFILE" = catalog ]; then
        ask_value CATALOG_DIR "Catalog folder (the one with catalog.toml and datasets/)" "$HOME/catalog"; dir="$VALUE"
        case "$dir" in /*) ;; *) info "an absolute path is expected: $dir"; return 1 ;; esac
        case "$dir" in *[[:space:]]*) info "the catalog folder cannot contain a space: the unit cannot be written for it"; return 1 ;; esac
        ask_value CATALOG_ARGS "Extra arguments of catalog.py serve (e.g. --port 8080; empty: none)" ""
        if [ ! -f "$dir/catalog.toml" ]; then
            info "no $dir/catalog.toml yet: the service shows the page of the first installation"
            next "Catalog: open the site and finish its installation there, with the code this machine prints: journalctl --user -u $u -n 20"
        fi
    else
        ask_value SERVER_ARGS "Extra arguments of campaign.py serve (e.g. --base /data/nights, --bind 127.0.0.1, --port 8765; empty: none)" ""
    fi
    src="$(tmpf unit)"; gen_dashboard_unit > "$src"
    write_file service "$src" "$uf" 644 || rc=$?
    [ "$rc" = 0 ] || return "$rc"
    # a dashboard started by hand in tmux (start_dashboard.sh without the service) holds the port: stop that one only
    if [ "$PROFILE" != catalog ]; then
        if probe tmux -L meteorlink has-session -t dashboard 2> /dev/null; then run tmux -L meteorlink kill-session -t dashboard || true; fi
    fi
    run systemctl --user daemon-reload || return 1
    enable_units service user --now "$u" || return 1
    # KillMode=process (Campaign): restarting the web server never stops a running night
    if [ "$WF" = written ] && [ "$was" = active ]; then run systemctl --user restart "$u" || return 1; fi
}
remove_service() {
    rm_units service; rm_files service
    if [ "$RELOAD_USER" = 1 ]; then run systemctl --user daemon-reload || true; fi
}

# ================================================================================================================ #
# polkit-disks: udisks mounts a disk for the user only in a desktop session, unless this rule says otherwise
# ================================================================================================================ #
gen_polkit_rule() {                                     # the rule, for the user running install.sh
    cat << EOF
// Allow user $ME to mount the external disks (USB, Thunderbolt...: removable or hot-plugged) through udisks without
// a desktop session, so that MeteorLink Campaign mounts them at boot, from SSH and from its Machine tab. Never an
// internal disk (udisks asks filesystem-mount-system for those), nor a disk for another user. Written by the
// install.sh of MeteorLink; polkit reloads its rules by itself.
polkit.addRule(function(action, subject) {
    if (subject.user == "$ME" &&
        (action.id == "org.freedesktop.udisks2.filesystem-mount" ||
         action.id == "org.freedesktop.udisks2.filesystem-mount-other-seat")) {
        return polkit.Result.YES;
    }
});
EOF
}
no_comments() { grep -v '^//' || true; }
check_polkit_disks() {
    local cur rc=0 others
    local d="$ETC/polkit-1/rules.d"
    others="$({ if [ -d "$d" ] && [ ! -r "$d" ] && [ "$SUDO_READ" = 1 ]; then sudo_probe ls "$d/"; else ls "$d/"; fi; } 2> /dev/null \
        | grep meteor | grep -v '^50-meteor-disks.rules$' | grep -v '^50-meteorlink-' | grep -v 'meteorlink-bak' | tr '\n' ' ' || true)"
    cur="$(read_file "$POLKIT_FILE")" || rc=$?
    case "$rc" in
        2) st unknown "/etc/polkit-1/rules.d cannot be read without root (--check --sudo reads it)" ;;
        1) if [ -n "$others" ]; then st differs "only an older rule is there: ${others% } (one disk; this step writes 50-meteor-disks.rules)"
           else st missing "no $POLKIT_FILE"; fi ;;
        *) if ! printf '%s\n' "$cur" | grep -qF "subject.user == \"$ME\""; then st differs "$POLKIT_FILE is not for user $ME"
           elif [ "$(printf '%s\n' "$cur" | no_comments)" != "$(gen_polkit_rule | no_comments)" ]; then
               if printf '%s\n' "$cur" | grep -q '^ *var labels'; then
                   st differs "an older rule: only the disks labelled $(printf '%s\n' "$cur" | sed -n 's/^ *var labels = \[\(.*\)\];.*/\1/p' | head -1) (now: any external disk, chosen in the Machine tab)"
               else st differs "$POLKIT_FILE is not the rule of this version"; fi
           else st installed "any external disk, for $ME${others:+; also there: ${others% }}"; fi ;;
    esac
}
apply_polkit_disks() {
    local src
    src="$(tmpf polkit)"; gen_polkit_rule > "$src"
    write_file --root polkit-disks "$src" "$POLKIT_FILE" 644 || return $?
    if [ -e "$ETC/polkit-1/rules.d/50-meteor-ssd.rules" ] || [ "$(path_state "$ETC/polkit-1/rules.d/50-meteor-ssd.rules")" = unknown ]; then
        info "an older one-disk rule 50-meteor-ssd.rules, if it is still there, is left alone: the new rule replaces it (remove it yourself, with sudo)"
    fi
    info "polkit reloads its rules by itself; test: udisksctl mount -b /dev/<partition> from SSH, with no desktop session open"
}
preview_polkit_disks() { show_diff "$POLKIT_FILE" "$(gen_polkit_rule)"; }
remove_polkit_disks() { rm_files polkit-disks; }

# ================================================================================================================ #
# network-manager: the access point, the roles of the interfaces and the Machine tab all go through NetworkManager.
# Ubuntu Server gives the network to systemd-networkd instead. One file of netplan hands every interface over; the
# networks already described there (cable, Wi-Fi and its passphrase) are kept: netplan writes them for NetworkManager.
# Never applied at once: a session through SSH would be cut half-way. The machine changes over at its next boot.
# ================================================================================================================ #
gen_netplan() {
    printf '%s\n' "# MeteorLink (install.sh, step network-manager): NetworkManager in charge of every interface." \
        "network:" "  version: 2" "  renderer: NetworkManager"
}
nm_unmanaged() {                                        # the Ethernet and Wi-Fi interfaces NetworkManager leaves to another program
    probe nmcli -t -f DEVICE,TYPE,STATE device 2> /dev/null | sed -n 's/^\(.*\):ethernet:unmanaged$/\1/p;s/^\(.*\):wifi:unmanaged$/\1/p' | tr '\n' ' '
}
check_network_manager() {
    local un
    have nmcli || { st missing "package network-manager missing (Ubuntu Server: the network is in the hands of systemd-networkd)"; return; }
    if ! probe nmcli -t -f DEVICE,TYPE,STATE device > /dev/null 2>&1; then st missing "NetworkManager does not answer (systemctl status NetworkManager)"; return; fi
    un="$(nm_unmanaged)"
    if [ -z "$un" ]; then st installed "NetworkManager is in charge of the Ethernet and Wi-Fi interfaces"
    elif [ "$(path_state "$NETPLAN_FILE")" = yes ]; then st differs "$NETPLAN_FILE is there, NetworkManager takes ${un% } over at the next boot: reboot the machine"
    else st missing "not managed by NetworkManager: ${un% }"; fi
}
danger_network_manager() {
    info "DANGER: at the next boot the network of this machine is run by NetworkManager instead of systemd-networkd. Nothing"
    info "changes before. The networks known now (cable, Wi-Fi) are kept, but a box may give this machine ANOTHER ADDRESS:"
    info "keep a way to find it (the page of the box, a screen and a keyboard)."
}
apply_network_manager() {
    local src
    apt_install network-manager network-manager wpasupplicant wireless-regdb || return 1
    src="$(tmpf netplan)"; gen_netplan > "$src"
    write_file --root network-manager "$src" "$NETPLAN_FILE" 600 || return $?
    if [ "$DRY" = 0 ] && ! sudo_probe netplan get > /dev/null; then   # reads the whole configuration, applies nothing
        info "netplan refuses the configuration (the reason is above): $NETPLAN_FILE is taken out again"
        run --root rm -f "$NETPLAN_FILE" || true
        mf_del "$(mf_lines network-manager file | tail -1)"
        return 1
    fi
    next "Network: reboot the machine (sudo reboot), find it again (its address may have changed), then run install/install.sh\
 again: the steps wifi-ap and net-roles need NetworkManager in charge."
}
preview_network_manager() { show_diff "$NETPLAN_FILE" "$(gen_netplan)"; }
remove_network_manager() {
    local before l
    before="$(mf_lines network-manager file)"
    if [ -n "$before" ]; then
        info "DANGER: at the next boot the network goes back to systemd-networkd; the access point and the roles of the"
        info "interfaces made by MeteorLink no longer exist for it."
        rm_files network-manager danger
        [ -n "$(mf_lines network-manager file)" ] || info "reboot the machine for it to apply"
    fi
    while IFS= read -r l <&3; do                        # never removed here: the network of this very session may be its work
        [ -n "$l" ] || continue
        kept "package ${l##*|} (once the machine has rebooted without it: sudo apt remove ${l##*|})"; mf_del "$l"
    done 3<< EOF
$(mf_lines network-manager pkg)
EOF
}

# ================================================================================================================ #
# polkit-net: NetworkManager asks a password for a change of the network unless the user sits at the machine; the
# Machine tab changes it from a service, without a desktop session
# ================================================================================================================ #
NET_ACTIONS="network-control settings.modify.system settings.modify.own enable-disable-network enable-disable-wifi wifi.scan wifi.share.protected wifi.share.open checkpoint-rollback"
gen_net_rule() {                                        # the rule, for the user running install.sh
    local a list="" sep=""
    for a in $NET_ACTIONS; do list="$list$sep        \"org.freedesktop.NetworkManager.$a\""; sep=",
"; done
    cat << EOF
// Allow user $ME to change the network through NetworkManager without a password, also without a desktop session:
// MeteorLink Campaign sets the role of each interface from its Machine tab (Wi-Fi access point or client, Ethernet
// port that serves a network or is a client of one), each change undone by itself unless it is confirmed
// (checkpoint-rollback). Not the name of the machine (settings.modify.hostname), nor anything for another user.
// Written by the install.sh of MeteorLink; polkit reloads its rules by itself.
polkit.addRule(function(action, subject) {
    var allowed = [
$list
    ];
    if (subject.user == "$ME" && allowed.indexOf(action.id) >= 0) {
        return polkit.Result.YES;
    }
});
EOF
}
check_polkit_net() {
    local cur rc=0
    cur="$(read_file "$NET_RULE")" || rc=$?
    case "$rc" in
        2) st unknown "/etc/polkit-1/rules.d cannot be read without root (--check --sudo reads it)" ;;
        1) st missing "no $NET_RULE: NetworkManager asks a password for a change made outside a desktop session" ;;
        *) if ! printf '%s\n' "$cur" | grep -qF "subject.user == \"$ME\""; then st differs "$NET_RULE is not for user $ME"
           elif [ "$(printf '%s\n' "$cur" | no_comments)" != "$(gen_net_rule | no_comments)" ]; then st differs "$NET_RULE is not the rule of this version"
           else st installed "$ME changes the network through NetworkManager without a password"; fi ;;
    esac
}
apply_polkit_net() {
    local src
    src="$(tmpf polkit_net)"; gen_net_rule > "$src"
    write_file --root polkit-net "$src" "$NET_RULE" 644 || return $?
    info "polkit reloads its rules by itself; test from SSH (nothing changes, no password asked):"
    info "  nmcli general permissions | grep -E 'network-control|modify.system'   ->  yes"
}
preview_polkit_net() { show_diff "$NET_RULE" "$(gen_net_rule)"; }
remove_polkit_net() { rm_files polkit-net; }

# ================================================================================================================ #
# sleep-off: nothing inhibits sleep during a night, GNOME or the login screen would suspend the machine
# ================================================================================================================ #
check_sleep_off() {                                     # same criterion as the Machine tab: masked four times
    local s
    # shellcheck disable=SC2086
    s="$(probe systemctl is-enabled $SLEEP_TARGETS 2> /dev/null | tr '\n' ' ' || true)"
    if [ "${s% }" = "masked masked masked masked" ]; then st installed "sleep, suspend, hibernate and hybrid-sleep targets are masked"
    else st missing "targets: ${s:-no answer from systemctl}"; fi
}
apply_sleep_off() {
    local t todo=""
    for t in $SLEEP_TARGETS; do [ "$(unit_state is-enabled "$t")" = masked ] || todo="$todo $t"; done
    [ -n "$todo" ] || { info "already masked"; return 0; }
    # shellcheck disable=SC2086
    run --root systemctl mask $todo || return 1
    mf_add sleep-off mask "${todo# }"
}
# ================================================================================================================ #
# power-key: a short press of the power button does not switch the machine off. In the field it is pressed by
# mistake, and the night stops a minute later. GNOME handles the key while it runs (login screen or desktop: the
# dialog "Power off?" that powers off after 60 s), logind otherwise: both are told to do nothing. The machine is
# switched off from the menu of the desktop or over SSH (systemctl poweroff).
# ================================================================================================================ #
gen_pk_logind() {
    printf '%s\n' "# MeteorLink (install.sh, step power-key): a short press of the power button does nothing" "[Login]" "HandlePowerKey=ignore"
}
gen_pk_dconf() {
    printf '%s\n' "# MeteorLink (install.sh, step power-key): a short press of the power button does nothing" \
        "[org/gnome/settings-daemon/plugins/power]" "power-button-action='nothing'"
}
gen_pk_profile() { printf '%s\n' "user-db:user" "system-db:local"; }
pk_profile_ok() { read_file "$PK_PROFILE" 2> /dev/null | grep -qx 'system-db:local'; }   # this profile reads db/local
pk_gdm() { [ -d "$PK_GDM_DIR" ]; }                         # no gdm3: no login screen to tell
pk_desktop() { pk_gdm || has_desktop; }                    # Ubuntu Server: logind alone answers the button
check_power_key() {
    local a=0 b=0 c=0 miss="" diff=""
    file_cmp "$PK_LOGIND" "$(gen_pk_logind)" || a=$?
    if pk_desktop; then file_cmp "$PK_LOCAL" "$(gen_pk_dconf)" || b=$?; fi
    if pk_gdm; then file_cmp "$PK_GDM" "$(gen_pk_dconf)" || c=$?; fi
    case "$a$b$c" in *3*) st unknown "the files of this step cannot be read without root"; return ;; esac
    [ "$a" = 0 ] || { [ "$a" = 2 ] && miss="$miss logind"; } || diff="$diff logind"
    [ "$b" = 0 ] || { [ "$b" = 2 ] && miss="$miss desktop"; } || diff="$diff desktop"
    [ "$c" = 0 ] || { [ "$c" = 2 ] && miss="$miss login-screen"; } || diff="$diff login-screen"
    if [ -z "$miss$diff" ] && pk_desktop && ! pk_profile_ok; then diff=" $PK_PROFILE does not read system-db:local"; fi
    if [ -z "$miss$diff" ]; then st installed "the power button does nothing on a short press (logind$(pk_desktop && echo ', desktop')$(pk_gdm && echo ', login screen'))"
    elif [ -z "$diff" ] && [ "$a$b$c" = 2"$(pk_desktop && echo 2 || echo 0)$(pk_gdm && echo 2 || echo 0)" ]; then st missing "a short press of the power button switches the machine off"
    else st differs "${miss:+missing:$miss}${miss:+${diff:+; }}${diff:+differs:$diff}"; fi
}
apply_power_key() {
    local src
    src="$(tmpf pk-logind)"; gen_pk_logind > "$src"; write_file --root power-key "$src" "$PK_LOGIND" 644 || return $?
    if ! pk_desktop; then
        run --root systemctl reload systemd-logind || info "logind reads it at the next boot"
        next "Power button: a short press does nothing any more. Switch the machine off with: sudo systemctl poweroff. Holding the button about 5 s still cuts the power: only for a machine that hangs."
        return 0
    fi
    src="$(tmpf pk-dconf)"; gen_pk_dconf > "$src"
    write_file --root power-key "$src" "$PK_LOCAL" 644 || return $?
    if ! pk_profile_ok; then
        local pr; pr="$(tmpf pk-profile)"; gen_pk_profile > "$pr"
        write_file --root power-key "$pr" "$PK_PROFILE" 644 || return $?
    fi
    run --root dconf update || return 1
    if pk_gdm; then
        write_file --root power-key "$src" "$PK_GDM" 644 || return $?
        # its reload compiles the settings again (generate-config); the login screen running now reads them at the next boot
        run --root systemctl reload gdm.service || info "the login screen reads it at the next boot"
    else info "no gdm3 here ($PK_GDM_DIR): no login screen to tell"; fi
    run --root systemctl reload systemd-logind || info "logind reads it at the next boot"
    next "Power button: reboot the machine (not during a night) before trying it: the login screen that runs since the boot keeps its settings, and it is the one that answers the button even while a desktop session is open (it switched the machine off 60 s after a press, without a window, on the 20th of December). Then a short press does nothing. Switch the machine off from the menu of the desktop or with: systemctl poweroff. Holding the button about 5 s still cuts the power: only for a machine that hangs."
}
preview_power_key() {
    show_diff "$PK_LOGIND" "$(gen_pk_logind)"; if pk_desktop; then show_diff "$PK_LOCAL" "$(gen_pk_dconf)"; fi
    if pk_gdm; then show_diff "$PK_GDM" "$(gen_pk_dconf)"; fi
}
remove_power_key() {
    local before; before="$(mf_lines power-key file)"
    rm_files power-key
    [ "$before" != "$(mf_lines power-key file)" ] || return 0
    if pk_desktop; then run --root dconf update || true; fi
    if pk_gdm; then run --root systemctl reload gdm.service || true; fi
    run --root systemctl reload systemd-logind || true
}

remove_sleep_off() {
    local l
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        # shellcheck disable=SC2086
        if confirm "    Allow sleep again (unmask ${l##*|})?" n; then run --root systemctl unmask ${l##*|} && mf_del "$l" && did "sleep targets unmasked"
        else kept "sleep targets masked"; fi
    done 3<< EOF
$(mf_lines sleep-off mask)
EOF
}

# ================================================================================================================ #
# ssh, rdp
# ================================================================================================================ #
check_ssh() {
    pkg_installed openssh-server || { st missing "package openssh-server missing"; return; }
    if [ "$(unit_state is-enabled ssh.service)" = enabled ] || [ "$(unit_state is-enabled ssh.socket)" = enabled ]; then st installed "openssh-server installed, ssh enabled"
    else st differs "openssh-server installed but neither ssh.service nor ssh.socket is enabled"; fi
}
apply_ssh() {
    apt_install ssh openssh-server || return 1
    if [ "$(unit_state is-enabled ssh.service)" = enabled ] || [ "$(unit_state is-enabled ssh.socket)" = enabled ]; then return 0; fi
    enable_units ssh system --now ssh
}
remove_ssh() {
    [ -z "$(mf_lines ssh)" ] || info "if you are connected through SSH, disabling it cuts this very session"
    rm_units ssh; rm_pkgs ssh
}

# GNOME on Ubuntu 26.04 is Wayland only: no x11vnc, no xrdp. GNOME Remote Desktop in system mode ("remote login")
# shows the login screen, then opens a new session.
has_desktop() { pkg_installed gnome-shell || pkg_installed gdm3; }
offered_rdp() { has_desktop; }                          # offered_<id>: false = the step is left out of a run of all the steps
# the sound and Bluetooth of a remote desktop session, the indexer of GNOME: nothing to set on Ubuntu Server
has_audio() { has_desktop || pkg_installed wireplumber; }   # the sound of a desktop, or brought by the step audio
offered_audio() { ! has_desktop; }                      # a desktop comes with all of it
offered_bluetooth() { ! has_desktop; }
offered_rfkill_udev() { has_desktop; }                  # the Bluetooth panel of GNOME: Campaign itself goes through BlueZ
offered_bt_audio_user() { has_audio; }
offered_audio_greeter() { has_desktop; }
offered_audio_group() { has_audio; }
offered_indexer_off() { has_desktop; }
check_rdp() {
    local en port
    has_desktop || { st missing "no graphical interface (GNOME) on this machine: nothing to show remotely, use SSH"; return; }
    pkg_installed gnome-remote-desktop || { st missing "package gnome-remote-desktop missing"; return; }
    en="$(unit_state is-enabled gnome-remote-desktop.service)"
    port="$(probe ss -tln 2> /dev/null | grep -c ':3389 ' || true)"
    if [ "${port:-0}" != 0 ]; then port=listening; else port="NOT listening"; fi
    if [ "$en" = enabled ]; then st installed "gnome-remote-desktop.service enabled; port 3389 $port; credentials and certificate: sudo grdctl --system status"
    else st missing "gnome-remote-desktop.service is '${en:-not enabled}'"; fi
}
apply_rdp() {
    local user
    has_desktop || { info "this step needs the GNOME desktop: on a machine without one, use SSH"; return 10; }
    apt_install rdp gnome-remote-desktop || return 1
    run --root grdctl --system rdp enable || return 1
    info "RDP has its own user name and password, asked by the client before the Ubuntu login screen."
    ask_value RDP_USER "RDP user name" "$ME"; user="$VALUE"
    if [ "$DRY" = 1 ]; then info "(the RDP password would be asked here, not shown, and given to grdctl on its standard input)"; SECRET=""
    elif ! ask_secret "RDP password" 1 255; then
        info "credentials not set: do it by hand with 'sudo grdctl --system rdp set-credentials' (it asks for them)"; SECRET=""
    fi
    if [ "$DRY" = 1 ] || [ -n "$SECRET" ]; then
        # on the standard input, not as arguments: the arguments of a sudo command are written in the system journal
        if ! printf '%s\n%s\n' "$user" "$SECRET" | run --root --stdin grdctl --system rdp set-credentials; then
            info "grdctl refused the credentials given on its input: run 'sudo grdctl --system rdp set-credentials' by hand"
            next "RDP: set the credentials by hand: sudo grdctl --system rdp set-credentials"
        fi
        SECRET=""
    fi
    enable_units rdp system --now gnome-remote-desktop.service || return 1
    next "RDP: the TLS certificate is created by switching the option on once in Settings > System > Remote Desktop > Remote Login;\
 check with 'sudo grdctl --system status'. Client known to work: sdl-freerdp /v:<address> /u:<rdp user> /cert:ignore /dynamic-resolution."
}
remove_rdp() {
    local l
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        info "if you are connected through RDP, this closes this very session"
        if confirm "    Disable the remote desktop (service and RDP)?" n; then
            run --root systemctl disable --now gnome-remote-desktop.service && { run --root grdctl --system rdp disable || true; } && mf_del "$l" && did "remote desktop disabled"
        else kept "remote desktop"; fi
    done 3<< EOF
$(mf_lines rdp unit-enable)
EOF
    rm_pkgs rdp
}

# ================================================================================================================ #
# wifi-ap (dangerous: the Wi-Fi interface leaves the network it is on)
# ================================================================================================================ #
ap_find() {                                             # name of a NetworkManager connection in access point mode
    local n
    probe nmcli -t -f NAME,TYPE connection show 2> /dev/null | sed -n 's/:802-11-wireless$//p' | while IFS= read -r n; do
        if [ "$(probe nmcli -g 802-11-wireless.mode connection show "$n" 2> /dev/null || true)" = ap ]; then printf '%s\n' "$n"; break; fi
    done
}
danger_wifi_ap() {
    info "DANGER: the Wi-Fi interface becomes an access point. If this machine is on a Wi-Fi network now, it leaves it:"
    info "a session opened through that network (SSH, RDP) is cut. Do it from the console or through the cable."
}
check_wifi_ap() {
    local n v
    have nmcli || { st missing "nmcli not found (NetworkManager is needed)"; return; }
    n="$(ap_find || true)"
    [ -n "$n" ] || { st missing "no NetworkManager connection in access point mode"; return; }
    v="$(probe nmcli -g connection.autoconnect,802-11-wireless.ssid,connection.interface-name,ipv4.addresses connection show "$n" 2> /dev/null | tr '\n' ' ' || true)"
    # shellcheck disable=SC2086
    set -- $v
    if [ "${1:-}" = yes ]; then st installed "connection '$n': SSID ${2:-?}, interface ${3:-?}, address ${4:-?}, started at boot"
    else st differs "connection '$n' exists but is not started at boot (autoconnect: ${1:-?})"; fi
}
apply_wifi_ap() {
    local ifc ssid name addr cur
    have nmcli || { info "nmcli not found: NetworkManager is needed"; return 1; }
    nm_allowed || return 1
    NET_TAKEN_READ=0
    cur="$(ap_find || true)"
    if [ -n "$cur" ]; then
        info "the access point connection '$cur' already exists: it is not modified, and no second one is created"
        info "(to change it: nmcli connection modify '$cur' ..., or delete it yourself and run this step again)"
        return 10
    fi
    ask_value AP_IFACE "Wi-Fi interface of the access point" "$(probe nmcli -t -f DEVICE,TYPE device 2> /dev/null | sed -n 's/:wifi$//p' | head -1 || true)"; ifc="$VALUE"
    [ -n "$ifc" ] || { info "no Wi-Fi interface"; return 1; }
    ask_value AP_SSID "Name of the Wi-Fi network (SSID; by default the name of the machine)" "$(machine_name_wanted)"; ssid="$VALUE"
    ask_value AP_NAME "Name of the NetworkManager connection" "meteorlink-ap"; name="$VALUE"
    ask_addr AP_ADDRESS "Address of this machine on that network (its clients get the others from NetworkManager)" "10.42.0.1/24" served "$ifc" || return 1; addr="$VALUE"
    shared_ready
    if [ "$DRY" = 1 ]; then info "(the WPA2 passphrase would be asked here, not shown)"; SECRET="passphrase-not-asked-in-a-dry-run"
    else ask_secret "WPA2 passphrase of the network" 8 63 || return 1; fi
    cur="$(probe nmcli -t -f DEVICE,STATE,CONNECTION device 2> /dev/null | sed -n "s/^$ifc:connected://p" | head -1 || true)"
    [ -z "$cur" ] || info "NOTE: $ifc is connected to '$cur' now. NetworkManager may switch it to the access point at once."
    # no sudo on purpose: the arguments of a sudo command go to the system journal, and the passphrase is one of
    # them. At the console NetworkManager asks for the rights itself; through SSH it cannot (nm_allowed, polkit-net).
    RUN_REDACT="$SECRET"
    if ! run nmcli connection add type wifi ifname "$ifc" con-name "$name" autoconnect yes ssid "$ssid" \
            802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared ipv4.addresses "$addr" \
            wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$SECRET"; then RUN_REDACT=""; SECRET=""; return 1; fi
    RUN_REDACT=""; SECRET=""
    mf_add wifi-ap nmcon "$name"
    if confirm_danger "    Start the access point now (else: at the next boot, or 'nmcli connection up $name')?"; then
        run nmcli connection up "$name" || return 1
    fi
    next "Access point: the dashboard is at http://${addr%/*}:$(dash_port)/ for a computer on the Wi-Fi network '$ssid' (and at\
 http://$(machine_name_wanted).local/ once the steps mdns and http-port are installed). Its clients also reach the Internet\
 through the cable of this machine (NetworkManager 'shared' mode)."
}
remove_wifi_ap() {
    local l
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        info "DANGER: a session opened through the access point '${l##*|}' (SSH, RDP, the dashboard page) is cut at once."
        if confirm_danger "    Delete the access point connection '${l##*|}'?"; then run nmcli connection delete "${l##*|}" && mf_del "$l" && did "access point '${l##*|}' deleted"
        else kept "access point '${l##*|}'"; fi
    done 3<< EOF
$(mf_lines wifi-ap nmcon)
EOF
}

# ================================================================================================================ #
# net-roles (dangerous: an interface may leave the network it is on): the role of each Ethernet port and of the
# Wi-Fi, and the way back in, an interface the Machine tab never changes. The connections made here are called
# meteorlink-<interface>; they start at boot before those of the system (priority 100). A phone shared by USB is
# not asked about: it is a client, and the Machine tab chooses whether it carries the Internet.
# ================================================================================================================ #
NET_PREFIX=meteorlink-
NET_CHANGED=""
NET_ADDED=""
# ip4_net A.B.C.D/NN : "first last host prefix" of its network, as integers; 1 = not an IPv4 address with its prefix
ip4_net() {
    local ip p a b c d x n m
    case "$1" in */*) ;; *) return 1 ;; esac
    ip="${1%/*}"; p="${1##*/}"
    IFS=. read -r a b c d << EOF
$ip
EOF
    for x in "$a" "$b" "$c" "$d" "$p"; do
        case "$x" in ''|*[!0-9]*|????*) return 1 ;; esac
    done
    a=$((10#$a)); b=$((10#$b)); c=$((10#$c)); d=$((10#$d)); p=$((10#$p))
    [ "$a" -le 255 ] && [ "$b" -le 255 ] && [ "$c" -le 255 ] && [ "$d" -le 255 ] && [ "$p" -le 32 ] || return 1
    n=$(( (a << 24) + (b << 16) + (c << 8) + d ))
    m=$(( p == 0 ? 0 : (0xFFFFFFFF << (32 - p)) & 0xFFFFFFFF ))
    printf '%s %s %s %s\n' "$(( n & m ))" "$(( (n & m) | (0xFFFFFFFF ^ m) ))" "$n" "$p"
}
# The networks this machine is on, or will be on after this run: one "interface address/prefix" per line.
NET_TAKEN=""; NET_TAKEN_READ=0
net_taken() { [ "$NET_TAKEN_READ" = 1 ] || { NET_TAKEN="$(probe ip -o -4 addr show 2> /dev/null | awk '$2 != "lo" { print $2, $4 }' || true)"; NET_TAKEN_READ=1; }; }
net_take() {                                            # net_take IFACE [address/prefix] : what IFACE will have (nothing: not known yet)
    net_taken
    NET_TAKEN="$(printf '%s\n' "$NET_TAKEN" | awk -v i="$1" '$1 != i')"
    [ -z "${2:-}" ] || NET_TAKEN="$NET_TAKEN
$1 $2"
}
# net_addr_ok ADDRESS served|fixed IFACE : 0, or 1 with the reason in WHY. The same rules as the Machine tab
# (meteorlink/machine/netconf.py): the prefix given, an address of a machine, apart from every network this machine
# is on; a network served is private and /16 to /30.
WHY=""
net_addr_ok() {
    local r lo hi h p o ol oh x ifc a
    r="$(ip4_net "$1")" || { WHY="not an IPv4 address with its prefix, as 10.43.0.1/24"; return 1; }
    read -r lo hi h p << EOF
$r
EOF
    if [ "$p" -lt 31 ] && { [ "$h" = "$lo" ] || [ "$h" = "$hi" ]; }; then WHY="it is the address of the network itself, not of a machine on it"; return 1; fi
    if [ "$2" = served ]; then
        [ "$p" -ge 16 ] && [ "$p" -le 30 ] || { WHY="a network served has a prefix from /16 to /30"; return 1; }
        [ "$((h >> 24))" = 10 ] || [ "$((h >> 20))" = "$((0xAC1))" ] || [ "$((h >> 16))" = "$((0xC0A8))" ] || {
            WHY="a network served has a private address (10.x, 172.16-31.x, 192.168.x)"; return 1; }
    fi
    net_taken
    while read -r ifc a; do
        [ -n "$a" ] && [ "$ifc" != "$3" ] || continue
        o="$(ip4_net "$a")" || continue
        read -r ol oh x x << EOF
$o
EOF
        if [ "$lo" -le "$oh" ] && [ "$ol" -le "$hi" ]; then WHY="it overlaps $a, the network of $ifc"; return 1; fi
    done << EOF
$NET_TAKEN
EOF
}
# ask_addr KEY "question" default served|fixed IFACE [word] : VALUE = a valid address with its prefix, or the word;
# saved once it is valid, asked again (3 times at most) when it is not
ask_addr() {
    local def ans tries=0
    def="$(answer_get "$1")" || def="$3"
    while :; do
        if [ "$YES" = 1 ]; then ans="$def"; info "$2: ${def:-(empty)} (--yes)"
        else printf '    %s [%s]: ' "$2" "$def"; ans=""; IFS= read -r ans || echo; ans="${ans:-$def}"; fi
        if { [ -n "${6:-}" ] && [ "$ans" = "$6" ]; } || net_addr_ok "$ans" "$4" "$5"; then VALUE="$ans"; answer_set "$1" "$ans"; return 0; fi
        info "${ans:-(empty)}: $WHY"; tries=$((tries + 1))
        if [ "$YES" = 1 ] || [ "$tries" -ge 3 ]; then return 1; fi
    done
}
# ask_ips KEY "question" default : VALUE = IPv4 addresses separated by commas, or empty for the word none (the only
# way to drop a value saved by an earlier run); saved once valid
ask_ips() {
    local def ans x ok tries=0
    def="$(answer_get "$1")" || def="$3"
    [ -n "$def" ] || def=none
    while :; do
        if [ "$YES" = 1 ]; then ans="$def"; info "$2: $def (--yes)"
        else printf '    %s [%s]: ' "$2" "$def"; ans=""; IFS= read -r ans || echo; ans="${ans:-$def}"; fi
        if [ "$ans" = none ] || [ "$ans" = - ]; then VALUE=""; answer_set "$1" none; return 0; fi
        ans="$(printf '%s' "$ans" | tr -s ' ,' ',,' | sed -e 's/^,//' -e 's/,$//')"; ok=1
        for x in $(printf '%s' "$ans" | tr ',' ' '); do ip4_net "$x/32" > /dev/null || ok=0; done
        if [ "$ok" = 1 ] && [ -n "$ans" ]; then VALUE="$ans"; answer_set "$1" "$ans"; return 0; fi
        info "$ans: IPv4 addresses as 192.168.1.1, separated by commas, or none"; tries=$((tries + 1))
        if [ "$YES" = 1 ] || [ "$tries" -ge 3 ]; then return 1; fi
    done
}
# nm_allowed : 0 unless NetworkManager says this session may not change the connections of the system (through SSH
# no question can be asked: the step polkit-net gives the right)
nm_allowed() {
    local un; un="$(nm_unmanaged)"
    if [ -n "$un" ]; then
        info "NetworkManager is not in charge of ${un% } yet: install the step network-manager first, then reboot the machine"
        next "NetworkManager in charge of the network: install/install.sh --only network-manager, then reboot"; return 1
    fi
    case "$(probe nmcli -t general permissions 2> /dev/null | sed -n 's/^org\.freedesktop\.NetworkManager\.settings\.modify\.system://p' | head -1 || true)" in
        no|auth) info "NetworkManager does not let $ME change the connections of the system from this session (through SSH it"
                 info "cannot ask for a password): install the step polkit-net first, or run this step at the console."
                 next "The right to change the network: install/install.sh --only polkit-net"; return 1 ;;
    esac
}
shared_ready() {                                        # a network served needs the DHCP server NetworkManager starts
    have dnsmasq || [ -x "$R/usr/sbin/dnsmasq" ] || {
        info "NOTE: dnsmasq is not installed: NetworkManager needs it to give the addresses on a network it serves"
        next "A network served gives no address without dnsmasq: sudo apt install dnsmasq-base"; }
}
key_of() { printf '%s' "$1" | tr -c 'A-Za-z0-9' _; }
net_devs() {                                            # net_devs ethernet|wifi : the interfaces of this type
    local d
    probe nmcli -t -f DEVICE,TYPE device 2> /dev/null | sed -n "s/:$1\$//p" | while IFS= read -r d; do
        case "$(basename "$(probe readlink -f "$R/sys/class/net/$d/device/driver" 2> /dev/null || true)")" in
            rndis_host|cdc_ether|cdc_ncm|ipheth|cdc_mbim|qmi_wwan) ;;   # a phone shared by USB
            *) printf '%s\n' "$d" ;;
        esac
    done
}
net_con_of() { probe nmcli -t -f DEVICE,STATE,CONNECTION device 2> /dev/null | sed -n "s/^$1:connected[^:]*://p" | head -1; }
net_role() {                                            # net_role IFACE : what it does now, in words
    local c v t m a
    c="$(net_con_of "$1")"
    [ -n "$c" ] || { printf 'not connected'; return; }
    v="$(probe nmcli -g connection.type,ipv4.method,ipv4.addresses connection show "$c" 2> /dev/null | tr '\n' '|' || true)"
    IFS='|' read -r t m a << EOF
$v
EOF
    if [ "$t" = 802-11-wireless ] && [ "$(probe nmcli -g 802-11-wireless.mode connection show "$c" 2> /dev/null || true)" = ap ]; then
        printf "access point ('%s')" "$c"; return
    fi
    case "$m" in
        shared) printf "serves a network, %s ('%s')" "${a:-?}" "$c" ;;
        manual) printf "client, fixed address %s ('%s')" "${a:-?}" "$c" ;;
        *) printf "client, address given by the network ('%s')" "$c" ;;
    esac
}
net_rescue() { [ ! -f "$NET_CONF" ] || sed -n 's/^rescue *= *"\([^"]*\)".*/\1/p' "$NET_CONF" | head -1; }
# ask_choice KEY "question" default choice... : VALUE = one of the choices, saved once it is valid
ask_choice() {
    local key="$1" q="$2" def="$3" ans c tries=0
    shift 3
    while :; do
        if [ "$YES" = 1 ]; then ans="$def"; info "$q: $def (--yes)"
        else printf '    %s (%s) [%s]: ' "$q" "$(printf '%s' "$*" | tr ' ' /)" "$def"; ans=""; IFS= read -r ans || echo; ans="${ans:-$def}"; fi
        for c in "$@"; do
            if [ "$ans" = "$c" ]; then VALUE="$ans"; answer_set "$key" "$ans"; return 0; fi
        done
        info "not one of: $*"; tries=$((tries + 1))
        if [ "$YES" = 1 ] || [ "$tries" -ge 3 ]; then return 1; fi
    done
}
net_con_set() {                                         # net_con_set IFACE TYPE setting value... : meteorlink-IFACE made or changed
    local d="$1" t="$2" n="$NET_PREFIX$1"
    shift 2
    if probe nmcli -t -f NAME connection show 2> /dev/null | grep -xF -- "$n" > /dev/null; then   # not grep -q: pipefail
        run nmcli connection modify "$n" "$@" || return 1
    else
        run nmcli connection add type "$t" ifname "$d" con-name "$n" autoconnect yes connection.autoconnect-priority 100 "$@" || return 1
        mf_add net-roles nmcon "$n"
        NET_ADDED="$NET_ADDED $n"
    fi
    NET_CHANGED="$NET_CHANGED $n"
}
# What is asked is first written down (net_plan), checked as a whole, and only then run (net_plan_run): a question
# that fails, a passphrase typed wrong or an address refused leaves nothing made.
PLAN=()
net_plan() { local d="$1" t="$2"; shift 2; PLAN+=("$d" "$t" "$#" "$@"); }
net_plan_run() {
    local i=0 n
    while [ "$i" -lt "${#PLAN[@]}" ]; do
        n="${PLAN[$((i + 2))]}"
        net_con_set "${PLAN[$i]}" "${PLAN[$((i + 1))]}" "${PLAN[@]:$((i + 3)):$n}" || return 1
        i=$((i + 3 + n))
    done
}
net_failed() {                                          # a command failed half-way: say what is in place, offer to take back what was made
    local n l
    [ -n "$NET_CHANGED" ] || { info "nothing was made or changed"; return 0; }
    info "made or changed BEFORE the failure:$NET_CHANGED. They are in place and start at boot (or when their cable is"
    info "plugged): a connection changed is not put back as it was, run this step again to set it."
    for n in $NET_ADDED; do
        if confirm "    Delete '$n', made by this run?" y; then
            run nmcli connection delete "$n" || continue
            while IFS= read -r l; do [ "${l##*|}" != "$n" ] || mf_del "$l"; done << EOF
$(mf_lines net-roles nmcon)
EOF
        fi
    done
}
danger_net_roles() {
    info "DANGER: an interface may leave the network it is on: a session opened through it (SSH, RDP, this dashboard)"
    info "is cut. An Ethernet port that serves a network gives the addresses (DHCP): never plug it into a network that"
    info "has its own server (a box, the network of a lab), whose devices could take their address from this machine."
    info "Run this step from the console, or through an interface you keep as it is (keep)."
}
check_net_roles() {
    local d roles="" r
    have nmcli || { st missing "nmcli not found (NetworkManager is needed)"; return; }
    for d in $(net_devs ethernet) $(net_devs wifi); do roles="$roles; $d: $(net_role "$d")"; done
    r="$(net_rescue)"
    if [ -z "$r" ]; then st missing "the way back in is not chosen yet (no $NET_CONF)${roles}"
    elif [ "$r" != none ] && ! { net_devs ethernet; net_devs wifi; } | grep -xF -- "$r" > /dev/null; then
        st differs "the way back in, $r, is not an interface of this machine: nothing is protected${roles}"
    else st installed "way back in: $r${roles}"; fi
}
apply_net_roles() {
    local d k i=0 addr gw dns ssid eths wifis def n sug="" serves="" saved r lo hi x g
    have nmcli || { info "nmcli not found: NetworkManager is needed"; return 1; }
    nm_allowed || return 1
    NET_CHANGED=""; NET_ADDED=""; PLAN=(); NET_TAKEN_READ=0; SECRET=""
    eths="$(net_devs ethernet | tr '\n' ' ')"; wifis="$(net_devs wifi | tr '\n' ' ')"
    info "Each interface either serves a network (it gives the addresses, DHCP, and shares the Internet of this machine,"
    info "NAT) or is a client of one (a box, the network of a lab: address given by the network, or a fixed one)."
    info "keep = leave it as it is now. Everything can be changed later from the Machine tab."
    info "Nothing is made before every question is answered."
    for d in $eths; do
        i=$((i + 1)); k="$(key_of "$d")"
        def="$(answer_get "NET_ROLE_$k" || true)"; [ -n "$def" ] || def=keep
        ask_choice "NET_ROLE_$k" "Ethernet $d, now $(net_role "$d"). Role" "$def" server client keep || return 1
        case "$VALUE" in
            server)
                ask_addr "NET_ADDR_$k" "Address of this machine on the network of $d (its devices get the others)" "10.$((42 + i)).0.1/24" served "$d" || return 1
                addr="$VALUE"; net_take "$d" "$addr"; serves="$serves $d"
                net_plan "$d" ethernet ipv4.method shared ipv4.addresses "$addr" ipv4.gateway "" ipv4.dns "" ipv6.method disabled ;;
            client)
                ask_addr "NET_CLIENT_$k" "Address of this machine on the network of $d: dhcp (given by the network), or a fixed one as a.b.c.d/nn" dhcp fixed "$d" dhcp || return 1
                addr="$VALUE"
                if [ "$addr" = dhcp ]; then
                    net_take "$d"
                    net_plan "$d" ethernet ipv4.method auto ipv4.addresses "" ipv4.gateway "" ipv4.dns "" ipv6.method auto
                else
                    net_take "$d" "$addr"
                    ask_ips "NET_GW_$k" "Router of that network (none: the Internet does not come through $d)" "" || return 1; gw="$VALUE"
                    case "$gw" in *,*) info "one router only"; return 1 ;; esac
                    if [ -n "$gw" ]; then
                        r="$(ip4_net "$addr")"; read -r lo hi x x << EOF
$r
EOF
                        g="$(ip4_net "$gw/32")"; g="${g%% *}"
                        [ "$g" -ge "$lo" ] && [ "$g" -le "$hi" ] || { info "the router $gw is not on the network of $addr"; return 1; }
                    fi
                    ask_ips "NET_DNS_$k" "Name servers (DNS), separated by commas (none: names do not resolve through $d)" "$gw" || return 1; dns="$VALUE"
                    net_plan "$d" ethernet ipv4.method manual ipv4.addresses "$addr" ipv4.gateway "$gw" ipv4.dns "$dns" ipv6.method auto
                fi ;;
            keep) case "$(net_role "$d")" in "serves a network"*) serves="$serves $d" ;; esac ;;
        esac
    done
    for d in $wifis; do
        k="$(key_of "$d")"
        def="$(answer_get "NET_ROLE_$k" || true)"; [ -n "$def" ] || def=keep
        ask_choice "NET_ROLE_$k" "Wi-Fi $d, now $(net_role "$d"). Role" "$def" ap client keep || return 1
        case "$VALUE" in
            ap) n="$(ap_find || true)"
                if [ -n "$n" ]; then info "the access point is the connection '$n' (step wifi-ap): nothing to do here"; serves="$serves $d"
                else info "the access point is made by the step wifi-ap"; next "Access point: install/install.sh --only wifi-ap"; fi
                if probe nmcli -t -f NAME connection show 2> /dev/null | grep -xF -- "$NET_PREFIX$d" > /dev/null; then
                    info "NOTE: the connection '$NET_PREFIX$d' (client of a network) is kept: when its network is in reach at boot, it"
                    info "is joined before the access point starts. Remove it from the Machine tab (known networks) if this is not wanted."
                fi ;;
            client)
                info "Networks seen now by $d:"
                probe nmcli -t -f SSID,SIGNAL,SECURITY device wifi list ifname "$d" 2> /dev/null | awk -F: '$1 != "" && !seen[$1]++ { printf "      %-32s signal %3s  %s\n", $1, $2, $3 }' | head -15 || true
                ask_value "NET_SSID_$k" "Name of the network to join (SSID)" ""; ssid="$VALUE"
                [ -n "$ssid" ] || { info "no network given"; return 1; }
                if [ "$(probe nmcli -g 802-11-wireless.ssid connection show "$NET_PREFIX$d" 2> /dev/null || true)" = "$ssid" ] &&
                        confirm "    Keep the passphrase already saved for '$ssid'?" y; then
                    net_plan "$d" wifi ssid "$ssid" 802-11-wireless.mode infrastructure
                else
                    if [ "$DRY" = 1 ]; then info "(the passphrase would be asked here, not shown)"; SECRET="passphrase-not-asked-in-a-dry-run"
                    else ask_secret "WPA2 / WPA3 passphrase of '$ssid'" 8 63 || return 1; fi
                    net_plan "$d" wifi ssid "$ssid" 802-11-wireless.mode infrastructure wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$SECRET"
                fi
                n="$(ap_find || true)"
                [ -z "$n" ] || info "the access point '$n' takes over when '$ssid' is out of reach (its priority is lower)" ;;
            keep) case "$(net_role "$d")" in "access point"*) serves="$serves $d" ;; esac ;;
        esac
    done
    # the way back in: an Ethernet port that serves (plug a computer, it gets an address), else the access point
    for d in $serves; do sug="$d"; break; done
    saved="$(net_rescue)"; def="${sug:-none}"
    case " $eths $wifis none " in
        *" $saved "*) [ -z "$saved" ] || def="$saved" ;;
        *) [ -z "$saved" ] || info "the way back in saved, $saved, is not an interface of this machine any more" ;;
    esac
    info "The way back in: the Machine tab will never change this interface, so that the machine stays reachable"
    info "whatever is changed there (by a cable on a port that serves, or by the access point)."
    [ "$def" != none ] || [ -z "$sug" ] || info "(none is the choice saved; $sug serves a network and could be it)"
    # shellcheck disable=SC2086
    ask_choice NET_RESCUE "Interface kept as the way back in (none: every one can be changed from the page)" "$def" $eths $wifis none || { SECRET=""; return 1; }
    case " $serves none " in
        *" $VALUE "*) ;;
        *) info "NOTE: $VALUE neither serves a network nor is the access point: it is a way back in only while the network it"
           info "is a client of is in reach." ;;
    esac
    case " ${PLAN[*]:-} " in *" shared "*) shared_ready ;; esac
    # every answer is given and valid: now the connections, then the file
    RUN_REDACT="$SECRET"   # never through sudo: the arguments of sudo go to the journal
    if ! net_plan_run; then RUN_REDACT=""; SECRET=""; PLAN=(); net_failed; return 1; fi
    RUN_REDACT=""; SECRET=""; PLAN=()
    n="$(tmpf network_toml)"
    { echo "# MeteorLink: written by install/install.sh (step net-roles), read by MeteorLink Campaign."
      echo "# The way back in: the Machine tab never changes this interface (\"none\": it may change all of them)."
      printf 'rescue = "%s"\n' "$VALUE"; } > "$n"
    write_file --replace net-roles "$n" "$NET_CONF" 644 || { net_failed; return 1; }
    [ -n "$NET_CHANGED" ] || return 0
    info "made or changed:$NET_CHANGED (started at boot, before the connections of the system)"
    for n in $NET_CHANGED; do
        if confirm_danger "    Start $n now (a session through ${n#"$NET_PREFIX"} is cut; else: at the next boot, when its cable is plugged, or 'nmcli connection up $n')?"; then
            run nmcli connection up "$n" || info "$n could not start now (the reason is above; no cable, network out of reach?): it starts by itself when it can"
        fi
    done
}
remove_net_roles() {
    local l d
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        if ! probe nmcli -t -f NAME connection show 2> /dev/null | grep -xF -- "${l##*|}" > /dev/null; then
            mf_del "$l"; info "the connection '${l##*|}' is gone already (deleted by hand or from the Machine tab)"; continue
        fi
        info "DANGER: a session opened through '${l##*|}' is cut; the interface goes back to another connection of the"
        info "system if it has one (it is asked to connect again right after)."
        if confirm_danger "    Delete the connection '${l##*|}'?"; then
            run nmcli connection delete "${l##*|}" && mf_del "$l" && did "connection '${l##*|}' deleted"
            d="${l##*|}"; d="${d#"$NET_PREFIX"}"
            [ ! -e "$R/sys/class/net/$d" ] || run nmcli device connect "$d" || info "$d has no other connection to start: make one (nmcli device connect $d), or run install/install.sh --only net-roles"
        else kept "connection '${l##*|}'"; fi
    done 3<< EOF
$(mf_lines net-roles nmcon)
EOF
    rm_files net-roles
}

# ================================================================================================================ #
# hostname (dangerous: the name by which the other machines reach this one changes)
# ================================================================================================================ #
machine_name() { probe head -1 "$ETC/hostname" 2> /dev/null || true; }   # /etc/hostname: what hostnamectl sets
machine_name_wanted() {                                 # the name chosen with this script, else the name now
    local n; n="$(answer_get MACHINE_NAME || true)"; [ -n "$n" ] || n="$(machine_name)"; printf '%s' "${n:-$NAME_DEFAULT}"
}
name_ok() { [ "$1" != localhost ] && printf '%s' "$1" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'; }
hosts_name() { read_file "$HOSTS_FILE" 2> /dev/null | sed -n 's/^127\.0\.1\.1[[:space:]]\{1,\}\([^[:space:]]*\).*/\1/p' | head -1; }
hosts_has() {                                           # the 127.0.1.1 line names this host (alone or before a domain)
    read_file "$HOSTS_FILE" 2> /dev/null | awk -v n="$1" '/^127\.0\.1\.1[ \t]/ { for (i = 2; i <= NF; i++) if ($i == n) ok = 1; exit } END { exit !ok }'
}
gen_hosts() {                                           # gen_hosts NEW OLD: 127.0.1.1 given to NEW (Debian's way)
    local has=0; [ -z "$(hosts_name)" ] || has=1   # a 127.0.1.1 line to rewrite, else one to add
    read_file "$HOSTS_FILE" | awk -v n="$1" -v o="$2" -v has="$has" '
        /^127\.0\.1\.1[ \t]/ { if (done) next
            # the former name becomes the new one, also in host.domain; the other aliases are kept
            line = "127.0.1.1"; found = 0
            for (i = 2; i <= NF; i++) {
                f = $i
                if (o != "" && f == o) { f = n; found = 1 }
                else if (o != "" && index(f, o ".") == 1) f = n substr(f, length(o) + 1)
                sep = (i == 2 ? "\t" : " "); line = line sep f
            }
            print (found ? line : "127.0.1.1\t" n); done = 1; next }
        { print }
        /^127\.0\.0\.1[ \t]/ && !has && !done { print "127.0.1.1\t" n; done = 1 }
        END { if (!done) print "127.0.1.1\t" n }'
}
danger_hostname() {
    info "DANGER: the name by which the other machines reach this one changes. What uses the former name stops"
    info "working: an SSH configuration or a bookmark with $(machine_name).local. The Wi-Fi network keeps its name (the way to"
    info "change it is given below). A session open now (SSH, remote desktop) is not cut."
}
check_hostname() {
    local cur want hosts
    cur="$(machine_name)"; want="$(answer_get MACHINE_NAME | tr 'A-Z' 'a-z' || true)"; hosts="$(hosts_name || true)"
    if [ -z "$want" ]; then st missing "the name is not chosen with this script yet (now: ${cur:-?}; proposed: $NAME_DEFAULT)"
    elif [ "$cur" != "$want" ]; then st differs "the machine is called ${cur:-?}, the name chosen is $want"
    elif ! hosts_has "$want"; then st differs "$HOSTS_FILE gives 127.0.1.1 to ${hosts:-no name}, not to $want"
    else st installed "$want: dashboard http://$want.local, ssh $ME@$want.local (from every network of this machine)"; fi
}
preview_hostname() { local w; w="$(answer_get MACHINE_NAME || true)"; [ -z "$w" ] || hosts_has "$w" || show_diff "$HOSTS_FILE" "$(gen_hosts "$w" "$(machine_name)")"; }
apply_hostname() {
    local cur name src n ssid def ans tries=0 rc=0
    cur="$(machine_name)"
    info "The name of this machine is how a computer or a phone on its networks reaches it, without its address:"
    info "  the dashboard: http://NAME.local     SSH: ssh $ME@NAME.local     the Wi-Fi network takes this name by default"
    info "  (NAME.local is published on every network of the machine by the step mdns; port 80 by the step http-port)."
    info "Lower case letters, digits and dashes (not first nor last), at most 63. It is also the name shown by the terminal."
    while :; do   # asked here and not through ask_value: a name is saved only once it is valid
        def="$(answer_get MACHINE_NAME || true)"; [ -n "$def" ] || def="$NAME_DEFAULT"
        if [ "$YES" = 1 ]; then ans="$def"; info "Name of this machine: $def (--yes)"
        else printf '    %s [%s]: ' "Name of this machine (now: ${cur:-?})" "$def"; ans=""; IFS= read -r ans || echo; ans="${ans:-$def}"; fi
        name="$(printf '%s' "$ans" | tr 'A-Z' 'a-z')"
        if name_ok "$name"; then break; fi
        info "not a name: '$ans' (letters a-z, digits, dashes; not localhost)"; tries=$((tries + 1))
        if [ "$YES" = 1 ] || [ "$tries" -ge 3 ]; then return 1; fi
    done
    # /etc/hosts first: sudo looks the name of the machine up there. Left as it is when it already gives 127.0.1.1
    # to this name (whatever the spaces, the domain or the aliases).
    if hosts_has "$name"; then info "/etc/hosts already gives 127.0.1.1 to $name: not rewritten"
    else
        src="$(tmpf hosts)"; gen_hosts "$name" "${cur:-$(hosts_name)}" > "$src" || return 1
        write_file --root hostname "$src" "$HOSTS_FILE" 644 || rc=$?
    fi
    if [ "$rc" = 10 ]; then info "/etc/hosts kept: the name of the machine is not changed"; return 10; fi
    [ "$rc" = 0 ] || return "$rc"
    answer_set MACHINE_NAME "$name"
    # Ubuntu Server: cloud-init sets the machine up at its first boot, and may write /etc/hosts again at every boot
    # with the name of the SD card (manage_etc_hosts, as Raspberry Pi Imager asks). Its work is done: switched off.
    if [ -d "$ETC/cloud" ] && [ ! -e "$CLOUD_OFF" ]; then
        info "cloud-init could give its former name back to this machine at a next boot: it is switched off (it has done its work)"
        src="$(tmpf cloud)"; echo "MeteorLink (install.sh, step hostname): the name and the network of this machine are set by hand." > "$src"
        write_file --root hostname "$src" "$CLOUD_OFF" 644 || return $?
    fi
    if [ "$cur" != "$name" ]; then
        [ -n "$(mf_lines hostname name)" ] || mf_add hostname name "${cur:-localhost}"   # the name before the FIRST change
        run --root hostnamectl set-hostname "$name" || return 1
        if [ "$(unit_state is-enabled avahi-daemon.service)" = enabled ]; then run --root systemctl try-restart avahi-daemon.service || true; fi
        info "this machine is now called $name"
    fi
    n="$(ap_find || true)"
    if [ -n "$n" ]; then
        ssid="$(probe nmcli -g 802-11-wireless.ssid connection show "$n" 2> /dev/null || true)"
        if [ "$ssid" != "$name" ]; then
            info "The Wi-Fi network of the access point is still called '$ssid'. To give it the name of the machine (every device"
            info "on it is cut and has to join '$name', with the same passphrase), from the console or through the cable:"
            info "  nmcli connection modify '$n' 802-11-wireless.ssid '$name' && nmcli connection up '$n'"
        fi
    fi
    next "From every network of this machine: http://$name.local and ssh $ME@$name.local (steps mdns and http-port)."
}
remove_hostname() {
    local l old
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        old="${l##*|}"
        info "DANGER: the name by which the other machines reach this one changes back to $old."
        if confirm_danger "    Give this machine its former name $old back (and /etc/hosts as it was)?"; then
            restore_files hostname   # /etc/hosts first, then the name: they go together
            run --root hostnamectl set-hostname "$old" && mf_del "$l" && did "this machine is called $old again"
            if [ "$(unit_state is-enabled avahi-daemon.service)" = enabled ]; then run --root systemctl try-restart avahi-daemon.service || true; fi
        else kept "the name $(machine_name) and /etc/hosts"; return 0; fi
    done 3<< EOF
$(mf_lines hostname name)
EOF
    rm_files hostname   # /etc/hosts changed without a change of name (the name was already the one chosen)
}
restore_files() {                                       # restore_files STEP : put back the backups, without asking
    local l s k dest bak root rootopt
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        IFS='|' read -r s k dest bak root << EOF2
$l
EOF2
        [ "$bak" != "-" ] || continue
        rootopt=""; [ "$root" != 1 ] || rootopt=--root
        run $rootopt cp -p "$bak" "$dest" && mf_del "$l" && did "restored $dest"
    done 3<< EOF2
$(mf_lines "$1" file)
EOF2
}

# ================================================================================================================ #
# mdns: NAME.local answered by Avahi on every network of the machine (the Wi-Fi, the cables, a phone shared by USB),
# in IPv4 (the dashboard listens on IPv4). mDNS asks the machines of the same network only: it cannot clash with the
# DNS of another network a computer is also on.
# ================================================================================================================ #
MDNS_MARK="# MeteorLink (install step mdns): the name is published on every network of the machine, in IPv4."
MDNS_OLD_MARK="# MeteorLink (install step mdns): the name is published on the Wi-Fi of the access point only, in IPv4."
gen_avahi() {                                           # the configuration of Avahi as it is, with our settings
    read_file "$AVAHI_CONF" | awk -v mark="$MDNS_MARK" -v old="$MDNS_OLD_MARK" '
        $0 == old { skip = 1; next }                    # the former version: its mark, then its allow-interfaces line
        skip && /^allow-interfaces=/ { skip = 0; next }
        { skip = 0 }
        $0 == mark || $0 == "use-ipv6=no" || $0 == "publish-aaaa-on-ipv4=no" { next }
        /^\[/ { sec = $0; print
                if (sec == "[server]") { print mark; print "use-ipv6=no" }
                if (sec == "[publish]") print "publish-aaaa-on-ipv4=no"
                next }
        sec == "[server]" && /^(allow-interfaces|use-ipv6)=/ { print "#" $0; next }
        sec == "[publish]" && /^publish-aaaa-on-ipv4=/ { print "#" $0; next }
        { print }'
}
check_mdns() {
    local rc=0 only
    pkg_installed avahi-daemon || { st missing "package avahi-daemon missing"; return; }
    file_cmp "$AVAHI_CONF" "$(gen_avahi)" || rc=$?
    case "$rc" in
        0) if [ "$(unit_state is-enabled avahi-daemon.service)" = enabled ]; then st installed "$(machine_name).local answered on every network (IPv4)"
           else st differs "avahi-daemon.service is not enabled"; fi ;;
        1) only="$(read_file "$AVAHI_CONF" 2> /dev/null | sed -n 's/^allow-interfaces=//p' | head -1 || true)"
           if [ -n "$only" ]; then st differs "$AVAHI_CONF publishes the name on $only only (wanted: every network, IPv4)"
           else st differs "$AVAHI_CONF does not publish the name in IPv4 only"; fi ;;
        2) st missing "no $AVAHI_CONF" ;;
        *) st unknown "$AVAHI_CONF cannot be read" ;;
    esac
}
preview_mdns() { show_diff "$AVAHI_CONF" "$(gen_avahi)"; }
apply_mdns() {
    local src
    apt_install mdns avahi-daemon || return 1
    if [ ! -e "$AVAHI_CONF" ]; then info "(no $AVAHI_CONF yet: the package would bring it; nothing more in a dry run)"; return 0; fi
    src="$(tmpf avahi)"; gen_avahi > "$src"
    info "NAME.local will answer on every network of this machine: its Wi-Fi, its cables, a phone shared by USB."
    write_file --root mdns "$src" "$AVAHI_CONF" 644 || return $?
    [ "$WF" != written ] || run --root systemctl restart avahi-daemon.service || return 1
    enable_units mdns system --now avahi-daemon.service
}
remove_mdns() {
    local before; before="$(mf_lines mdns file)"
    rm_files mdns
    if [ "$before" != "$(mf_lines mdns file)" ]; then run --root systemctl try-restart avahi-daemon.service || true; fi
    rm_units mdns; rm_pkgs mdns
}

# ================================================================================================================ #
# http-port: port 80 of this machine sent to the port of the dashboard, from every network (nftables redirect, in a
# table of its own: nothing else of the firewall is touched). The dashboard itself keeps its port and needs no right.
# ================================================================================================================ #
gen_http_nft() {
    cat << EOF
# MeteorLink (install step http-port): http://NAME.local reaches the dashboard, from every network of the machine.
# Port 80 of this machine is sent to the port of the dashboard: the web sites the devices of a network it serves
# open through it (fib daddr type local) are not touched. Loaded at boot by $HTTP_UNIT, removed when it stops.
# The first two lines make loading it twice harmless.
table ip meteorlink
delete table ip meteorlink
table ip meteorlink {
	chain prerouting {
		type nat hook prerouting priority dstnat; policy accept;
		fib daddr type local tcp dport 80 redirect to :$1
	}
}
EOF
}
gen_http_unit() {
    cat << EOF
[Unit]
Description=MeteorLink: port 80 sent to the dashboard
After=network-pre.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f $HTTP_NFT_PATH
ExecStop=-/usr/sbin/nft delete table ip meteorlink
[Install]
WantedBy=multi-user.target
EOF
}
check_http_port() {
    local rc=0 rc2=0 only
    file_cmp "$HTTP_NFT" "$(gen_http_nft "$(dash_port)")" || rc=$?
    file_cmp "$HTTP_UNIT_FILE" "$(gen_http_unit)" || rc2=$?
    only="$(read_file "$HTTP_NFT" 2> /dev/null | sed -n 's/.*iifname "\([^"]*\)".*dport 80 .*/\1/p' | head -1 || true)"
    if [ -n "$only" ]; then st differs "$HTTP_NFT sends port 80 of $only only (wanted: every network)"
    elif [ "$rc" = 2 ] || [ "$rc2" = 2 ]; then st missing "no $HTTP_NFT or $HTTP_UNIT_FILE"
    elif [ "$rc" != 0 ]; then st differs "$HTTP_NFT does not send port 80 to $(dash_port)"
    elif [ "$rc2" != 0 ]; then st differs "$HTTP_UNIT_FILE differs from what this script writes"
    elif [ "$(unit_state is-enabled "$HTTP_UNIT")" != enabled ]; then st differs "$HTTP_UNIT is not enabled"
    elif [ "$(unit_state is-active "$HTTP_UNIT")" != active ]; then st differs "$HTTP_UNIT is enabled but not active (systemctl status $HTTP_UNIT)"
    else st installed "port 80 sent to $(dash_port), from every network: http://$(machine_name).local/"; fi
}
preview_http_port() {
    show_diff "$HTTP_NFT" "$(gen_http_nft "$(dash_port)")"
    show_diff "$HTTP_UNIT_FILE" "$(gen_http_unit)"
}
apply_http_port() {
    local src changed=0
    apt_install http-port nftables || return 1
    src="$(tmpf http_nft)"; gen_http_nft "$(dash_port)" > "$src"
    write_file --root http-port "$src" "$HTTP_NFT" 644 || return $?
    [ "$WF" != written ] || changed=1
    src="$(tmpf http_unit)"; gen_http_unit > "$src"
    write_file --root http-port "$src" "$HTTP_UNIT_FILE" 644 || return $?
    [ "$WF" != written ] || { changed=1; run --root systemctl daemon-reload || return 1; }
    if [ "$(unit_state is-enabled "$HTTP_UNIT")" = enabled ]; then
        [ "$changed" = 0 ] || run --root systemctl restart "$HTTP_UNIT" || return 1
    else enable_units http-port system --now "$HTTP_UNIT" || return 1; fi
    next "http://$(machine_name).local/ from every network of this machine (the address with :$(dash_port) still works)."
}
remove_http_port() {
    local before; before="$(mf_lines http-port file)"
    rm_units http-port      # stopping the unit removes the table (ExecStop)
    rm_files http-port
    if [ "$before" != "$(mf_lines http-port file)" ]; then
        run --root systemctl daemon-reload || true
        if [ -d "$(dirname "$HTTP_NFT")" ] && [ -z "$(ls -A "$(dirname "$HTTP_NFT")")" ]; then run --root rmdir "$(dirname "$HTTP_NFT")" || true; fi
    fi
    rm_pkgs http-port
}

# ================================================================================================================ #
# firewall (dangerous). Nothing to do while ufw is inactive, which is the Ubuntu default.
# ================================================================================================================ #
dash_port() {                                           # the port of the dashboard (--port of the service, else 8765)
    local args port=8765
    args="$(answer_get SERVER_ARGS || true)"
    case "$args" in *--port\ *) port="${args##*--port }"; port="${port%% *}" ;; esac
    printf '%s' "$port"
}
fw_ports() {                                            # the ports of the services that are enabled now
    # the Catalog listens on this machine only (127.0.0.1:8080): the ports are those of its front server (nginx)
    if [ "$PROFILE" = catalog ]; then printf '80/tcp 443/tcp '; else printf '%s/tcp ' "$(dash_port)"; fi
    if [ "$(unit_state is-enabled ssh.service)" = enabled ] || [ "$(unit_state is-enabled ssh.socket)" = enabled ]; then printf '22/tcp '; fi
    if [ "$(unit_state is-enabled gnome-remote-desktop.service)" = enabled ]; then printf '3389/tcp '; fi
}
danger_firewall() { info "DANGER: firewall rules are added (ports opened to every network this machine is on)."; }
check_firewall() {
    local p miss=""
    if ! grep -q '^ENABLED=yes' "$ETC/ufw/ufw.conf" 2> /dev/null; then st installed "ufw is not active: no port to open"; return; fi
    for p in $(fw_ports); do [ -n "$(mf_lines firewall "ufw|$p")" ] || miss="$miss $p"; done
    if [ -z "$miss" ]; then st installed "ufw active; opened by this script: $(fw_ports)"
    else st unknown "ufw is active; its rules cannot be read without root (sudo ufw status). Needed:$miss"; fi
}
apply_firewall() {
    local p
    if ! grep -q '^ENABLED=yes' "$ETC/ufw/ufw.conf" 2> /dev/null; then info "ufw is not active: nothing to do"; return 0; fi
    for p in $(fw_ports); do
        if confirm "    Open $p in ufw?" n; then run --root ufw allow "$p" || return 1; mf_add firewall ufw "$p"; fi
    done
}
remove_firewall() {
    local l
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        info "DANGER: a session that comes in through this port is cut."
        if confirm_danger "    Close ${l##*|} in ufw again?"; then run --root ufw delete allow "${l##*|}" && mf_del "$l" && did "ufw: ${l##*|} closed"
        else kept "ufw rule ${l##*|}"; fi
    done 3<< EOF
$(mf_lines firewall ufw)
EOF
}

# ================================================================================================================ #
# Bluetooth and audio in a remote (RDP) session, which has no local seat
# ================================================================================================================ #
gen_rfkill_rule() { printf '%s\n' 'KERNEL=="rfkill", SUBSYSTEM=="misc", GROUP="plugdev", MODE="0664"'; }
check_rfkill_udev() {                                   # the Machine tab looks at the group of /dev/rfkill
    local rc=0 grp
    grp="$(probe ls -l "$R/dev/rfkill" 2> /dev/null | awk '{ print $4 }' || true)"
    file_cmp "$RFKILL_RULE" "$(gen_rfkill_rule)" || rc=$?
    case "$rc" in
        0) if [ -z "$grp" ] || [ "$grp" = plugdev ]; then st installed "$RFKILL_RULE; /dev/rfkill group: ${grp:-no such device}"
           else st differs "the rule is there but /dev/rfkill still belongs to group $grp (not applied yet)"; fi ;;
        1) st differs "$RFKILL_RULE differs from what this script writes" ;;
        2) st missing "no $RFKILL_RULE; /dev/rfkill group: ${grp:-no such device}" ;;
        *) st unknown "$RFKILL_RULE cannot be read without root" ;;
    esac
}
apply_rfkill_udev() {
    local src; src="$(tmpf rfkill)"; gen_rfkill_rule > "$src"
    case " $(probe id -nG "$ME" 2> /dev/null || true) " in *" plugdev "*) ;; *) info "NOTE: $ME is not in group plugdev: the rule will not help until it is (sudo usermod -aG plugdev $ME)" ;; esac
    info "NOTE: every member of plugdev can then switch Wi-Fi and Bluetooth off; never switch Wi-Fi off from the Settings panel when it carries the access point."
    write_file --root rfkill-udev "$src" "$RFKILL_RULE" 644 || return $?
    run --root udevadm control --reload || return 1
    run --root udevadm trigger --action=change /sys/class/misc/rfkill || return 1
    next "Bluetooth panel: close and reopen the remote session (or: systemctl --user kill -s KILL org.gnome.SettingsDaemon.Rfkill.service)."
}
preview_rfkill_udev() { show_diff "$RFKILL_RULE" "$(gen_rfkill_rule)"; }
remove_rfkill_udev() {
    local before; before="$(mf_lines rfkill-udev file)"
    rm_files rfkill-udev
    if [ -n "$before" ] && [ -z "$(mf_lines rfkill-udev file)" ]; then
        run --root udevadm control --reload || true
        run --root udevadm trigger --action=change /sys/class/misc/rfkill || true
    fi
}

# bluetooth: Ubuntu Server has no Bluetooth service. With BlueZ the section Bluetooth of the Machine tab appears: a
# keyboard, a mouse or a speaker is searched and paired there (bluetoothctl). The sound of a speaker is the step audio.
check_bluetooth() {
    local miss; miss="$(pkgs_missing $PKGS_BLUETOOTH)"
    if [ -n "$miss" ]; then st missing "packages to install: ${miss% }"
    elif [ "$(unit_state is-enabled bluetooth.service)" != enabled ]; then st differs "bluetooth.service is not enabled"
    else st installed "packages $PKGS_BLUETOOTH; bluetooth.service enabled"; fi
}
apply_bluetooth() {
    # shellcheck disable=SC2086
    apt_install bluetooth $PKGS_BLUETOOTH || return 1
    enable_units bluetooth system --now bluetooth.service || return 1
    next "Bluetooth: the section Bluetooth is in the Machine tab now (reload the page): search and pair a keyboard, a mouse, a speaker there. A speaker also needs the step audio (install.sh --optional --only audio)"
}
remove_bluetooth() {
    if has_desktop; then info "a graphical interface was installed since: it needs these packages, they are kept"; return 0; fi
    rm_units bluetooth; rm_pkgs bluetooth
}

# audio: Ubuntu Server has no sound system. Campaign plays its alerts through PipeWire (pw-cat) and lists the outputs
# with WirePlumber (wpctl): with them the section Audio output of the machine of the Machine tab appears, as on a desktop. Without this step
# the alerts are played by the browsers only. A Bluetooth speaker also needs the step bluetooth.
AUDIO_USER_UNITS="pipewire.socket pipewire.service wireplumber.service"
check_audio() {
    local miss; miss="$(pkgs_missing $PKGS_AUDIO)"
    if [ -n "$miss" ]; then st missing "packages to install: ${miss% }"
    elif [ "$(unit_state --user is-active wireplumber.service)" != active ]; then st differs "the packages are there but WirePlumber does not run for $ME"
    elif [ ! -e "$WP_USER_CONF" ]; then st differs "no $WP_USER_CONF: no Bluetooth speaker without a screen session"
    else st installed "packages $PKGS_AUDIO; WirePlumber runs"; fi
}
apply_audio() {
    # shellcheck disable=SC2086
    apt_install audio $PKGS_AUDIO || return 1
    run systemctl --user daemon-reload || true
    # shellcheck disable=SC2086
    enable_units audio user --now $AUDIO_USER_UNITS || info "the sound services of $ME were not started (no user session bus?): they start at the next boot"
    apply_bt_audio_user || return $?                    # nobody sits at a server: without it WirePlumber leaves the Bluetooth speakers
    next "Sound: the section Audio output of the machine is in the Machine tab now (reload the page). For a Bluetooth speaker, the step bluetooth too (install.sh --optional --only bluetooth), then pair it in the Machine tab. For the HDMI output or a USB sound card, the step audio-group too (install.sh --optional --only audio-group), then a reboot"
}
remove_audio() {
    if has_desktop; then info "a graphical interface was installed since: it needs these packages, they are kept"; return 0; fi
    # shellcheck disable=SC2086
    [ -z "$(mf_lines audio pkg)" ] || run systemctl --user stop $AUDIO_USER_UNITS || true   # the packages enable them themselves
    rm_units audio; rm_pkgs audio
}

gen_wp_user() { printf 'wireplumber.profiles = {\n  main = {\n    monitor.bluez.seat-monitoring = disabled\n  }\n}\n'; }
check_bt_audio_user() {                                 # the Machine tab only looks whether the file exists
    if [ ! -e "$WP_USER_CONF" ]; then st missing "no $WP_USER_CONF"
    elif grep -Eq 'monitor\.bluez\.seat-monitoring *= *disabled' "$WP_USER_CONF"; then st installed "$WP_USER_CONF"
    else st differs "$WP_USER_CONF does not disable monitor.bluez.seat-monitoring"; fi
}
apply_bt_audio_user() {
    local src; src="$(tmpf wp_user)"; gen_wp_user > "$src"
    if [ -e "$WP_USER_CONF" ] && grep -Eq 'monitor\.bluez\.seat-monitoring *= *disabled' "$WP_USER_CONF"; then info "$WP_USER_CONF already has the setting: not rewritten"; return 0; fi
    write_file bt-audio-user "$src" "$WP_USER_CONF" 644 || return $?
    run systemctl --user restart wireplumber || info "wireplumber was not restarted (no user session bus?): it reads the file at its next start"
}
remove_bt_audio_user() { rm_files bt-audio-user; }

# The login screen runs its own PipeWire / WirePlumber and takes the Bluetooth audio (and the sound card) before the
# user's remote session can. Its configuration folder belongs to the greeter user and cannot be read without root.
greeter_user() { if probe getent passwd gdm-greeter > /dev/null 2>&1; then echo gdm-greeter; else echo gdm; fi; }
greeter_conf() { printf '%s/wireplumber/wireplumber.conf.d/51-no-bluez.conf' "$R$(answer_get GREETER_CONFIG || echo /var/lib/gdm3/seat0/config)"; }
gen_wp_greeter() { printf 'wireplumber.profiles = {\n  main = {\n    monitor.bluez = disabled\n    monitor.bluez-midi = disabled\n    monitor.alsa = disabled\n  }\n}\n'; }
check_audio_greeter() {
    local cur rc=0 f; f="$(greeter_conf)"
    cur="$(read_file "$f")" || rc=$?
    case "$rc" in
        2) st unknown "$f cannot be read without root (--check --sudo reads it)" ;;
        1) st missing "no $f" ;;
        *) if ! printf '%s\n' "$cur" | grep -Eq 'monitor\.bluez *= *disabled'; then st differs "$f does not disable monitor.bluez"
           elif ! printf '%s\n' "$cur" | grep -Eq 'monitor\.alsa *= *disabled'; then
               st differs "$f leaves the sound card to the login screen (no monitor.alsa = disabled): jack / HDMI stay unusable in a remote session"
           else st installed "$f"; fi ;;
    esac
}
apply_audio_greeter() {
    local src f g d
    g="$(greeter_user)"
    ask_value GREETER_CONFIG "Configuration folder of the login screen (its XDG_CONFIG_HOME)" "/var/lib/gdm3/seat0/config"
    f="$(greeter_conf)"; d="$(dirname "$f")"
    case "$(path_state "$R$VALUE")" in
        no) info "no folder $R$VALUE: is GDM the login manager of this machine?"; return 1 ;;
        unknown) if [ "$SUDO_READ" = 1 ] && ! sudo_probe test -d "$R$VALUE"; then info "no folder $R$VALUE: is GDM the login manager of this machine?"; return 1; fi ;;
    esac
    src="$(tmpf wp_greeter)"; gen_wp_greeter > "$src"
    if [ "$(path_state "$d")" = no ] || { [ "$(path_state "$d")" = unknown ] && ! { [ "$SUDO_READ" = 1 ] && sudo_probe test -d "$d"; }; }; then
        run --root install -d -o "$g" -g nogroup -m 700 "$(dirname "$d")" "$d" || return 1
    fi
    write_file --root --owner "$g:nogroup" audio-greeter "$src" "$f" 600 || return $?
    run --root systemctl --user -M "$g@" restart wireplumber || info "the greeter's wireplumber was not restarted: the file is read at the next boot"
    next "Audio: restart the user's WirePlumber (systemctl --user restart wireplumber) and reconnect the Bluetooth speaker; the login screen itself has no sound any more."
}
remove_audio_greeter() { rm_files audio-greeter; }

# The user in a group (group_check / group_apply / group_remove STEP GROUP [WHY]): usermod -aG, recorded in the
# manifest; removed again (gpasswd -d) only when this script added it. A new group applies from the next login.
group_check() {
    case " $(probe id -nG "$ME" 2> /dev/null || true) " in *" $2 "*) st installed "$ME is in group $2" ;; *) st missing "$ME is not in group $2" ;; esac
}
group_apply() {
    case " $(probe id -nG "$ME" 2> /dev/null || true) " in *" $2 "*) info "$ME is already in group $2"; return 0 ;; esac
    run --root usermod -aG "$2" "$ME" || return 1
    mf_add "$1" group "$ME" "$2"
    next "Group $2: reboot the machine (not during a night) for the new group to apply$3."
}
group_remove() {
    local l u
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        u="${l#*|group|}"; u="${u%%|*}"
        if confirm "    Remove $u from group $2?" n; then run --root gpasswd -d "$u" "$2" && mf_del "$l" && did "$u removed from group $2"
        else kept "$u in group $2"; fi
    done 3<< EOF
$(mf_lines "$1" group)
EOF
}

check_audio_group() { group_check audio-group audio; }   # same criterion as the Machine tab
apply_audio_group() { group_apply audio-group audio " to the remote session"; }
remove_audio_group() { group_remove audio-group audio; }

# video-group: /dev/video* belong to group video; without it only the user of the desktop session in front of the
# machine may open them (logind), never the service of the dashboard after a boot nobody logged in to
check_video_group() { group_check video-group video; }
apply_video_group() { group_apply video-group video " to the service of the dashboard (V4L2 webcams)"; }
remove_video_group() { group_remove video-group video; }

# ================================================================================================================ #
# indexer-off: what the Machine tab does with its "indexer" switch (it can use a full core and writes a lot)
# ================================================================================================================ #
check_indexer_off() {
    local s; s="$(unit_state --user is-enabled localsearch-3.service)"
    case "$s" in masked) st installed "localsearch-3: masked" ;;
                 ""|not-found) st installed "no localsearch-3 unit on this system: nothing to disable" ;;
                 *) st missing "localsearch-3: $s" ;; esac
}
apply_indexer_off() {
    local src was
    was="$(unit_state --user is-enabled localsearch-3.service)"
    # shellcheck disable=SC2086
    run systemctl --user stop $IDX_UNITS || true
    # shellcheck disable=SC2086
    run systemctl --user mask $IDX_UNITS || return 1
    [ "$was" = masked ] || mf_add indexer-off mask-user "$IDX_UNITS"
    src="$(tmpf autostart)"; printf '[Desktop Entry]\nHidden=true\n' > "$src"
    write_file indexer-off "$src" "$IDX_AUTOSTART" 644 || return $?
}
remove_indexer_off() {
    local l
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        # shellcheck disable=SC2086
        if confirm "    Enable the file indexer again (unmask ${l##*|})?" n; then run systemctl --user unmask ${l##*|} && mf_del "$l" && did "file indexer unmasked"
        else kept "file indexer masked"; fi
    done 3<< EOF
$(mf_lines indexer-off mask-user)
EOF
    rm_files indexer-off
}

# ================================================================================================================ #
# Generic removals, used by uninstall.sh through the remove_<id> functions. Each one asks first (default: keep).
# ================================================================================================================ #
did()  { DONE_LIST="$DONE_LIST$1
"; }
kept() { info "kept: $1"; KEPT_LIST="$KEPT_LIST$1
"; }
rm_files() {                                            # rm_files STEP [danger]
    local l s k dest bak root rootopt ok
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        IFS='|' read -r s k dest bak root << EOF
$l
EOF
        rootopt=""; [ "$root" != 1 ] || rootopt=--root
        if [ "$bak" = "-" ]; then
            ok=0
            if [ "${2:-}" = danger ]; then confirm_danger "    Remove $dest (created by install.sh)?" && ok=1
            else confirm "    Remove $dest (created by install.sh)?" n && ok=1; fi
            if [ "$ok" = 1 ]; then run $rootopt rm -f "$dest" && mf_del "$l" && did "removed $dest"; else kept "$dest"; fi
        else
            ok=0
            if [ "${2:-}" = danger ]; then confirm_danger "    Put $dest back as it was before the installation (from $bak, which is kept)?" && ok=1
            else confirm "    Put $dest back as it was before the installation (from $bak, which is kept)?" n && ok=1; fi
            if [ "$ok" = 1 ]; then run $rootopt cp -p "$bak" "$dest" && mf_del "$l" && did "restored $dest"; else kept "$dest"; fi
        fi
    done 3<< EOF
$(mf_lines "$1" file)
EOF
}
rm_units() {                                            # rm_units STEP : units enabled by install.sh
    local l s k scope units reload=0
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        IFS='|' read -r s k scope units << EOF
$l
EOF
        if confirm "    Disable and stop $units ($scope service enabled by install.sh)?" n; then
            # shellcheck disable=SC2086
            if [ "$scope" = user ]; then run systemctl --user disable --now $units && mf_del "$l" && did "disabled $units" && reload=1
            else run --root systemctl disable --now $units && mf_del "$l" && did "disabled $units"; fi
        else kept "$units enabled"; fi
    done 3<< EOF
$(mf_lines "$1" unit-enable)
EOF
    RELOAD_USER="$reload"
}
rm_pkgs() {                                             # rm_pkgs STEP : packages that were missing before install.sh
    local l list=""
    while IFS= read -r l; do [ -z "$l" ] || list="$list ${l##*|}"; done << EOF
$(mf_lines "$1" pkg)
EOF
    [ -n "$list" ] || return 0
    info "packages installed by install.sh for this step:$list (other software may have come to rely on them since)"
    # shellcheck disable=SC2086
    if confirm "    Remove these packages (apt-get remove; their configuration files stay)?" n; then
        run --root apt-get remove -y $list || return 1
        for l in $list; do mf_del "$1|pkg|$l"; done
        did "removed packages:$list"
    else kept "packages:$list"; fi
}
rm_builds() {                                           # rm_builds STEP : a binary or a build folder made by install.sh
    local l p
    while IFS= read -r l <&3; do
        [ -n "$l" ] || continue
        p="${l##*|}"
        case "$p" in */build|*/basler_acquire|*/basler_meteor_night|*/fastpix.so) ;; *) warn "unexpected build path in the manifest, left alone: $p"; continue ;; esac
        if [ ! -e "$p" ]; then mf_del "$l"; continue; fi
        if confirm "    Delete the build $p (the sources stay)?" n; then run rm -rf "$p" && mf_del "$l" && did "removed $p"; else kept "$p"; fi
    done 3<< EOF
$(mf_lines "$1" build)
EOF
}

# ---------------------------------------------------------------------------------------------------------------- #
# The table, for the two drivers
# ---------------------------------------------------------------------------------------------------------------- #
step_ids() { printf '%s\n' "$STEPS" | sed -n 's/^\([a-z][a-z0-9-]*\)|.*/\1/p'; }
step_field() {                                          # step_field ID N (2 title, 3 campaign, 4 catalog, 5 root, 6 danger)
    printf '%s\n' "$STEPS" | awk -F'|' -v id="$1" -v n="$2" '$1 == id { print $n }'
}
step_req() { if [ "$PROFILE" = campaign ]; then step_field "$1" 3; else step_field "$1" 4; fi; }   # req | rec | opt | -
# req: MeteorLink does not run without it. rec: proposed with yes as the default answer, MeteorLink adapts when it is
# not there (no detection without FMDT...). opt: proposed with no, unless its wanted_<id> says it is of use here.
step_fn() { printf '%s_%s' "$1" "$2" | tr - _; }        # step_fn check fmdt-src -> check_fmdt_src
refuse_root() {
    [ "$(id -u)" != 0 ] || die "run this script as the normal user of the machine, not as root and not with sudo: it calls sudo itself, on precise commands that it prints first"
}
