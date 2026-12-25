#!/usr/bin/env bash
# Remove what install.sh put in place, and nothing else. See install/README.md.
#   install/uninstall.sh --list        change nothing: show what install.sh recorded (the manifest)
#   install/uninstall.sh               for each recorded thing, ask before removing it (default answer: keep)
#   install/uninstall.sh --only id1,id2    these steps only
#   install/uninstall.sh --dry-run     print the commands, run none
#   install/uninstall.sh --purge-data  afterwards, also offer to delete MeteorLink's own data, one item at a time
#                                (the word yes is wanted for each). Without this option no data is ever touched.
# Only the manifest (~/.local/state/meteorlink/install-manifest) is followed: something that was already there
# before install.sh ran (installed by hand, or skipped as "already installed") is not in it and is left alone.
# A file that install.sh replaced is put back from the backup made at that time; a file it created is deleted.
# The recorded nights on the data disks are never touched, with or without --purge-data.
# Run it as the normal user, never as root: it calls sudo itself on precise commands, each printed before it runs.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"   # the folder of MeteorLink
MODE=uninstall; DRY=0; YES=0; SUDO_READ=0; PROFILE=campaign; ONLY=""; LIST=0; PURGE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --list) LIST=1 ;;
        --dry-run|-n) DRY=1 ;;
        --purge-data) PURGE=1 ;;
        --only) ONLY="${2:-}"; shift ;;
        --only=*) ONLY="${1#*=}" ;;
        -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1 (see --help; there is no --yes: every removal is asked)" >&2; exit 2 ;;
    esac
    shift
done
# shellcheck source=install/steps.sh
. "$HERE/install/steps.sh"
refuse_root
DONE_LIST=""; KEPT_LIST=""; RELOAD_USER=0

NIGHT_UNIT="$HOME/.config/systemd/user/meteorlink-night@.service"     # written by Campaign, not by install.sh
SCHED_UNIT="$HOME/.config/systemd/user/meteorlink-schedule@.service"   # written by Campaign too
OLD_NIGHT_UNIT="$HOME/.config/systemd/user/meteorlink-night.service"  # the one runner of before
if [ ! -e "$NIGHT_UNIT" ] && [ -e "$OLD_NIGHT_UNIT" ]; then NIGHT_UNIT="$OLD_NIGHT_UNIT"; fi
if [ ! -s "$MANIFEST" ]; then
    say "nothing recorded in $MANIFEST: install.sh put nothing in place here"
    [ "$PURGE" = 1 ] || [ -e "$NIGHT_UNIT" ] || [ -e "$SCHED_UNIT" ] || exit 0
else
    say "Recorded by install.sh ($MANIFEST):"
    sed 's/^/    /' "$MANIFEST"
fi
if [ "$LIST" = 1 ]; then exit 0; fi
[ "$DRY" = 0 ] || say "DRY RUN: the commands are printed (\$ as the user, # with sudo), none of them is run"
say ""

# last installed, first removed
REV=""
for id in $(step_ids); do REV="$id $REV"; done
for id in $REV; do
    if [ -n "$ONLY" ]; then case ",$ONLY," in *",$id,"*) ;; *) continue ;; esac; fi
    [ -n "$(mf_lines "$id")" ] || continue
    say "[$id] $(step_field "$id" 2)"
    "$(step_fn remove "$id")" || warn "$id: a removal failed, its entry stays in the manifest"
    say ""
done

# the unit of the schedulers of the nights: written by Campaign when a schedule starts (one instance per camera)
# (before the night runner: a scheduler that lives would write the unit of the nights again)
if [ -e "$SCHED_UNIT" ] && [ -z "$ONLY" ]; then
    say "[schedule-unit] the schedulers of the nights of Campaign ($SCHED_UNIT)"
    INSTANCES="$(systemctl --user list-units --all --plain --no-legend 'meteorlink-schedule@*.service' 2> /dev/null | awk '{ print $1 }')
$(ls "$HOME/.config/systemd/user/default.target.wants" 2> /dev/null | grep '^meteorlink-schedule@' || true)"
    if confirm "    Stop the schedules and remove $SCHED_UNIT? (a night being recorded goes on)" y; then
        for u in $(printf '%s\n' $INSTANCES | sort -u); do run systemctl --user disable --now "$u" || true; done
        run rm -f "$SCHED_UNIT" && did "removed $SCHED_UNIT"
        run systemctl --user daemon-reload || true
    else kept "$SCHED_UNIT"; fi
    say ""
fi

# the unit of the night runner: Campaign writes it at each start of a night (not install.sh, so not in the manifest)
if [ -e "$NIGHT_UNIT" ] && [ -z "$ONLY" ]; then
    say "[night-unit] the night runner of Campaign ($NIGHT_UNIT)"
    # one instance per camera (meteorlink-night@<runner>.service), and the unit of before
    INSTANCES="$(systemctl --user list-units --all --plain --no-legend 'meteorlink-night@*.service' 2> /dev/null | awk '{ print $1 }')
$(ls "$HOME/.config/systemd/user/default.target.wants" 2> /dev/null | grep '^meteorlink-night@' || true)"
    NIGHT_BUSY=0
    for u in meteorlink-night.service $INSTANCES; do
        case "$(unit_state --user is-active "$u")" in active|activating|reloading|deactivating) NIGHT_BUSY=1 ;; esac
    done
    if [ "$NIGHT_BUSY" = 1 ]; then
        warn "a night is being recorded: its unit stays (stop the nights from Campaign first, then run this again)"; kept "$NIGHT_UNIT"
    elif confirm "    Remove $NIGHT_UNIT?" y; then
        for u in $(printf '%s\n' $INSTANCES | sort -u); do run systemctl --user disable "$u" || true; done
        [ -e "$OLD_NIGHT_UNIT" ] && { run systemctl --user disable meteorlink-night.service || true; run rm -f "$OLD_NIGHT_UNIT"; }
        run rm -f "$NIGHT_UNIT" && did "removed $NIGHT_UNIT"; RELOAD_USER=1
    else kept "$NIGHT_UNIT"; fi
    if [ "$RELOAD_USER" = 1 ]; then run systemctl --user daemon-reload || true; fi
    say ""
fi

if [ "$PURGE" = 1 ]; then
    say "MeteorLink's own data (--purge-data). The nights on the data disks are not in this list and are never touched."
    purge() {                                           # purge PATH "what it is"
        [ -e "$1" ] || return 0
        info "$1: $2 ($(du -sh "$1" 2> /dev/null | awk '{ print $1 }'))"
        if confirm_danger "    Delete $1 for good?"; then run rm -rf "$1" && did "deleted $1"; else kept "$1"; fi
    }
    purge "$STATE_DIR/clip_cache" "clips converted for the browser, rebuilt on demand"
    purge "$SHARE_DIR" "the FMDT per-frame logs of the nights (the trajectories of Replay come from them)"
    purge "$STATE_DIR/demo" "analysis of the demo videos by versions before the camera drivers"
    if [ -s "$MANIFEST" ]; then
        info "$STATE_DIR is kept: the manifest still lists things that were not removed"
    else
        purge "$STATE_DIR" "everything else MeteorLink keeps: the copies of the GROUND TRUTH of every night, the plan and state of the last night (night/), this manifest"
    fi
    say ""
fi

say "Summary"
[ -z "$DONE_LIST" ] || { say "  removed:"; printf '%s' "$DONE_LIST" | sed 's/^/    /'; }
[ -z "$KEPT_LIST" ] || { say "  kept:"; printf '%s' "$KEPT_LIST" | sed 's/^/    /'; }
[ -n "$DONE_LIST$KEPT_LIST" ] || say "  nothing to do"
if [ -s "$MANIFEST" ]; then say "Still recorded as installed: see install/uninstall.sh --list"; fi
say "Never touched by this script: the nights and their ground_truth.json on the data disks, the Pylon SDK, the backups *.meteorlink-bak-*."
