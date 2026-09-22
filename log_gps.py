import argparse
import csv
import os
import sys
import time
from gps import WATCH_ENABLE, WATCH_NEWSTYLE, gps

# --- Gestion des arguments en ligne de commande ---
parser = argparse.ArgumentParser(
    description="Enregistreur de données GPS via gpsd."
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

# --- Initialisation du fichier CSV/LOG ---
file_exists = os.path.isfile(CSV_FILE)

try:
    csv_file = open(CSV_FILE, mode="a", newline="", encoding="utf-8")
    writer = csv.writer(csv_file)

    # Écriture de l'en-tête si le fichier est nouvellement créé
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

# --- Connexion à GPSD ---
try:
    session = gps(mode=WATCH_ENABLE | WATCH_NEWSTYLE)
except Exception as e:
    print(f"Impossible de se connecter à gpsd : {e}")
    sys.exit(1)

print(
    f"Enregistrement dans '{CSV_FILE}' toutes les {INTERVAL_SECONDS} secondes."
)
print("Appuyez sur Ctrl+C pour arrêter.")

last_logged = 0

try:
    while True:
        report = session.next()

        if report["class"] == "TPV":
            current_time = time.time()

            if current_time - last_logged >= INTERVAL_SECONDS:
                mode = getattr(report, "mode", 0)

                if mode >= 2:
                    utc_time = getattr(report, "time", "")
                    lat = getattr(report, "lat", None)
                    lon = getattr(report, "lon", None)
                    alt = getattr(report, "alt", None)

                    speed_ms = getattr(report, "speed", 0.0)
                    speed_kmh = speed_ms * 3.6 if speed_ms else 0.0
                    track = getattr(report, "track", None)
                    uSat = getattr(report, "uSat", None)

                    writer.writerow(
                        [
                            utc_time,
                            lat,
                            lon,
                            alt,
                            round(speed_kmh, 2),
                            track,
                            mode,
                            uSat,
                        ]
                    )
                    csv_file.flush()

                    print(
                        f"[{utc_time}] Lat: {lat}, Lon: {lon}, Alt: {alt}m, Vitesse: {round(speed_kmh, 1)} km/h, Cap: {track}°"
                    )
                    last_logged = current_time

except KeyboardInterrupt:
    print("\nArrêt de l'enregistrement.")
finally:
    csv_file.close()
