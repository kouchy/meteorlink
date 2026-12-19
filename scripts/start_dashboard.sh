#!/usr/bin/env bash
# Manage MeteorLink Campaign, the dashboard. Stopping or restarting it NEVER stops a running night acquisition.
#   scripts/start_dashboard.sh install     install + enable the systemd user service (starts at boot, needs linger)
#   scripts/start_dashboard.sh uninstall   disable and remove the service
#   scripts/start_dashboard.sh             (re)start the dashboard (service if installed, else in tmux)
#   scripts/start_dashboard.sh stop        stop the dashboard
#   scripts/start_dashboard.sh status      show its state
# Without the service, extra arguments are passed to campaign.py serve.
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"   # the folder of the dashboard
UNIT_DIR="$HOME/.config/systemd/user"
# meteorlink-campaign.service; a machine installed by the first versions (2026) keeps meteor-dashboard.service
UNIT=meteorlink-campaign.service
[ -e "$UNIT_DIR/meteor-dashboard.service" ] && [ ! -e "$UNIT_DIR/$UNIT" ] && UNIT=meteor-dashboard.service
T=(tmux -L meteorlink)
URLS="open http://10.42.0.1:8765/ (hotspot) or http://localhost:8765/"

has_service() { systemctl --user is-enabled -q "$UNIT" 2>/dev/null; }
stop_tmux() {   # also in the tmux server of the first versions, "geminids"
    local a b
    "${T[@]}" kill-session -t dashboard 2>/dev/null; a=$?
    tmux -L geminids kill-session -t dashboard 2>/dev/null; b=$?
    [ "$a" -eq 0 ] || [ "$b" -eq 0 ]
}

case "${1:-}" in
install)
    mkdir -p "$UNIT_DIR"
    cp "$HERE/system/meteorlink-campaign.service" "$UNIT_DIR/$UNIT"
    stop_tmux
    systemctl --user daemon-reload && systemctl --user enable --now "$UNIT" || exit 1
    loginctl show-user "$(id -u)" -p Linger | grep -q yes || echo "(WW) linger is off: the service will not start at boot (loginctl enable-linger $USER)"
    systemctl --user --no-pager status "$UNIT" | head -5
    echo "$URLS"
    ;;
uninstall)
    systemctl --user disable --now "$UNIT" 2>/dev/null
    rm -f "$UNIT_DIR/$UNIT" && systemctl --user daemon-reload
    echo "service removed"
    ;;
stop)
    if has_service; then systemctl --user stop "$UNIT" && echo "dashboard stopped (service)"
    else stop_tmux && echo "dashboard stopped" || echo "dashboard not running"; fi
    ;;
status)
    if has_service; then systemctl --user --no-pager status "$UNIT" | head -5
    else "${T[@]}" capture-pane -p -t dashboard 2>/dev/null | grep -v '^$' | tail -3 || echo "dashboard not running"; fi
    ;;
*)
    if has_service; then
        stop_tmux
        systemctl --user restart "$UNIT" && sleep 1 && systemctl --user --no-pager status "$UNIT" | head -3
    else
        stop_tmux
        ARGS=""
        [ $# -gt 0 ] && ARGS="$(printf '%q ' "$@")"
        "${T[@]}" new-session -d -s dashboard -x 200 -y 50 \
            "python3 '$HERE/campaign.py' serve $ARGS; echo 'dashboard exited'; sleep 3600"
        sleep 1
        "${T[@]}" capture-pane -p -t dashboard | grep -v '^$' | tail -3
        echo "console: tmux -L meteorlink attach -t dashboard"
    fi
    echo "$URLS"
    ;;
esac
