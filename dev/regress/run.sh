#!/usr/bin/env bash
# Regression bench, the servers: a copy of the page of a reference commit on its own demo server, and the collector.
#   dev/regress/run.sh [commit]      reference commit or branch (default: main)
# The demo server of the working tree is not started here: run dev/run.sh next to it (port 8765).
# Ctrl-C stops both servers and removes the copy.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
REF="${1:-main}"
REF_PORT="${REF_PORT:-8766}"
git -C "$ROOT" rev-parse --verify --quiet "$REF^{commit}" > /dev/null || { echo "(EE) unknown commit: $REF" >&2; exit 1; }
TMP="$(mktemp -d)"
cleanup() { kill "${P1:-}" "${P2:-}" 2> /dev/null; rm -rf "${TMP:?}"; }
trap cleanup EXIT
git -C "$ROOT" archive "$REF" | tar -x -C "$TMP" || exit 1
DEMO=dev; [ -d "$TMP/dev" ] || DEMO=devdemo   # the name of this folder before the repository was tidied
( cd "$TMP" && exec python3 "$DEMO/mock_server.py" --port "$REF_PORT" ) > "$TMP/server.log" 2>&1 &
P1=$!
python3 "$HERE/collector.py" &
P2=$!
cat <<EOF

reference: $REF ($(git -C "$ROOT" rev-parse --short "$REF")) on http://127.0.0.1:$REF_PORT/
working tree: http://localhost:8765/ (dev/run.sh)

In the console of each page, one after the other in the same visible tab:
  localStorage.clear(); location.reload()
  (0, eval)(await (await fetch('http://127.0.0.1:8767/bench.js')).text()); await __bench('ref')     // 'new' on the working tree
then:  python3 dev/regress/compare.py

Ctrl-C to stop.
EOF
wait
