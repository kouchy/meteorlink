#!/usr/bin/env bash
# Deploy this copy of MeteorLink Campaign to the field machine and restart it, with the checks done by hand until now.
#   ./deploy.sh                 copy the files, restart the dashboard, check that it answers
#   ./deploy.sh -n              dry run: only list what would be copied, nothing is changed on the machine
#   ./deploy.sh --force         also when an acquisition is running (restarting the dashboard never stops a night)
# The machine, its folder and the address of the dashboard can be given in the environment, or in deploy.local next
# to this script (not in git: one VAR=value per line):
#   HOST=meteorlink.local  DEST=workspace/meteorlink  URL=http://10.42.0.1:8765  ./deploy.sh
# What is copied is the working tree as it is now (not a commit): the branch and its state are shown first.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
[ -f "$(dirname "$0")/deploy.local" ] && . "$(dirname "$0")/deploy.local"
HOST="${HOST:-meteorlink.local}"   # the name install.sh proposes for the machine
DEST="${DEST:-workspace/meteorlink}"
URL="${URL:-http://10.42.0.1:8765}"
DRY=0; FORCE=0
for a in "$@"; do
    case "$a" in
        -n|--dry-run) DRY=1 ;;
        --force) FORCE=1 ;;
        -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $a (see --help)" >&2; exit 2 ;;
    esac
done
say() { printf '%s\n' "$*"; }
die() { printf '(EE) %s\n' "$*" >&2; exit 1; }

# 1. what is about to be sent
if git -C "$HERE" rev-parse --git-dir > /dev/null 2>&1; then
    say "branch $(git -C "$HERE" rev-parse --abbrev-ref HEAD) @ $(git -C "$HERE" rev-parse --short HEAD)"
    CHANGED="$(git -C "$HERE" status --short | wc -l | tr -d ' ')"
    [ "$CHANGED" -gt 0 ] && say "(WW) $CHANGED file(s) changed since that commit: they are sent as they are"
fi
python3 -m compileall -q "$HERE/campaign.py" "$HERE/segz.py" "$HERE/meteorlink" > /dev/null || die "a Python file does not compile: nothing sent"
[ -f "$HERE/static/index.html" ] && [ -d "$HERE/static/ui" ] && [ -f "$HERE/static/app/main.js" ] || die "static/index.html, static/ui or static/app/main.js is missing: nothing sent"

# 2. the machine answers, and no acquisition is running (unless --force)
ssh -o ConnectTimeout=8 -o BatchMode=yes "$HOST" true 2> /dev/null || die "$HOST cannot be reached by ssh: nothing sent"
# the service of a machine installed before server.py became campaign.py still runs server.py, which the copy does not
# remove (it would start the old file with the new package): its unit is updated after the copy, once, when it is the
# unit of this repository as start_dashboard.sh installed it; any other unit is left to the person who deploys.
OLD_UNIT=0
UNIT_LINE="$(ssh "$HOST" 'grep -sh "^ExecStart=" ~/.config/systemd/user/meteorlink-campaign.service ~/.config/systemd/user/meteor-dashboard.service | head -1' 2> /dev/null)"
case "$UNIT_LINE" in
    *server.py*)
        [ "$UNIT_LINE" = "ExecStart=/usr/bin/python3 %h/workspace/meteorlink/server.py" ] && [ "$DEST" = workspace/meteorlink ] || die "the service of $HOST runs server.py with its own
     arguments ($UNIT_LINE): nothing sent. Write campaign.py serve in its unit by hand (or the step dashboard-service of
     install/install.sh), then deploy again"
        OLD_UNIT=1; say "the service of $HOST runs server.py: after the copy, its unit runs campaign.py serve and server.py goes" ;;
esac
# a night: its runner (nightrun.py, any camera), or an acquisition program started by hand
RUNNING="$(ssh "$HOST" "pgrep -c -f '[n]ightrun.py run|[b]asler_meteor'" 2> /dev/null)"; RUNNING="${RUNNING:-0}"
if [ "$RUNNING" -gt 0 ]; then
    [ "$FORCE" -eq 1 ] || die "a night is running on $HOST ($RUNNING process of the night runner or basler_meteor): deploy after the night, or pass --force"
    say "(WW) an acquisition is running on $HOST: the dashboard is restarted, the night goes on"
fi

# 3. copy (no file of the machine is deleted: its own state lives outside this folder)
# the programs built from drivers/ are built on the machine (install.sh, step basler-build), never sent from here
RS=(rsync -a --itemize-changes --exclude __pycache__ --exclude '*.pyc' --exclude .git --exclude dev/regress/res
    --exclude /drivers/basler/basler_meteor_night --exclude /drivers/basler/bin2binz)
[ "$DRY" -eq 1 ] && RS+=(-n)
"${RS[@]}" "$HERE/" "$HOST:$DEST/" || die "the copy failed: the dashboard was not restarted"
if [ "$DRY" -eq 1 ]; then say "dry run: nothing changed on $HOST"; exit 0; fi
if [ "$OLD_UNIT" -eq 1 ]; then
    ssh "$HOST" "~/$DEST/scripts/start_dashboard.sh install > /dev/null && rm -f ~/$DEST/server.py" \
        || die "the unit of the service was not updated: see 'ssh $HOST ~/$DEST/scripts/start_dashboard.sh status'"
fi

# the acquisition program of the Basler driver: built there, and again when its sources changed
ssh "$HOST" "b=~/$DEST/drivers/basler/basler_meteor_night; [ -x \$b ] && [ ! \$b -ot \${b%/*}/basler_meteor_night.cpp ] && [ ! \$b -ot \${b%/*}/segz.hpp ]" \
    || say "(WW) drivers/basler/basler_meteor_night is missing or older than its sources on $HOST: no night can start before it is built (on $HOST: ~/$DEST/install/install.sh --profile campaign --only basler-build)"

# 4. restart, then check that the new page and its components are served
ssh "$HOST" "~/$DEST/scripts/start_dashboard.sh" || die "the dashboard did not restart: see 'ssh $HOST ~/$DEST/scripts/start_dashboard.sh status'"
OK=1
for path in / /app/main.js /ui/tokens.css /ui/icons.js /api/status; do
    code=""
    for try in 1 2 3 4 5; do
        code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$URL$path")"
        [ "$code" = 200 ] && break
        sleep 1
    done
    say "  $code  $URL$path"
    [ "$code" = 200 ] || OK=0
done
[ "$OK" -eq 1 ] || die "the dashboard does not answer as expected at $URL (from another network, give URL=...)"
say "deployed: reload the page in the browser ($URL/)"
