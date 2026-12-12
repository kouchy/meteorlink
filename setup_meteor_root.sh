#!/usr/bin/env bash
# One-time system setup of `meteor` for the Geminids 2026 mission. Run with: sudo ./setup_meteor_root.sh
#   - gpsd on the USB GPS (PL2303, NMEA 4800 bauds on /dev/ttyUSB0)
#   - chrony disciplined by the GPS time (through gpsd shared memory), clock stepped whenever needed
#   - usbfs memory for Basler USB3 streaming (now and at every boot)
#   - tmux (to keep the night running if the SSH / Wi-Fi link drops)
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }

GPS_DEV="${GPS_DEV:-/dev/serial/by-id/usb-Prolific_Technology_Inc._USB-Serial_Controller_D-if00-port0}"

apt-get update
apt-get install -y gpsd gpsd-clients tmux

# --- gpsd ----------------------------------------------------------------------------------------------------------
cat > /etc/default/gpsd <<EOF
START_DAEMON="true"
USBAUTO="false"
DEVICES="$GPS_DEV"
GPSD_OPTIONS="-n -s 4800"
EOF
systemctl enable gpsd.socket gpsd.service
systemctl restart gpsd

# --- chrony: GPS (NMEA) as time source --------------------------------------------------------------------------------
# gpsd already adds its own fixed NMEA delay for this SiRF receiver (0.570 s, see `ntpshmmon`), but the real delay
# is ~0.32 s: GPS time is 0.25 s early. Calibrated against NTP on 12/12/2026 (offset -0.25 -> GPS within a few ms of
# NTP). Re-check with `chronyc sources` when Internet is available. Without PPS the accuracy is a few tens of ms.
cat > /etc/chrony/conf.d/gps.conf <<'EOF'
refclock SHM 0 refid GPS precision 1e-1 offset -0.25 delay 0.2
makestep 1 -1
EOF
# Use only the GPS: the Ubuntu NTP pools ('prefer') stay polled as a check but are never selected ('noselect')
sed -i -E 's/^(pool .*) prefer$/\1 noselect/; s/^(pool ntp-bootstrap.* certset 1)$/\1 noselect/' \
    /etc/chrony/sources.d/ubuntu-ntp-pools.sources
systemctl restart chrony

# --- usbfs memory for USB3 cameras -----------------------------------------------------------------------------------
echo 1000 > /sys/module/usbcore/parameters/usbfs_memory_mb
cat > /etc/systemd/system/usbfs-memory.service <<'EOF'
[Unit]
Description=Increase usbfs memory for Basler USB3 cameras
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'echo 1000 > /sys/module/usbcore/parameters/usbfs_memory_mb'
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable usbfs-memory.service

echo
echo "usbfs_memory_mb = $(cat /sys/module/usbcore/parameters/usbfs_memory_mb)"
echo "gpsd: $(systemctl is-active gpsd)"
echo "Check the GPS fix with: gpsmon   (or: cgps -s)"
echo "Check chrony with:      chronyc sources -v   (the GPS line becomes '#*' once the GPS has a fix)"
