#!/usr/bin/env bash
# Simulate the camera with recorded videos: the Pylon camera emulator plays the video frames as if they were coming
# from the sensor, so the whole chain is exercised (basler_meteor_night -> raw segments + FIFO -> FMDT).
#
# Usage: ./simulate_camera.sh <frames_dir> <video1> [video2 ...]   (8-bit gray videos, all the same size)
#   1. extracts every frame of the videos into <frames_dir> (PNG, played in alphabetical order, then in loop)
#   2. writes <frames_dir>/camemu.pfs (emulator configuration: size, Mono8, image file mode)
#   3. prints the run_night.sh command to run the simulation
set -euo pipefail
[ $# -ge 2 ] || { sed -n 2,9p "$0"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="$(mkdir -p "$1" && cd "$1" && pwd)"; shift

read -r W H < <(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0 "$1" | tr ',' ' ')
i=0
n_frames=0
for v in "$@"; do
    i=$((i + 1))
    ffmpeg -v error -y -i "$v" -pix_fmt gray "$DIR/$(printf 'v%03d' $i)_%05d.png"
    n=$(ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames -of csv=p=0 "$v")
    n_frames=$((n_frames + n))
    echo "(II) $v: $n frames"
done

cat > "$DIR/camemu.pfs" <<EOF
# {05D8C294-F295-4dfb-9D01-096BD04049F4}
# GenApi persistence file (version 3.0.0)
# Device = Basler::CamEmuDeviceParams
Width	$W
Height	$H
PixelFormat	Mono8
TestImageSelector	Off
ImageFileMode	On
ImageFilename	$DIR
EOF

dur=$(awk -v n="$n_frames" 'BEGIN { printf "%.2f", n / 25 / 60 + 0.05 }')
cat <<EOF
(II) $n_frames frames (${W}x${H}) ready in $DIR
(II) run the simulation (the emulator SN is 0815-0000: the real camera stays untouched), e.g.:

PYLON_CAMEMU=1 NIGHT=sim CAM_PFS="$DIR/camemu.pfs" CAM_OPTS="--fps 25" PIXEL_FORMAT=Mono8 GPS_LOG=0 FORCE=1 \\
  $HERE/run_night.sh --serial 0815-0000 --duration-min $dur

Results: raw + clips in <BASE>/sim (see run_night.sh), per-frame logs in ~/workspace/mission/output/sim.
EOF
