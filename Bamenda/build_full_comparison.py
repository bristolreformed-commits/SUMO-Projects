import argparse
import csv
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"

BASELINE_JSON = RESULTS_DIR / "baseline_comparison.json"
SCENARIO_C_JSON = RESULTS_DIR / "scenario_c_rl_adaptive_metrics.json"
SCENARIO_C_SWEEP_SUMMARY = RESULTS_DIR / "seed_sweep_summary_surgical6_fix_5seeds_1800_20260513.json"
SCENARIO_C_SWEEP_RESULTS = RESULTS_DIR / "seed_sweep_results_surgical6_fix_5seeds_1800_20260513.csv"
OUT_JSON = RESULTS_DIR / "full_comparison.json"
OUT_CSV = RESULTS_DIR / "full_comparison.csv"


def load_json(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Missing required file: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_candidate_median_from_sweep(summary_path: Path, results_csv_path: Path) -> dict:
    summary = load_json(summary_path)

    if not results_csv_path.exists():
        raise FileNotFoundError(f"Missing required file: {results_csv_path}")

    co2_values = []
    with open(results_csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("config") == summary["candidate_config"]:
                co2_values.append(float(row["total_co2_mg"]))

    if not co2_values:
        raise ValueError(
            "Seed sweep results did not contain candidate rows for "
            f"{summary['candidate_config']}"
        )

    return {
        **summary["candidate_median"],
        "total_co2_mg": median(co2_values),
        "source": "seed_sweep_candidate_median",
        "source_summary": summary_path.name,
        "source_results_csv": results_csv_path.name,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the full A/B/C comparison report.")
    parser.add_argument("--baseline-json", default=str(BASELINE_JSON))
    parser.add_argument("--scenario-c-json", default=str(SCENARIO_C_JSON))
    parser.add_argument("--scenario-c-sweep-summary", default=str(SCENARIO_C_SWEEP_SUMMARY))
    parser.add_argument("--scenario-c-sweep-results", default=str(SCENARIO_C_SWEEP_RESULTS))
    args = parser.parse_args()

    baseline = load_json(Path(args.baseline_json))

    sweep_summary = Path(args.scenario_c_sweep_summary)
    sweep_results = Path(args.scenario_c_sweep_results)
    if sweep_summary.exists() and sweep_results.exists():
        scenario_c = load_candidate_median_from_sweep(sweep_summary, sweep_results)
    else:
        scenario_c = load_json(Path(args.scenario_c_json))

    combined = {
        "scenario_a_no_control": baseline["scenario_a_no_control"],
        "scenario_b_fixed_time": baseline["scenario_b_fixed_time"],
        "scenario_c_rl_surgical": scenario_c,
    }

    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(combined, f, indent=2)

    fieldnames = [
        "scenario",
        "throughput",
        "avg_delay_s",
        "avg_waiting_time_s",
        "avg_stops",
        "total_co2_mg",
    ]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for scenario, metrics in combined.items():
            row = {"scenario": scenario}
            row.update({k: v for k, v in metrics.items() if k in fieldnames})
            writer.writerow(row)

    print("Full A/B/C comparison built")
    print(f"JSON: {OUT_JSON}")
    print(f"CSV:  {OUT_CSV}")


if __name__ == "__main__":
    main()
