import numpy as np
import pandas as pd
import os
import argparse
import glob
from astropy.io import fits

def unpack_mono12p(buf):
    """Unpack GenICam PFNC Mono12p (2 pixels in 3 bytes) into uint16."""
    b = np.frombuffer(buf, dtype=np.uint8).reshape(-1, 3).astype(np.uint16)
    out = np.empty(b.shape[0] * 2, dtype=np.uint16)
    out[0::2] = b[:, 0] | ((b[:, 1] & 0x0F) << 8)
    out[1::2] = (b[:, 1] >> 4) | (b[:, 2] << 4)
    return out


def to_fits_bytes(data, bitdepth):
    """Convert one raw frame into FITS data bytes (FITS 16-bit is big-endian signed, BZERO=32768)."""
    if bitdepth == 8:
        return data
    pix = unpack_mono12p(data) if bitdepth == "12p" else np.frombuffer(data, dtype="<u2")
    return (pix ^ 0x8000).astype(">u2").tobytes()


def launch_cube2fits(indir, outdir, width=1920, height=1200, bitdepth=8):
    os.makedirs(outdir, exist_ok=True)

    if bitdepth == "12p":
        frame_bytes = width * height * 3 // 2
    else:
        frame_bytes = width * height * (1 if bitdepth == 8 else 2)

    bin_files = sorted(glob.glob(os.path.join(indir, "*.bin")))
    
    if not bin_files:
        print(f"No .bin files found in {indir}")
        return

    for bin_path in bin_files:
        csv_path = bin_path.replace(".bin", ".csv")
        if not os.path.exists(csv_path):
            print(f"Warning: No matching CSV found for {bin_path}. Skipping.")
            continue

        print(f"Processing cube: {os.path.basename(bin_path)}")
        
        # 1. Charger les horodatages depuis le CSV
        df = pd.read_csv(csv_path)
        if 'Local_UT' in df.columns:
            timestamps = df['Local_UT'].astype(str).tolist()
        else:
            timestamps = df.iloc[:, 0].astype(str).tolist()

        # 2. Calcul du nombre de frames
        file_size = os.path.getsize(bin_path)
        n_frames = file_size // frame_bytes
        
        if n_frames == 0:
            print(f"Warning: Empty or incomplete file {bin_path}. Skipping.")
            continue

        if len(timestamps) < n_frames:
            timestamps.extend([f"N/A_{i}" for i in range(len(timestamps), n_frames)])
        else:
            timestamps = timestamps[:n_frames]

        base_name = os.path.splitext(os.path.basename(bin_path))[0]
        fits_out_path = os.path.join(outdir, f"{base_name}.fits")

        # 3. Création de l'entête du HDU Primaire
        hdr = fits.Header()
        hdr['SIMPLE'] = True
        hdr['BITPIX'] = 8 if bitdepth == 8 else 16
        hdr['NAXIS'] = 3
        hdr['NAXIS1'] = width
        hdr['NAXIS2'] = height
        hdr['NAXIS3'] = n_frames
        if bitdepth != 8:
            hdr['BZERO'] = 32768
            hdr['BSCALE'] = 1
        hdr['BUNIT'] = 'ADU'
        hdr['DATE-OBS'] = timestamps[0]
        hdr['DATE-END'] = timestamps[-1]
        hdr['CTYPE3'] = 'TIME'

        # 4. Écriture directe sur le disque
        with open(fits_out_path, 'wb') as f_out:
            # Écriture du header primaire
            hdr.tofile(f_out)
            
            # Copie flux binaire image par image (pour préserver la RAM)
            with open(bin_path, 'rb') as f_in:
                for idx in range(n_frames):
                    data = f_in.read(frame_bytes)
                    if not data:
                        break
                    f_out.write(to_fits_bytes(data, bitdepth))
                    
                    if (idx + 1) % 500 == 0 or (idx + 1) == n_frames:
                        print(f"  Written {idx + 1}/{n_frames} frames...")
            
            # Alignement du bloc FITS à un multiple de 2880 octets (norme FITS)
            data_bytes = f_out.tell() - len(hdr.tostring())  # noqa: same header as written above
            pad_len = (2880 - (data_bytes % 2880)) % 2880
            if pad_len > 0:
                f_out.write(b'\x00' * pad_len)

        # 5. Ajout de l'extension des Timestamps (BinTableHDU)
        indices = np.arange(n_frames, dtype=np.int32)
        ts_array = np.array(timestamps, dtype=f'S{max(len(s) for s in timestamps) if timestamps else 32}')

        col_idx = fits.Column(name='FRAME_IDX', format='J', array=indices)
        col_ts = fits.Column(name='Local_UT', format=f'{ts_array.itemsize}A', array=ts_array)
        table_hdu = fits.BinTableHDU.from_columns([col_idx, col_ts], name='TIMESTAMPS')

        # Mode 'append' pour ajouter la table binaire sans charger la matrice 3D
        with fits.open(fits_out_path, mode='append', memmap=True) as hdul:
            hdul.append(table_hdu)
            hdul.flush()

        print(f"  Created FITS cube: {fits_out_path} ({n_frames} frames)")

    print(f"\nDone. All cubes converted into {outdir}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Convert Basler binary cubes into 3D FITS files (streaming mode).")
    
    parser.add_argument("-i", "--indir", required=True, help="Directory containing .bin and .csv files")
    parser.add_argument("-o", "--outdir", required=True, help="Directory to save .fits files")
    
    parser.add_argument("-w", "--width", type=int, default=1920, help="Image width (default: 1920)")
    parser.add_argument("-l", "--height", type=int, default=1200, help="Image height (default: 1200)")
    parser.add_argument("-b", "--bitdepth", choices=["8", "12", "16", "12p"], default="8",
                        help="Pixel format: 8 (Mono8), 12 or 16 (Mono12/Mono16, 2 bytes/px), 12p (Mono12p packed) [8]")

    args = parser.parse_args()

    bitdepth = args.bitdepth if args.bitdepth == "12p" else int(args.bitdepth)
    launch_cube2fits(args.indir, args.outdir, bitdepth=bitdepth, height=args.height, width=args.width)
