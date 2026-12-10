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
# NMEA time is late by ~0.1-0.5 s depending on the receiver: calibrate `offset` against NTP when Internet is
# available (chronyc sourcestats), or keep this value. Without PPS the accuracy is a few tens of ms.
cat > /etc/chrony/conf.d/gps.conf <<'EOF'
refclock SHM 0 refid GPS precision 1e-1 offset 0.2 delay 0.2
makestep 1 -1
EOF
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
