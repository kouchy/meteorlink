#!/usr/bin/env bash
# Replay video files as a RAW-STREAM (FMDT input format), to simulate the camera.
#
# Usage: ./replay_video.sh [--realtime] <output: FIFO path or "-" for stdout> <video1> [video2 ...]
#   --realtime  pace the frames at the video frame rate (as the camera would), instead of as fast as possible
#
# All the videos must have the same size; they are concatenated into one stream (one FMDT run).
# Example:
#   mkfifo /tmp/sim.fifo
#   ./replay_video.sh --realtime /tmp/sim.fifo ~/Videos/meteors/basler_acA2040-55um/*.avi &
#   ../fmdt/build/bin/fmdt-detect-opt-no-fail --vid-in-dec RAW-STREAM --vid-in-path /tmp/sim.fifo --mtn-no-reg
set -euo pipefail

RE=()
if [ "${1:-}" = "--realtime" ]; then RE=(-re); shift; fi
[ $# -ge 2 ] || { sed -n 2,12p "$0"; exit 1; }
OUT="$1"; shift

read -r W H < <(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0 "$1" | tr ',' ' ')
for v in "$@"; do
    read -r w h < <(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0 "$v" | tr ',' ' ')
    [ "$w" = "$W" ] && [ "$h" = "$H" ] || { echo "(EE) $v is ${w}x${h}, expected ${W}x${H}" >&2; exit 1; }
done

stream() {
    # 16-byte header: "FMDTRAW1" + width + height (uint32 little-endian)
    printf 'FMDTRAW1'
    printf "$(printf '\\x%02x\\x%02x\\x%02x\\x%02x' $((W & 255)) $((W >> 8 & 255)) $((W >> 16 & 255)) $((W >> 24 & 255)))"
    printf "$(printf '\\x%02x\\x%02x\\x%02x\\x%02x' $((H & 255)) $((H >> 8 & 255)) $((H >> 16 & 255)) $((H >> 24 & 255)))"
    for v in "$@"; do
        ffmpeg -v error ${RE[@]+"${RE[@]}"} -i "$v" -f rawvideo -pix_fmt gray -
    done
}

if [ "$OUT" = "-" ]; then stream "$@"; else stream "$@" > "$OUT"; fi
