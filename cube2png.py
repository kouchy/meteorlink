import numpy as np
from PIL import Image
import pandas as pd
import os

# Configuration
width = 1920
height = 1200
frame_size = width * height
bin_file = "seg_20260324_180000.000001.bin"
csv_file = "seg_20260324_180000.000001.csv"
output_dir = "./exploded_frames/"

os.makedirs(output_dir, exist_ok=True)

# 1. Load the CSV to get timestamps and check for drops
df = pd.read_csv(csv_file)
timestamps = df['Local_UT'].tolist()

print(f"Processing cube: {bin_file}")

# 2. Open the binary file
with open(bin_file, "rb") as f:
    frame_idx = 0
    
    while True:
        # Read exactly one frame's worth of bytes
        binary_data = f.read(frame_size)
        
        # If read returns less than frame_size, we've hit the end of the file
        if len(binary_data) < frame_size:
            break
            
        # 3. Convert to NumPy and Reshape
        image_array = np.frombuffer(binary_data, dtype=np.uint8).reshape((height, width))
        
        # 4. Save as PNG using the timestamp from the CSV
        # If the CSV has fewer entries than frames, fallback to index
        ts = timestamps[frame_idx] if frame_idx < len(timestamps) else f"unknown_{frame_idx}"
        
        img = Image.fromarray(image_array)
        img.save(os.path.join(output_dir, f"frame_{ts}.png"))
        
        frame_idx += 1
        if frame_idx % 100 == 0:
            print(f"Extracted {frame_idx} frames...")

print(f"Done. Extracted {frame_idx} frames to {output_dir}")