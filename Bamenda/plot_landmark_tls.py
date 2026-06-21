import sys
import pandas as pd
import matplotlib.pyplot as plt
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAPPING_CSV = ROOT / "results" / "landmark_focus_tls_mapping.csv"

def load_landmark_tls_map(mapping_csv: Path) -> dict:
    """Load landmark -> nearest_tls_id from the mapping CSV if available."""
    if mapping_csv.exists():
        df = pd.read_csv(mapping_csv)
        if "landmark" in df.columns and "nearest_tls_id" in df.columns:
            return dict(zip(df["landmark"].astype(str), df["nearest_tls_id"].astype(str)))
    # Fallback hardcoded map (correct TLS IDs from landmark_focus_tls_mapping.csv)
    return {
        "Hospital roundabout": "5763541811",
        "Food market road": "4056359872",
        "City chemist roundabout": "1088185715",
        "Finance junction": "3296784706",
        "Commercial avenue": "3294833085",
        "Savannah junction": "4451625401",
        "Ngeng junction": "3749926828",
        "Vetinary junction": "3295004874",
    }

# Usage: python plot_landmark_tls.py <hotspot_report.csv> <output_dir>
def plot_landmarks(csv_path, output_dir):
    df = pd.read_csv(csv_path)
    if 'tls_id' not in df.columns or 'step' not in df.columns:
        print(f"Missing required columns in {csv_path}")
        return
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    landmarks = load_landmark_tls_map(MAPPING_CSV)
    for name, tls_id in landmarks.items():
        tls_df = df[df['tls_id'].astype(str) == str(tls_id)]
        if tls_df.empty:
            print(f"No data for {name} (tls_id={tls_id}) — junction not monitored in this run")
            continue
        for metric in ['pressure', 'max_lane_q', 'gain']:
            if metric in tls_df.columns:
                plt.figure(figsize=(10, 4))
                plt.plot(tls_df['step'], tls_df[metric], label=metric)
                plt.title(f'{name} — {metric.replace("_", " ").title()} over time')
                plt.xlabel('Simulation Step (seconds)')
                plt.ylabel(metric.replace("_", " ").title())
                plt.grid(True, linestyle='--', alpha=0.5)
                plt.tight_layout()
                outname = output_dir / f'landmark_{name.replace(" ", "_")}_{metric}_timeseries.png'
                plt.savefig(outname, dpi=120)
                plt.close()
                print(f"Saved {outname}")

if __name__ == "__main__":
    from pathlib import Path
    if len(sys.argv) < 3:
        print("Usage: python plot_landmark_tls.py <hotspot_report.csv> <output_dir>")
        sys.exit(1)
    plot_landmarks(sys.argv[1], sys.argv[2])
