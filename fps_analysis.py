import argparse
import sys
from pathlib import Path
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt


def analyze_frame_timing(
    csv_file: str | Path,
    target_fps: float = 25.0,
    tolerance_ms: float = 2.0,
    show_plot: bool = True,
) -> pd.DataFrame:
    """Analyzes frame timing deltas and hardware block consistency from a CSV log.

    Parameters:
    -----------
    csv_file : str or Path
        Path to the input CSV file.
    target_fps : float
        Expected camera acquisition frame rate in frames per second.
    tolerance_ms : float
        Allowed deviation threshold in milliseconds from target delta t.
    show_plot : bool
        If True, displays the histogram plot.

    Returns:
    --------
    pd.DataFrame
        DataFrame containing computed timestamps and dt_ms columns.
    """
    csv_path = Path(csv_file)
    if not csv_path.is_file():
        raise FileNotFoundError(f"Specified CSV file not found: {csv_path}")

    # Expected period between frames in milliseconds
    expected_dt_ms = 1000.0 / target_fps

    # 1. Load Data
    df = pd.read_csv(csv_path)

    # Validate required columns
    required_cols = {"Local_UT", "Hardware_BlockID"}
    if not required_cols.issubset(df.columns):
        missing = required_cols - set(df.columns)
        raise ValueError(f"CSV is missing required columns: {missing}")

    # Parse timestamps and compute delta t (ms)
    df["Timestamp"] = pd.to_datetime(df["Local_UT"], format="%Y%m%d_%H%M%S.%f")
    df["dt_ms"] = df["Timestamp"].diff().dt.total_seconds() * 1000.0
    df["block_diff"] = df["Hardware_BlockID"].diff()

    # Filter out initial row (NaN diff)
    valid_df = df.dropna(subset=["dt_ms"]).copy()

    # 2. Detect Timing Anomalies
    anomalies = valid_df[
        np.abs(valid_df["dt_ms"] - expected_dt_ms) > tolerance_ms
    ]
    hardware_drops = valid_df[valid_df["block_diff"] > 1]

    # Output Summary
    print("=" * 50)
    print(f"File                   : {csv_path.name}")
    print(f"Total Frames           : {len(df)}")
    print(
        f"Target FPS             : {target_fps} FPS (Expected dt: {expected_dt_ms:.3f} ms)"
    )
    print(
        f"Measured Mean dt       : {valid_df['dt_ms'].mean():.3f} ms ({1000.0 / valid_df['dt_ms'].mean():.2f} FPS)"
    )
    print(f"Jitter (Std Dev)       : {valid_df['dt_ms'].std():.3f} ms")
    print(
        f"Min / Max dt           : {valid_df['dt_ms'].min():.3f} ms / {valid_df['dt_ms'].max():.3f} ms"
    )
    print(
        f"Timing Anomalies (>±{tolerance_ms}ms) : {len(anomalies)}"
    )
    print(f"Hardware Block Drops   : {len(hardware_drops)}")
    print("=" * 50)

    if not anomalies.empty:
        print("\n--- First 10 Timing Anomalies ---")
        cols_to_print = [
            c
            for c in ["Hardware_BlockID", "Local_UT", "dt_ms", "Status"]
            if c in df.columns
        ]
        print(anomalies[cols_to_print].head(10).to_string(index=False))
        print()

    # 3. Visualization
    if show_plot:
        plt.figure(figsize=(10, 6))

        plt.hist(
            valid_df["dt_ms"],
            bins=50,
            color="skyblue",
            edgecolor="black",
            alpha=0.75,
            label=r'Measured $\Delta t$',
        )

        plt.axvline(
            expected_dt_ms,
            color="red",
            linestyle="--",
            linewidth=2,
            label=fr'Target $\Delta t$ ({expected_dt_ms:.2f} ms)',
        )

        plt.axvline(
            expected_dt_ms - tolerance_ms,
            color="orange",
            linestyle=":",
            label=f"±{tolerance_ms} ms Tolerance",
        )
        plt.axvline(
            expected_dt_ms + tolerance_ms, color="orange", linestyle=":"
        )

        plt.title(
            fr'Frame Interval Distribution ($\Delta t$) - {csv_path.name}\nTarget: {target_fps} FPS'
        )
        plt.xlabel("Time Difference Between Frames (ms)")
        plt.ylabel("Frame Count")
        plt.grid(True, linestyle="--", alpha=0.5)
        plt.legend()
        plt.tight_layout()
        plt.show()

    return df


def main():
    parser = argparse.ArgumentParser(
        description="Compute frame timing differences and display histogram from camera CSV log."
    )

    parser.add_argument(
        "csv_file",
        type=str,
        help="Path to the CSV log file (e.g., acquisition_log.csv)",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=25.0,
        help="Expected acquisition frame rate in FPS (default: 25.0)",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=2.0,
        help="Allowed timing jitter threshold in milliseconds (default: 2.0)",
    )
    parser.add_argument(
        "--no-plot",
        action="store_true",
        help="Disable interactive histogram plotting (useful for automated scripts)",
    )

    args = parser.parse_args()

    try:
        analyze_frame_timing(
            csv_file=args.csv_file,
            target_fps=args.fps,
            tolerance_ms=args.tolerance,
            show_plot=not args.no_plot,
        )
    except Exception as err:
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
