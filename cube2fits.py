import numpy as np
import pandas as pd
import os
import argparse
import glob
from astropy.io import fits

def launch_cube2fits(indir, outdir, width=1920, height=1200, bitdepth=8):
    os.makedirs(outdir, exist_ok=True)
    
    bytes_per_pixel = 1 if bitdepth == 8 else 2
    frame_bytes = width * height * bytes_per_pixel
    dtype = np.uint8 if bitdepth == 8 else np.uint16

    bin_files = glob.glob(os.path.join(indir, "*.bin"))
    
    if not bin_files:
        print(f"No .bin files found in {indir}")
        return

    for bin_path in bin_files:
        csv_path = bin_path.replace(".bin", ".csv")
        if not os.path.exists(csv_path):
            print(f"Warning: No matching CSV found for {bin_path}. Skipping.")
            continue

        print(f"Processing cube: {os.path.basename(bin_path)}")
        
        # Charger les horodatages depuis le CSV
        df = pd.read_csv(csv_path)
        if 'Local_UT' in df.columns:
            timestamps = df['Local_UT'].astype(str).tolist()
        else:
            # Fallback sur la première colonne si la clé diffère
            timestamps = df.iloc[:, 0].astype(str).tolist()

        # Lecture de toutes les frames du fichier binaire
        frames = []
        with open(bin_path, "rb") as f:
            while True:
                binary_data = f.read(frame_bytes)
                if len(binary_data) < frame_bytes:
                    break
                image_array = np.frombuffer(binary_data, dtype=dtype).reshape((height, width))
                frames.append(image_array)

        if not frames:
            print(f"Warning: No valid frames read from {bin_path}. Skipping.")
            continue

        # Empilement des images dans une matrice 3D (N_frames, Hauteur, Largeur)
        cube_3d = np.array(frames, dtype=dtype)
        n_frames = cube_3d.shape[0]

        # Ajuster ou compléter la liste de timestamps si nécessaire
        if len(timestamps) < n_frames:
            timestamps.extend([f"N/A_{i}" for i in range(len(timestamps), n_frames)])
        else:
            timestamps = timestamps[:n_frames]

        # 1. Configuration de l'HDU Primaire (Cube d'images 3D)
        primary_hdu = fits.PrimaryHDU(cube_3d)
        hdr = primary_hdu.header
        
        hdr['BUNIT'] = 'ADU'
        hdr['DATE-OBS'] = timestamps[0]
        hdr['DATE-END'] = timestamps[-1]
        hdr['CTYPE3'] = 'TIME'

        # 2. Configuration du BinTableHDU pour la conservation stricte des dates/heures
        indices = np.arange(n_frames, dtype=np.int32)
        ts_array = np.array(timestamps, dtype=f'S{max(len(s) for s in timestamps) if timestamps else 32}')

        col_idx = fits.Column(name='FRAME_IDX', format='J', array=indices)
        col_ts = fits.Column(name='Local_UT', format=f'{ts_array.itemsize}A', array=ts_array)
        
        table_hdu = fits.BinTableHDU.from_columns([col_idx, col_ts], name='TIMESTAMPS')

        # 3. Écriture du fichier FITS final
        hdul = fits.HDUList([primary_hdu, table_hdu])
        base_name = os.path.splitext(os.path.basename(bin_path))[0]
        fits_out_path = os.path.join(outdir, f"{base_name}.fits")
        
        hdul.writeto(fits_out_path, overwrite=True)
        print(f"  Created FITS cube: {fits_out_path} ({n_frames} frames)")

    print(f"\nDone. All cubes converted into {outdir}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Convert Basler binary cubes into 3D FITS files with exact frame timestamps.")
    
    parser.add_argument("-i", "--indir", required=True, help="Directory containing .bin and .csv files")
    parser.add_argument("-o", "--outdir", required=True, help="Directory to save .fits files")
    
    parser.add_argument("-w", "--width", type=int, default=1920, help="Image width (default: 1920)")
    parser.add_argument("-l", "--height", type=int, default=1200, help="Image height (default: 1200)")
    parser.add_argument("-b", "--bitdepth", type=int, choices=[8, 12, 16], default=8, help="Bit depth (default: 8)")

    args = parser.parse_args()

    launch_cube2fits(args.indir, args.outdir, bitdepth=args.bitdepth, height=args.height, width=args.width)
