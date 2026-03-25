import numpy as np
from PIL import Image
import pandas as pd
import os
import argparse
import glob

def launch_cube2png(indir,outdir,width=1920,height=1200,bitdepth=8):

    # 1. Setup paths and parameters
    os.makedirs(outdir, exist_ok=True)
    
    # Calculate bytes per pixel: 8-bit = 1 byte, 12/16-bit = 2 bytes
    bytes_per_pixel = 1 if bitdepth == 8 else 2
    frame_bytes = width * height * bytes_per_pixel
    dtype = np.uint8 if bitdepth == 8 else np.uint16

    # 2. Find all bin files in the input directory
    bin_files = glob.glob(os.path.join(indir, "*.bin"))
    
    if not bin_files:
        print(f"No .bin files found in {indir}")
        return

    for bin_path in bin_files:
        # Match the CSV file to the BIN file (assuming same base name)
        csv_path = bin_path.replace(".bin", ".csv")
        if not os.path.exists(csv_path):
            print(f"Warning: No matching CSV found for {bin_path}. Skipping.")
            continue

        print(f"Processing cube: {os.path.basename(bin_path)}")
        
        # Load timestamps from CSV
        df = pd.read_csv(csv_path)
        timestamps = df['Local_UT'].tolist()

        with open(bin_path, "rb") as f:
            frame_idx = 0
            while True:
                binary_data = f.read(frame_bytes)
                if len(binary_data) < frame_bytes:
                    break
                
                # Convert buffer to numpy
                image_array = np.frombuffer(binary_data, dtype=dtype).reshape((height, width))
                
                # Use the timestamp from CSV or fallback to index
                ts = timestamps[frame_idx] if frame_idx < len(timestamps) else f"extra_{frame_idx}"
                
                # PIL Image Creation (Pillow 13 compliant)
                if bitdepth == 8:
                    img = Image.fromarray(image_array.astype(np.uint8))
                else:
                    img = Image.fromarray(image_array.astype(np.uint16))
                
                # Save as lossless PNG
                out_name = f"frame_{ts}.png"
                img.save(os.path.join(outdir, out_name), compress_level=0)
                
                frame_idx += 1
                if frame_idx % 500 == 0:
                    print(f"  Extracted {frame_idx} frames...")

    print(f"\nDone. All cubes exploded into {outdir}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Explode Basler binary cubes into PNG images.")
    
    # Files and Directories
    parser.add_argument("-i", "--indir", required=True, help="Directory containing .bin and .csv files")
    parser.add_argument("-o", "--outdir", required=True, help="Directory to save extracted .png files")
    
    # Image Geometry (Must match your .pfs ROI)
    parser.add_argument("-w", "--width", type=int, default=1920, help="Image width (default: 1920)")
    parser.add_argument("-l", "--height", type=int, default=1200, help="Image height (default: 1200)")
    
    # Data Format
    parser.add_argument("-b", "--bitdepth", type=int, choices=[8, 12, 16], default=8, help="Bit depth of the recorded data (default: 8)")

    args = parser.parse_args()

    indir = args.indir
    outdir = args.outdir
    bitdepth = args.bitdepth
    width = args.width
    height = args.height


    launch_cube2png(indir,outdir,bitdepth=bitdepth,height=height,width=width)
    