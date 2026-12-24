#!/usr/bin/env bash
# Install MeteorLink and the observing chain around it on Ubuntu 26.04, step by step. See install/README.md.
#   install/install.sh --check [--profile P]  change NOTHING: table of the steps and their state (exit code 1 when a
#                                        required step is missing or differs). Read-only, no sudo.
#   install/install.sh [--profile P]    interactive: for each step its state, then install / reinstall / skip
#   install/install.sh --yes --profile P no question: every answer is the default one, which is the safe one
#                                        (install what is required or recommended and missing, keep whatever exists)
# Options:
#   --profile campaign|catalog   campaign: the machine with the camera(s). Required: the base packages, linger and the
#                               MeteorLink service. Everything else is recommended or optional (FMDT, the Basler driver,
#                               GPS + chrony, Wi-Fi access point, remote desktop...): Campaign adapts to what is there;
#                               catalog: a server that only browses recorded nights (MeteorLink alone)
#   --only id1,id2              these steps only (ids: first column of --check)
#   --optional                  with --yes: also install the optional steps that are missing
#   --dry-run                   print every command that would be run, run none of them
#   --sudo                      with --check: allow sudo, for READING the few files a user cannot read
#   --fmdt-repo URL             where to clone FMDT from (also FMDT_REPO; branch: FMDT_REF). Default:
#                               https://github.com/alsoc/fmdt.git (branch develop)
# Environment: METEORLINK_WORKSPACE (folder that receives fmdt/, default: the parent of this folder),
#   PYLON_ROOT (default /opt/pylon), METEORLINK_<KEY> to answer a question in advance (install/README.md lists them),
#   METEORLINK_ROOT (tests only: prefix of every system path).
# Exit code: 0 = done; 1 = a step failed (or, with --check, a required step is missing or differs); 2 = refused
#   (bad option, run as root); 3 = nothing failed but a required step is still not installed (skipped, kept, by hand).
# Run it as the normal user, never as root: it calls sudo itself on precise commands, each printed before it runs.
# Dangerous steps (NetworkManager in charge of the network, name of the machine, Wi-Fi access point, roles of the network interfaces, firewall, time sources) are never run by --yes: they ask, and want the word yes.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"   # the folder of MeteorLink
MODE=install; DRY=0; YES=0; SUDO_READ=0; PROFILE=""; ONLY=""; OPTIONAL=0; WANT_SUDO=0
while [ $# -gt 0 ]; do
    case "$1" in
        --check) MODE=check ;;
        --yes|-y) YES=1 ;;
        --dry-run|-n) DRY=1 ;;
        --optional) OPTIONAL=1 ;;
        --sudo) WANT_SUDO=1 ;;
        --profile) PROFILE="${2:-}"; shift ;;
        --profile=*) PROFILE="${1#*=}" ;;
        --only) ONLY="${2:-}"; shift ;;
        --only=*) ONLY="${1#*=}" ;;
        --fmdt-repo) FMDT_REPO="${2:-}"; shift ;;
        --fmdt-repo=*) FMDT_REPO="${1#*=}" ;;
        -h|--help) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
    esac
    shift
done
# shellcheck source=install/steps.sh
. "$HERE/install/steps.sh"
refuse_root

# --- profile ------------------------------------------------------------------------------------------------------
if [ -z "$PROFILE" ]; then PROFILE="$(answer_get PROFILE || true)"; fi
if [ -z "$PROFILE" ]; then
    if [ "$MODE" = check ]; then PROFILE=campaign; say "no --profile given: checking the profile 'campaign' (--profile catalog for a server that only browses recorded nights)"
    elif [ "$YES" = 1 ]; then die "--yes needs --profile campaign or --profile catalog"
    else
        say "Profiles: campaign = the machine with the camera(s) (drivers, GPS, access point...); catalog = a server that only browses recorded nights"
        printf 'Profile [campaign]: '; IFS= read -r PROFILE || PROFILE=""; PROFILE="${PROFILE:-campaign}"
    fi
fi
case "$PROFILE" in campaign|catalog) ;; *) die "unknown profile '$PROFILE' (campaign or catalog)" ;; esac
if [ "$MODE" = check ]; then SUDO_READ="$WANT_SUDO"; elif [ "$DRY" = 0 ]; then SUDO_READ=1; fi
[ "$MODE" = check ] || init_tmp
[ "$MODE" = check ] || answer_set PROFILE "$PROFILE"

# --- steps of this run ------------------------------------------------------------------------------------------------
SELECTED=""
for id in $(step_ids); do
    if [ -n "$ONLY" ]; then case ",$ONLY," in *",$id,"*) SELECTED="$SELECTED $id" ;; esac
    elif [ "$(step_req "$id")" != "-" ]; then
        if [ "$(type -t "$(step_fn offered "$id")")" = function ] && ! "$(step_fn offered "$id")"; then continue; fi
        SELECTED="$SELECTED $id"
    fi
done
if [ -n "$ONLY" ]; then
    for id in $(printf '%s' "$ONLY" | tr ',' ' '); do
        [ -n "$(step_field "$id" 2)" ] || die "unknown step '$id' (ids: $(step_ids | tr '\n' ' '))"
        [ "$(step_req "$id")" != "-" ] || warn "the step '$id' is not part of the profile '$PROFILE': proposed as optional"
    done
fi
req_word() { case "$(step_req "$1")" in req) echo required ;; rec) echo recommended ;; *) echo optional ;; esac; }

os="$(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' "$ETC/os-release" 2> /dev/null || true)"
say "MeteorLink install: profile $PROFILE, user $ME, system ${os:-unknown}, dashboard in $HERE"
case "$os" in "Ubuntu 26.04"*) ;; *) warn "written for Ubuntu 26.04: on '${os:-an unknown system}' package and unit names may differ" ;; esac

# --- --check: a table, nothing else ---------------------------------------------------------------------------------
if [ "$MODE" = check ]; then
    bad=0; unknown=0; rec=0
    printf '%-18s %-11s %-10s %s\n' STEP NEEDED STATE DETAIL
    for id in $SELECTED; do
        ST=unknown; DETAIL=""
        "$(step_fn check "$id")"
        printf '%-18s %-11s %-10s %s\n' "$id" "$(req_word "$id")" "$ST" "$DETAIL"
        if [ "$(step_req "$id")" = rec ]; then case "$ST" in missing|differs) rec=$((rec + 1)) ;; esac; fi
        if [ "$(step_req "$id")" = req ]; then
            case "$ST" in missing|differs) bad=$((bad + 1)) ;; unknown) unknown=$((unknown + 1)) ;; esac
        fi
    done
    say ""
    [ "$unknown" = 0 ] || say "$unknown required step(s) cannot be checked without root: install/install.sh --check --sudo reads those files with sudo (still read-only)"
    [ "$rec" = 0 ] || say "$rec recommended step(s) missing or different: MeteorLink runs without them and says what it then leaves out"
    if [ "$bad" = 0 ]; then say "every required step that could be checked is installed"; exit 0; fi
    say "$bad required step(s) missing or different: install/install.sh --profile $PROFILE (interactive; nothing is replaced without a confirmation)"
    exit 1
fi

# --- install --------------------------------------------------------------------------------------------------------
[ "$DRY" = 0 ] || say "DRY RUN: the commands are printed (\$ as the user, # with sudo), none of them is run, nothing is written"
rootsteps=""
for id in $SELECTED; do [ "$(step_field "$id" 5)" != root ] || rootsteps="$rootsteps $id"; done
if [ -n "$rootsteps" ]; then
    say "sudo will ask for your password for these steps (to read the files a user cannot read, then for the changes you"
    say "confirm; each sudo command is printed before it runs):$rootsteps"
fi
say ""
DONE=""; SKIPPED=""; FAILED=""; MANUAL=""; LEFT=""; RECLEFT=""
left() { case "$req" in req) add LEFT "$id" ;; rec) add RECLEFT "$id" ;; esac; }   # a step that is still not installed
add() { eval "$1=\"\${$1}$2
\""; }

for id in $SELECTED; do
    title="$(step_field "$id" 2)"; req="$(step_req "$id")"; danger="$(step_field "$id" 6)"
    ST=unknown; DETAIL=""
    "$(step_fn check "$id")"
    say "[$id] $title ($(req_word "$id")$([ -z "$danger" ] || echo ', dangerous'))"
    info "$ST: $DETAIL"
    go=0; def=n
    if [ "$req" = req ] || [ "$req" = rec ] || [ "$OPTIONAL" = 1 ]; then def=y
    elif [ "$(type -t "$(step_fn wanted "$id")")" = function ] && "$(step_fn wanted "$id")"; then def=y; fi
    case "$ST" in
        installed)
            if [ "$(type -t "$(step_fn installed "$id")")" = function ]; then
                rc=0; "$(step_fn installed "$id")" || rc=$?
                case "$rc" in 0) add DONE "$id (updated)" ;; 10) add SKIPPED "$id: already installed, kept" ;; *) add FAILED "$id" ;; esac
                say ""; continue
            fi
            q="    Already installed. Install it again?"; def=n ;;
        differs) if [ "$(type -t "$(step_fn preview "$id")")" = function ]; then "$(step_fn preview "$id")"; fi
                 q="    Installed, but not as this script would do it. Reconfigure it (a file is replaced only after a second confirmation, with a backup)?"; def=n ;;
        missing) q="    Install it?" ;;
        *) q="    Its state cannot be told here. Run the step (it checks again with sudo and asks before replacing a file)?" ;;
    esac
    if [ -n "$danger" ]; then
        if [ "$ST" = installed ]; then confirm "$q" n && "$(step_fn danger "$id")" && confirm_danger "   " && go=1
        else "$(step_fn danger "$id")"; confirm_danger "$q" && go=1; fi
    else
        confirm "$q" "$def" && go=1
    fi
    if [ "$go" = 0 ]; then
        case "$ST" in installed) add SKIPPED "$id: already installed" ;; differs) add SKIPPED "$id: kept as it is ($DETAIL)" ;; *) add SKIPPED "$id: not installed" ;; esac
        [ "$ST" = installed ] || left
        say ""; continue
    fi
    rc=0; "$(step_fn apply "$id")" || rc=$?
    case "$rc" in
        0)  if [ "$DRY" = 1 ]; then add DONE "$id (dry run: nothing changed)"
            else
                "$(step_fn check "$id")"
                if [ "$ST" = installed ]; then add DONE "$id"; else add DONE "$id, but its state is now '$ST': $DETAIL"; left; fi
            fi ;;
        10) add SKIPPED "$id: what exists was kept"; [ "$ST" = installed ] || left ;;
        11) add MANUAL "$id"; left ;;
        *)  info "FAILED (exit code $rc)"; add FAILED "$id"; left ;;
    esac
    say ""
done

# --- summary --------------------------------------------------------------------------------------------------------
list() { [ -z "$2" ] || { say "$1"; printf '%s' "$2" | sed 's/^/    /'; }; }
say "Summary"
list "  done:" "$DONE"
list "  skipped:" "$SKIPPED"
list "  to do by hand (see the step above):" "$MANUAL"
list "  FAILED:" "$FAILED"
list "  required steps that are still not installed:" "$LEFT"
list "  recommended steps that are not installed (MeteorLink runs without them, and says what it leaves out):" "$RECLEFT"
list "What to do next:" "$NEXT"
[ "$DRY" = 1 ] || [ ! -f "$MANIFEST" ] || say "What was put in place is recorded in $MANIFEST (read by install/uninstall.sh)."
say "Check at any time, without changing anything: install/install.sh --check --profile $PROFILE"
if [ -n "$FAILED" ]; then exit 1; fi
if [ -n "$LEFT" ]; then exit 3; fi
exit 0
