import numpy as np
from PIL import Image
import os
import glob
import argparse

def launch_raw2png(indir,outdir,bitdepth=8,height=1200,width=1920):
    os.makedirs(outdir, exist_ok=True)

    raw_files = glob.glob(os.path.join(indir, "*.raw"))
    print(f'There are {len(raw_files)} raw files to convert.')

    # Select numpy reader type
    read_dtype = np.uint8 if bitdepth == 8 else np.uint16

    for raw_path in raw_files:
            try:
                # Read and reshape
                raw_data = np.fromfile(raw_path, dtype=read_dtype)
                image_array = raw_data.reshape((height, width))
                
                # MODERN FIX: 
                # We no longer pass 'mode' to fromarray. 
                # We ensure the array is the correct type and let Pillow handle it.
                if bitdepth == 8:
                    img = Image.fromarray(image_array.astype(np.uint8))
                else:
                    img = Image.fromarray(image_array.astype(np.uint16))

                filename = os.path.basename(raw_path).replace(".raw", ".png")
                img.save(os.path.join(outdir, filename), compress_level=0)
                
            except Exception as e:
                print(f"Error processing {os.path.basename(raw_path)}: {e}")

    print("Done.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Convert Basler RAW to PNG (Supports 8, 12, 16-bit).")
    parser.add_argument("-i", "--indir", required=True)
    parser.add_argument("-o", "--outdir", required=True)
    parser.add_argument("-w", "--width", type=int, default=1920)
    parser.add_argument("-l", "--height", type=int, default=1200)
    parser.add_argument("-b", "--bitdepth", type=int, choices=[8, 12, 16], default=8)
    
    args = parser.parse_args()

    indir = args.indir
    outdir = args.outdir
    bitdepth = args.bitdepth
    width = args.width
    height = args.height

    launch_raw2png(indir,outdir,bitdepth=bitdepth,height=height,width=width)
