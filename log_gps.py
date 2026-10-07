import argparse
import csv
import os
import sys
import time
import gpsd

# --- Arguments en ligne de commande ---
parser = argparse.ArgumentParser(
    description="Enregistreur de données GPS via gpsd-py3."
)
parser.add_argument(
    "-i",
    "--interval",
    type=float,
    default=60.0,
    help="Intervalle d'enregistrement en secondes (défaut : 60.0)",
)
parser.add_argument(
    "-o",
    "--output",
    type=str,
    default="log_gps.log",
    help="Nom du fichier de sortie (défaut : log_gps.log)",
)

args = parser.parse_args()

CSV_FILE = args.output
INTERVAL_SECONDS = args.interval

# --- Connection à GPSD ---
try:
    gpsd.connect()
except Exception as e:
    print(
        f"Impossible de se connecter au démon gpsd : {e}\nVérifiez que le service gpsd fonctionne."
    )
    sys.exit(1)

# --- Initialisation du fichier CSV/LOG ---
file_exists = os.path.isfile(CSV_FILE)

try:
    csv_file = open(CSV_FILE, mode="a", newline="", encoding="utf-8")
    writer = csv.writer(csv_file)

    if not file_exists:
        writer.writerow(
            [
                "timestamp_utc",
                "latitude",
                "longitude",
                "altitude_m",
                "speed_kmh",
                "track_deg",
                "mode",
                "satellites_used",
            ]
        )
        csv_file.flush()
except Exception as e:
    print(f"Erreur d'ouverture du fichier '{CSV_FILE}' : {e}")
    sys.exit(1)

print(
    f"Enregistrement dans '{CSV_FILE}' toutes les {INTERVAL_SECONDS} secondes (CTRL+C pour arrêter)..."
)

try:
    while True:
        packet = gpsd.get_current()

        # On vérifie si un fix est présent (mode >= 2 pour 2D/3D)
        if packet.mode >= 2:
            utc_time = packet.time
            lat = packet.lat
            lon = packet.lon
            alt = packet.alt if packet.mode == 3 else None
            speed_kmh = packet.hspeed * 3.6  # Convertit m/s en km/h
            track = packet.track
            sats = packet.sats

            writer.writerow(
                [
                    utc_time,
                    lat,
                    lon,
                    alt,
                    round(speed_kmh, 2),
                    track,
                    packet.mode,
                    sats,
                ]
            )
            csv_file.flush()

            print(
                f"[{utc_time}] Lat: {lat}, Lon: {lon}, Alt: {alt}m, Vitesse: {round(speed_kmh, 1)} km/h, Cap: {track}°"
            )
        else:
            print("En attente d'un fix GPS valide...")

        time.sleep(INTERVAL_SECONDS)

except KeyboardInterrupt:
    print("\nArrêt de l'enregistrement.")
finally:
    csv_file.close()
