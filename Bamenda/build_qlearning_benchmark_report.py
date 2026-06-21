"""
Build a concise benchmark report for adaptive vs trained Q-learning results.

Outputs in results/:
- qlearning_benchmark_report.csv
- qlearning_benchmark_report.md
"""

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


def find_latest_summary(results_dir: Path) -> Path:
    candidates = sorted(
        results_dir.glob("qlearning_train_then_compare*_summary.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(
            "No qlearning_train_then_compare*_summary.json files found in results/."
        )
    return candidates[0]


def pct_change(baseline: float, candidate: float) -> str:
    if baseline == 0:
        return "N/A"
    return f"{((candidate - baseline) / baseline) * 100:+.2f}%"


def fmt(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}"


def build_rows(summary: dict) -> list[dict[str, str]]:
    a = summary.get("adaptive_median", {})
    q = summary.get("qlearning_median", {})

    metrics = [
        ("throughput", "Throughput (vehicles)", True),
        ("avg_delay_s", "Average Delay (s)", False),
        ("avg_waiting_time_s", "Average Waiting Time (s)", False),
        ("avg_stops", "Average Stops", False),
        ("total_co2_mg", "Total CO2 (mg)", False),
    ]

    rows: list[dict[str, str]] = []
    for key, label, higher_better in metrics:
        base = float(a.get(key, 0.0))
        cand = float(q.get(key, 0.0))
        delta = cand - base

        if higher_better:
            verdict = "Improved" if delta > 0 else ("No Change" if delta == 0 else "Worse")
        else:
            verdict = "Improved" if delta < 0 else ("No Change" if delta == 0 else "Worse")

        rows.append(
            {
                "metric": label,
                "adaptive_median": fmt(base),
                "qlearning_median": fmt(cand),
                "abs_delta_candidate_minus_baseline": fmt(delta),
                "pct_delta": pct_change(base, cand),
                "verdict": verdict,
            }
        )

    return rows


def write_csv(rows: list[dict[str, str]], out_csv: Path) -> None:
    fields = [
        "metric",
        "adaptive_median",
        "qlearning_median",
        "abs_delta_candidate_minus_baseline",
        "pct_delta",
        "verdict",
    ]
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_markdown(summary: dict, rows: list[dict[str, str]], out_md: Path, source_name: str) -> None:
    train_seeds = summary.get("train_seeds", [])
    eval_seeds = summary.get("eval_seeds", [])
    train_end = summary.get("train_end_time", "")
    eval_end = summary.get("eval_end_time", "")

    lines = []
    lines.append("## Adaptive vs Trained Q-learning Benchmark")
    lines.append("")
    lines.append(f"Source summary: {source_name}")
    lines.append(f"Train seeds: {train_seeds} at {train_end} steps")
    lines.append(f"Eval seeds: {eval_seeds} at {eval_end} steps")
    lines.append("")
    lines.append("| Metric | Adaptive Median | Q-learning Median | Delta (Q - A) | % Delta | Verdict |")
    lines.append("| --- | ---: | ---: | ---: | ---: | --- |")

    for row in rows:
        lines.append(
            f"| {row['metric']} | {row['adaptive_median']} | {row['qlearning_median']} | "
            f"{row['abs_delta_candidate_minus_baseline']} | {row['pct_delta']} | {row['verdict']} |"
        )

    lines.append("")
    lines.append("Interpretation:")
    lines.append("- Higher throughput is better.")
    lines.append("- Lower delay, waiting time, stops, and CO2 are better.")

    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build benchmark report for trained Q-learning runs.")
    parser.add_argument(
        "--summary-json",
        default="",
        help="Optional path to qlearning_train_then_compare summary JSON. Defaults to latest.",
    )
    parser.add_argument(
        "--out-prefix",
        default="qlearning_benchmark_report",
        help="Output file prefix in results directory.",
    )
    args = parser.parse_args()

    if args.summary_json.strip():
        summary_path = Path(args.summary_json)
    else:
        summary_path = find_latest_summary(RESULTS)

    if not summary_path.exists():
        raise FileNotFoundError(f"Summary file not found: {summary_path}")

    with open(summary_path, "r", encoding="utf-8") as f:
        summary = json.load(f)

    rows = build_rows(summary)

    out_csv = RESULTS / f"{args.out_prefix}.csv"
    out_md = RESULTS / f"{args.out_prefix}.md"

    write_csv(rows, out_csv)
    write_markdown(summary, rows, out_md, summary_path.name)

    print("Q-learning benchmark report generated")
    print(f"Summary input: {summary_path}")
    print(f"CSV output:    {out_csv}")
    print(f"MD output:     {out_md}")


if __name__ == "__main__":
    main()
