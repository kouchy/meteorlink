#!/usr/bin/env bash
# Deploy this copy of the dashboard to the observing machine and restart it, with the checks done by hand until now.
#   ./deploy.sh                 copy the files, restart the dashboard, check that it answers
#   ./deploy.sh -n              dry run: only list what would be copied, nothing is changed on the machine
#   ./deploy.sh --force         also when an acquisition is running (restarting the dashboard never stops a night)
# The machine, its folder and the address of the dashboard can be given in the environment:
#   HOST=meteor  DEST=workspace/meteorlink  URL=http://10.42.0.1:8765  ./deploy.sh
# What is copied is the working tree as it is now (not a commit): the branch and its state are shown first.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
HOST="${HOST:-meteor}"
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
python3 -m compileall -q "$HERE/server.py" "$HERE/segz.py" "$HERE/meteorlink" > /dev/null || die "a Python file does not compile: nothing sent"
[ -f "$HERE/static/index.html" ] && [ -d "$HERE/static/ui" ] && [ -f "$HERE/static/app/main.js" ] || die "static/index.html, static/ui or static/app/main.js is missing: nothing sent"

# 2. the machine answers, and no acquisition is running (unless --force)
ssh -o ConnectTimeout=8 -o BatchMode=yes "$HOST" true 2> /dev/null || die "$HOST cannot be reached by ssh: nothing sent"
RUNNING="$(ssh "$HOST" 'pgrep -c basler_meteor' 2> /dev/null)"; RUNNING="${RUNNING:-0}"
if [ "$RUNNING" -gt 0 ]; then
    [ "$FORCE" -eq 1 ] || die "an acquisition is running on $HOST ($RUNNING basler_meteor process): deploy after the night, or pass --force"
    say "(WW) an acquisition is running on $HOST: the dashboard is restarted, the night goes on"
fi

# 3. copy (no file of the machine is deleted: its own state lives outside this folder)
RS=(rsync -a --itemize-changes --exclude __pycache__ --exclude '*.pyc' --exclude .git --exclude dev/regress/res)
[ "$DRY" -eq 1 ] && RS+=(-n)
"${RS[@]}" "$HERE/" "$HOST:$DEST/" || die "the copy failed: the dashboard was not restarted"
if [ "$DRY" -eq 1 ]; then say "dry run: nothing changed on $HOST"; exit 0; fi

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
