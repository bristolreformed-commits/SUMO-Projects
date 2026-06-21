import csv
from pathlib import Path

import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"
INPUT_CSV = RESULTS_DIR / "full_comparison.csv"

SCENARIO_LABELS = {
    "scenario_a_no_control": "A: No Control",
    "scenario_b_fixed_time": "B: Fixed-Time",
    "scenario_c_rl_adaptive": "C: Surgical",
    "scenario_c_rl_surgical": "C: Surgical",
}


def load_rows(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Missing comparison file: {path}")

    rows = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(
                {
                    "scenario": row["scenario"],
                    "throughput": float(row["throughput"]),
                    "avg_delay_s": float(row["avg_delay_s"]),
                    "avg_waiting_time_s": float(row["avg_waiting_time_s"]),
                    "avg_stops": float(row["avg_stops"]),
                    "total_co2_mg": float(row["total_co2_mg"]),
                }
            )
    return rows


def save_bar(rows: list[dict], metric: str, title: str, ylabel: str, outname: str) -> None:
    labels = [SCENARIO_LABELS.get(r["scenario"], r["scenario"]) for r in rows]
    values = [r[metric] for r in rows]

    plt.figure(figsize=(8, 4.8))
    colors = ["#6C8EBF", "#D79B00", "#82B366"]
    bars = plt.bar(labels, values, color=colors) # type: ignore
    plt.title(title)
    plt.ylabel(ylabel)
    plt.grid(axis="y", linestyle="--", alpha=0.3)

    for b, v in zip(bars, values):
        plt.text(
            b.get_x() + b.get_width() / 2,
            b.get_height(),
            f"{v:.2f}",
            ha="center",
            va="bottom",
            fontsize=9,
        )

    plt.tight_layout()
    plt.savefig(RESULTS_DIR / outname, dpi=150)
    plt.close()


def main() -> None:
    rows = load_rows(INPUT_CSV)

    save_bar(
        rows,
        metric="throughput",
        title="Throughput Comparison (A/B/C)",
        ylabel="Vehicles Completed",
        outname="plot_throughput.png",
    )
    save_bar(
        rows,
        metric="avg_delay_s",
        title="Average Delay Comparison (A/B/C)",
        ylabel="Seconds",
        outname="plot_avg_delay.png",
    )
    save_bar(
        rows,
        metric="avg_waiting_time_s",
        title="Average Waiting Time Comparison (A/B/C)",
        ylabel="Seconds",
        outname="plot_avg_waiting_time.png",
    )
    save_bar(
        rows,
        metric="avg_stops",
        title="Average Stops Comparison (A/B/C)",
        ylabel="Stops per Trip",
        outname="plot_avg_stops.png",
    )
    save_bar(
        rows,
        metric="total_co2_mg",
        title="Total CO2 Comparison (A/B/C)",
        ylabel="mg",
        outname="plot_total_co2.png",
    )

    print("Plots generated in results directory")


if __name__ == "__main__":
    main()
