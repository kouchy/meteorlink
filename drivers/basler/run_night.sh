#!/usr/bin/env bash
# Whole-night meteor observation on `meteor`:
#   camera --(USB3)--> basler_meteor_night --+--> raw segments on the external disk
#                                            +--> FIFO --> FMDT (real-time detection, restarted if it crashes)
#   + GPS log (gpsd) in parallel.
#
# Usage: ./run_night.sh [--until YYYY-mm-ddTHH:MM:SS (UTC) | --duration-min N] [extra basler_meteor_night options]
# Stop at any time with Ctrl+C (or `kill -TERM <pid>`): FMDT receives EOF and writes its tracks.
#
# Settings can be overridden with environment variables (see below).

set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
DISK="${DISK:-}"                                            # mount point of the external disk (SSD or HDD)
BASE="${BASE:-}"                                            # the folder of the nights (on DISK)
NIGHT="${NIGHT:-$(date -u +%d)}"                            # day of the evening (UTC): 12 = night 12->13
OUT="${OUT:-$BASE/$NIGHT}"                                  # the folder of this night (Campaign gives it)
LAUNCH="$(date -u +%Y%m%d_%H%M%S)"                          # unique id: the script can be restarted in a night
ACQ_BIN="${ACQ_BIN:-$HERE/basler_meteor_night}"
FMDT_BIN="${FMDT_BIN:-}"                                    # the FMDT program: Campaign gives it (campaign.py --fmdt-bin)
CAM_PFS="${CAM_PFS:-$HERE/acA1920-40um_meteor.pfs}"                                      # optional .pfs loaded before the settings below
# the exposure comes from the .pfs, as each camera needs its own to keep 25 fps: acA1920-40um 40000 us, acA2040-55um
# 39800 us (at 40000 us it gives 24.90 fps: the camera adds ~157 us per frame). Without a .pfs: 40000 us.
# An --exposure-us in CAM_OPTS overrides it.
CAM_OPTS="${CAM_OPTS:---gain max --gamma 1 --fps 25}"
# raw pixel format: Mono12p (12 bits, default, 311 GB/h at 1920x1200 x 25 fps) or Mono8 (8 bits, 207 GB/h, when the
# disk is short). A --pixel-format in CAM_OPTS overrides it.
PIXEL_FORMAT="${PIXEL_FORMAT:-Mono12p}"
SEGMENT_S="${SEGMENT_S:-120}"                               # duration of one raw segment (seconds)
FMDT_SHIFT="${FMDT_SHIFT:-auto}"                            # gray8 = (raw - FMDT_BLACK) >> FMDT_SHIFT; 'auto' = from the
                                                            # pixel format: Mono12/12p -> 2 (see below), else the
                                                            # acquisition default (Mono8: 0, Mono10: 2, Mono16: 8)
FMDT_BLACK="${FMDT_BLACK:-auto}"                            # black level subtracted before the shift: raw units, or
                                                            # 'auto' = sky background (median of the frame, every 1 s)
# FMDT detection parameters, tuned on the Geminids 2025 acA2040-55um samples (~/Videos/meteors/basler_acA2040-55um):
# 8/8 meteors (4 of them faint: peak 25-60, mean ~8-16 above a ~0 background), 0 false positive, planes and
# satellites rejected. Working ranges: ccl-hyst-lo 10..12, ccl-hyst-hi 20..25 (hi >= 35: the faint meteors are lost,
# 30/50 finds only 4/8), knn-d 30..50 (meteors move ~10-26 px/frame), trk-ddev 5..10 (<= 3: planes/satellites
# become meteors). They are intensity thresholds on the gray8 frames and assume, like the samples, a background close
# to 0: FMDT_BLACK=auto (default) subtracts the measured sky background so that it maps to ~0 for FMDT, plus an
# adaptive noise margin (gray8 levels) max(0, 2 * noise - 8): none for a low noise (the faint meteors are kept), growing
# with a high noise (tuned in simulation, noise 2..8 gray8 levels: 8/8 meteors and 0 false positive up to 6, 7/8 at 8).
FMDT_HYST_LO="${FMDT_HYST_LO:-12}"
FMDT_HYST_HI="${FMDT_HYST_HI:-22}"
FMDT_KNN_D="${FMDT_KNN_D:-40}"
FMDT_TRK_DDEV="${FMDT_TRK_DDEV:-7}"
FMDT_EXT_MARGIN="${FMDT_EXT_MARGIN:-15}"                    # frames kept before and after each meteor in the clips
# Optional overrides of the 5 settings above, re-read at each FMDT (re)start: they can be changed during the night.
# Only lines NAME=number for these 5 names are taken into account. To apply new values without stopping the
# acquisition: write the file, then send SIGUSR1 to the acquisition (pid in ACQ_PIDFILE): it closes the FIFO, FMDT
# ends cleanly (tracks written) and this script restarts it 2 s later with the new values.
FMDT_LIVE="${FMDT_LIVE:-$HOME/.local/state/meteor_dashboard/fmdt_live.env}"
ACQ_PIDFILE="${ACQ_PIDFILE:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/meteor_acq.pid}"
# --mtn-no-reg: ground camera, no motion registration; --trk-all: keep stars and noise tracks too;
# --vid-out-*: frame id, track ids and legend drawn in the meteor clips;
# --trk-angle 10 (default 20): FMDT jumping between faint twinkling stars ~35 px apart made meteor tracks with angles
# of ~19 deg (night 12); --mrp-s-min 6 (default 3): false meteors made of tiny 3-5 px star RoIs, while every real
# meteor of night 12 has RoIs >= 7 px. Both validated by replay on night 12 (0 false positive, 37/37 meteors kept).
FMDT_OPTS="${FMDT_OPTS:---mtn-no-reg --trk-all --vid-out-id --vid-out-frameid --vid-out-legend --trk-angle 10 --mrp-s-min 6}"
FMDT_EXTRA="${FMDT_EXTRA:-}"                                # anything else for FMDT
# any FMDT options, applied live (line FMDT_LIVE_OPTS=... of FMDT_LIVE, re-read at each FMDT start). Passed BEFORE
# FMDT_OPTS and FMDT_EXTRA: FMDT keeps the first occurrence of an option, so they override them (e.g. --trk-angle 15).
FMDT_LIVE_OPTS="${FMDT_LIVE_OPTS:-}"
# per-frame FMDT logs (--log-path, ~1 million small files per night): on the internal ext4 disk, because creating
# files on the exFAT SSD slows down to ~200 files/s after 60k files (FMDT would fall behind)
LOGS="${LOGS:-$HOME/workspace/mission/output/$NIGHT}"
GPS_LOG="${GPS_LOG:-1}"
FIFO="${FIFO:-/run/user/$(id -u)/fmdt_meteor.fifo}"

die() { echo "(EE) $*" >&2; exit 1; }
[ -n "$BASE" ] || [ "$OUT" != "/$NIGHT" ] || die "OUT (the folder of the night) or BASE (the folder of the nights) must be set"

# --- checks --------------------------------------------------------------------------------------------------------
[ -x "$ACQ_BIN" ] || die "$ACQ_BIN not found (run 'make basler_meteor_night' in $HERE)"
[ -n "$FMDT_BIN" ] || die "FMDT_BIN (the FMDT program) must be set"
[ -x "$FMDT_BIN" ] || die "$FMDT_BIN not found (build FMDT first)"
# the raw data (~300 GB/h) must go to an external disk: the output folder (or its nearest existing parent) must be on
# a mounted file system other than the system ones (whatever the disk: SSD, HDD...)
p="$OUT"; while [ ! -e "$p" ]; do p="$(dirname "$p")"; done
OUT_MNT="$(findmnt -n -o TARGET -T "$p" 2>/dev/null)"
case "$OUT_MNT" in
    ""|/|/home|/run|/run/media|/run/media/*/|/run/user/*|/dev/shm|/tmp|/var|/boot*)
        [ "${ALLOW_INTERNAL_OUT:-0}" = 1 ] || die "$OUT is not on an external disk (file system '${OUT_MNT:-?}'): is the disk mounted?";;
esac
# the folders of a night, layout 2 (docs/users/night-layout.md of MeteorLink); basler_meteor_night --night-dir writes
# recording/, acquisition/, config/, time/clock_sync.csv and fmdt/live/fmdt_index.csv, this script the rest
mkdir -p "$OUT/recording" "$OUT/acquisition" "$OUT/config" "$OUT/time" "$OUT/fmdt/live" "$OUT/fmdt/meteor_clips" \
    || die "cannot create $OUT"
mkdir -p "$LOGS" || die "cannot create $LOGS"
[ -n "$CAM_PFS" ] && [ ! -f "$CAM_PFS" ] && die "$CAM_PFS not found"
if command -v chronyc >/dev/null; then
    chronyc tracking > "$OUT/time/chrony_start_$LAUNCH.txt" 2>&1
    if ! grep -q "Leap status *: Normal" "$OUT/time/chrony_start_$LAUNCH.txt"; then
        # chrony would step the clock during the night (wrong timestamps): wait for the GPS fix first
        [ "${FORCE:-0}" = 1 ] || die "clock not synchronized (no GPS fix?): check 'chronyc sources', or run with FORCE=1"
        echo "(WW) clock not synchronized, FORCE=1: timestamps may jump if chrony steps the clock"
    fi
fi
echo "(II) output: $OUT  ($(df -h --output=avail "$OUT" | tail -1 | tr -d ' ') free on $OUT_MNT)"

rm -f "$FIFO" && mkfifo "$FIFO" || die "cannot create $FIFO"

# --- GPS log -------------------------------------------------------------------------------------------------------
GPS_PID=""
if [ "$GPS_LOG" = 1 ]; then
    if command -v gpspipe >/dev/null; then
        # all gpsd reports (JSON, ~1 per second): position, time, satellites
        gpspipe -w >> "$OUT/time/gps_$LAUNCH.json" 2>> "$OUT/time/gps.log" &
    else
        python3 "$HERE/log_gps.py" -i 10 -o "$OUT/time/gps.csv" >> "$OUT/time/gps.log" 2>&1 &
    fi
    GPS_PID=$!
fi

# --- acquisition ---------------------------------------------------------------------------------------------------
PFS_OPT=()
[ -n "$CAM_PFS" ] && PFS_OPT=(--config "$CAM_PFS")
EXPO_OPT=()   # given first: an --exposure-us of CAM_OPTS or of the arguments comes after it and wins
[ -z "$CAM_PFS" ] && EXPO_OPT=(--exposure-us 40000)
# background jobs of a non-interactive script ignore SIGINT: Ctrl+C is handled by the trap below only
# shellcheck disable=SC2086
# Mono12 under a dark sky (12/12/2026, 24 dB, 40 ms): background ~0-20 raw, noise ~3-4 raw, most stars peak at a few
# tens of raw units. A >>4 shift leaves FMDT an almost black image (1-2 stars tracked); >>2 tracks ~30 stars with
# no false meteor and a gray8 noise of ~1 level, far below the 12/22 thresholds; >>1 gives false meteors.
if [ "$FMDT_SHIFT" = auto ]; then
    case "$PIXEL_FORMAT" in Mono12*) FMDT_SHIFT=2 ;; esac
fi
SHIFT_OPT=()
[ "$FMDT_SHIFT" != auto ] && SHIFT_OPT=(--fmdt-shift "$FMDT_SHIFT")
echo "(II) FMDT input: gray8 = (raw - black[$FMDT_BLACK]) >> ${FMDT_SHIFT}"
"$ACQ_BIN" ${PFS_OPT[@]+"${PFS_OPT[@]}"} ${EXPO_OPT[@]+"${EXPO_OPT[@]}"} --pixel-format "$PIXEL_FORMAT" $CAM_OPTS --segment-s "$SEGMENT_S" \
    --night-dir "$OUT" --fmdt-fifo "$FIFO" ${SHIFT_OPT[@]+"${SHIFT_OPT[@]}"} \
    --fmdt-black "$FMDT_BLACK" "$@" \
    >> "$OUT/acquisition/acquisition.log" 2>&1 &
ACQ_PID=$!
echo "$ACQ_PID" > "$ACQ_PIDFILE"
echo "(II) acquisition running (pid $ACQ_PID), follow it with: tail -f $OUT/acquisition/acquisition.log"

stop() {
    echo "(II) stopping acquisition (FMDT will finish the frames it has received)..."
    kill -TERM "$ACQ_PID" 2>/dev/null
}
trap stop INT TERM

# --- FMDT (restarted if it stops while the acquisition is running) ---------------------------------------------------
load_fmdt_live() {
    [ -f "$FMDT_LIVE" ] || return 0
    local line name value
    while IFS= read -r line || [ -n "$line" ]; do
        if [[ "$line" =~ ^FMDT_LIVE_OPTS=([A-Za-z0-9_.=:/,+\ -]*)$ ]]; then   # free options: spaces kept, safe chars only
            FMDT_LIVE_OPTS="${BASH_REMATCH[1]}"
            continue
        fi
        line="${line%%#*}"; line="${line//[[:space:]]/}"
        [[ "$line" =~ ^(FMDT_HYST_LO|FMDT_HYST_HI|FMDT_KNN_D|FMDT_TRK_DDEV|FMDT_EXT_MARGIN)=([0-9]+([.][0-9]+)?)$ ]] || continue
        name="${BASH_REMATCH[1]}"; value="${BASH_REMATCH[2]}"
        printf -v "$name" '%s' "$value"
    done < "$FMDT_LIVE"
}
run=0
while kill -0 "$ACQ_PID" 2>/dev/null; do
    run=$((run + 1))
    d="$OUT/fmdt/live/${LAUNCH}_run_$run"
    l="$LOGS/${LAUNCH}_run_$run"
    mkdir -p "$d" "$l"
    load_fmdt_live
    params="hyst=$FMDT_HYST_LO/$FMDT_HYST_HI knn=$FMDT_KNN_D ddev=$FMDT_TRK_DDEV margin=$FMDT_EXT_MARGIN"
    [ -n "$FMDT_LIVE_OPTS" ] && params="$params opts=$FMDT_LIVE_OPTS"
    echo "(II) starting FMDT run $run ($params, per-frame logs in $l/log)"
    echo "$params" > "$d/fmdt_params.txt"
    echo "$l/log" > "$d/log_path.txt"
    # --log-trk-end: the full tracks table is written once (last frame log), not in every frame log
    # shellcheck disable=SC2086
    "$FMDT_BIN" --vid-in-dec RAW-STREAM --vid-in-path "$FIFO" \
        --ccl-hyst-lo "$FMDT_HYST_LO" --ccl-hyst-hi "$FMDT_HYST_HI" --knn-d "$FMDT_KNN_D" --trk-ddev "$FMDT_TRK_DDEV" \
        $FMDT_LIVE_OPTS $FMDT_OPTS $FMDT_EXTRA \
        --log-path "$l/log" --log-trk-end --trk-roi-path "$d/tracks_2_rois.txt" \
        --vid-ext-path "$OUT/fmdt/meteor_clips/${LAUNCH}_run${run}_meteor_{mid}_track_{tid}.mp4" --vid-ext-margin "$FMDT_EXT_MARGIN" \
        > "$d/tracks.txt" 2> "$d/stderr.log" &
    FMDT_PID=$!
    # if the acquisition dies before writing to the FIFO, FMDT would block forever in open(): unblock it
    ( while kill -0 "$ACQ_PID" 2>/dev/null; do sleep 1; done; sleep 3
      kill -0 "$FMDT_PID" 2>/dev/null && timeout 5 sh -c ": > '$FIFO'" ) 2>/dev/null &
    WATCH_PID=$!
    # `wait` returns early when the trap runs: wait again until FMDT really exits
    wait "$FMDT_PID"; rc=$?
    while kill -0 "$FMDT_PID" 2>/dev/null; do wait "$FMDT_PID"; rc=$?; done
    kill "$WATCH_PID" 2>/dev/null
    echo "(II) FMDT run $run ended (exit code $rc)"
    kill -0 "$ACQ_PID" 2>/dev/null && sleep 2
done
while kill -0 "$ACQ_PID" 2>/dev/null; do wait "$ACQ_PID"; done
tail -n 20 "$OUT/acquisition/acquisition.log"

[ -n "$GPS_PID" ] && kill "$GPS_PID" 2>/dev/null
rm -f "$FIFO" "$ACQ_PIDFILE"
command -v chronyc >/dev/null && chronyc tracking > "$OUT/time/chrony_end_$LAUNCH.txt" 2>&1
echo "(II) night finished: $OUT"
