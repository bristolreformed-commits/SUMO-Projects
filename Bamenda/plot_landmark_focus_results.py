import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"
DEFAULT_MAPPING = RESULTS_DIR / "landmark_focus_tls_mapping.csv"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build per-landmark plots from landmark-focused hotspot report")
    parser.add_argument("--report-csv", type=Path, required=True)
    parser.add_argument("--mapping-csv", type=Path, default=DEFAULT_MAPPING)
    parser.add_argument("--output-prefix", type=str, default="landmark_focus_main")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.report_csv.exists():
        raise FileNotFoundError(f"Missing report CSV: {args.report_csv}")
    if not args.mapping_csv.exists():
        raise FileNotFoundError(f"Missing mapping CSV: {args.mapping_csv}")

    report_df = pd.read_csv(args.report_csv)
    mapping_df = pd.read_csv(args.mapping_csv)

    if report_df.empty:
        raise RuntimeError("Report CSV is empty")

    label_map = {
        str(row["nearest_tls_id"]): str(row["landmark"])
        for _, row in mapping_df.iterrows()
    }

    report_df["tls_id"] = report_df["tls_id"].astype(str)
    report_df["landmark"] = report_df["tls_id"].map(label_map).fillna(report_df["tls_id"])

    out_dir = RESULTS_DIR / "landmark_focus_plots"
    out_dir.mkdir(parents=True, exist_ok=True)

    metrics = ["pressure", "max_lane_q", "gain"]

    for metric in metrics:
        if metric not in report_df.columns:
            continue
        plt.figure(figsize=(11, 5.5))
        for landmark, group in report_df.groupby("landmark"):
            g = group.sort_values("step")
            plt.plot(g["step"], g[metric], label=landmark)
        plt.title(f"Landmark Focus: {metric} over time")
        plt.xlabel("Simulation step")
        plt.ylabel(metric)
        plt.grid(True, linestyle="--", alpha=0.35)
        plt.legend(fontsize=8)
        plt.tight_layout()
        out_path = out_dir / f"{args.output_prefix}_{metric}_timeseries.png"
        plt.savefig(out_path, dpi=160)
        plt.close()
        print(f"Wrote {out_path}")

    summary = report_df.groupby(["tls_id", "landmark"], as_index=False).agg(
        pressure_mean=("pressure", "mean"),
        pressure_max=("pressure", "max"),
        max_lane_q_mean=("max_lane_q", "mean"),
        max_lane_q_max=("max_lane_q", "max"),
        gain_mean=("gain", "mean"),
        gain_max=("gain", "max"),
        active_ratio=("active", "mean"),
    )
    summary = summary.sort_values(["pressure_max", "max_lane_q_max"], ascending=False)

    summary_csv = RESULTS_DIR / f"{args.output_prefix}_landmark_summary.csv"
    summary.to_csv(summary_csv, index=False)
    print(f"Wrote {summary_csv}")


if __name__ == "__main__":
    main()
