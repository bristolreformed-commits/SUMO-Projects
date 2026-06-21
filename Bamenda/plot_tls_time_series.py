import sys
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt

# Usage: python plot_tls_time_series.py <hotspot_report.csv> <output_dir>

def plot_tls_time_series(csv_path, output_dir):
    df = pd.read_csv(csv_path)
    if 'tls_id' not in df.columns or 'step' not in df.columns:
        print(f"Missing required columns in {csv_path}")
        return
    tls_ids = df['tls_id'].unique()
    metrics = ['pressure', 'max_lane_q', 'gain']
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    for tls in tls_ids:
        tls_df = df[df['tls_id'] == tls]
        for metric in metrics:
            if metric in tls_df.columns:
                plt.figure(figsize=(10, 4))
                plt.plot(tls_df['step'], tls_df[metric], label=metric)
                plt.title(f'TLS {tls} - {metric} over time')
                plt.xlabel('Step')
                plt.ylabel(metric)
                plt.grid(True, linestyle='--', alpha=0.5)
                plt.tight_layout()
                outname = output_dir / f'tls_{tls}_{metric}_timeseries.png'
                plt.savefig(outname, dpi=120)
                plt.close()
                print(f"Saved {outname}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python plot_tls_time_series.py <hotspot_report.csv> <output_dir>")
        sys.exit(1)
    plot_tls_time_series(sys.argv[1], sys.argv[2])
