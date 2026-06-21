import argparse
import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"
RUNNER = ROOT / "run_scenario_c_adaptive.py"
DEFAULT_CFG = ROOT / "scenario_c_rl_landmark_focus.sumocfg"
DEFAULT_MAPPING = RESULTS_DIR / "landmark_focus_tls_mapping.csv"


def read_landmark_to_tls(mapping_csv: Path) -> tuple[dict[str, str], dict[str, str]]:
    if not mapping_csv.exists():
        raise FileNotFoundError(f"Missing mapping CSV: {mapping_csv}")

    good: dict[str, str] = {}
    review: dict[str, str] = {}
    with open(mapping_csv, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = row.get("landmark", "").strip()
            tls_id = row.get("nearest_tls_id", "").strip()
            quality = row.get("tls_mapping_quality", "good").strip().lower()
            if name and tls_id:
                if quality == "review":
                    review[name] = tls_id
                else:
                    good[name] = tls_id

    if not good and not review:
        raise RuntimeError("No landmarks found in mapping CSV")
    return good, review


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run landmark-focused adaptive scenario in SUMO")
    parser.add_argument("--config", type=Path, default=DEFAULT_CFG)
    parser.add_argument("--mapping-csv", type=Path, default=DEFAULT_MAPPING)
    parser.add_argument("--landmark", type=str, default="", help="Optional single landmark name to focus report on")
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--end-time", type=int, default=1800)
    parser.add_argument("--decision-interval", type=int, default=10)
    parser.add_argument("--min-green-time", type=int, default=10)
    parser.add_argument("--switch-threshold", type=float, default=1.3)
    parser.add_argument("--adaptive-top-k", type=int, default=45)
    parser.add_argument("--min-queue-to-act", type=float, default=2.0)
    parser.add_argument("--focus-hotspot-interval", type=int, default=120)
    parser.add_argument("--focus-min-pressure", type=float, default=8.0)
    parser.add_argument("--step-delay-ms", type=int, default=5)
    parser.add_argument("--output-prefix", type=str, default="landmark_focus")
    parser.add_argument(
        "--include-review-mappings",
        action="store_true",
        help="Include landmarks with far nearest TLS mappings (quality=review).",
    )
    parser.add_argument("--no-gui", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    good_landmark_tls, review_landmark_tls = read_landmark_to_tls(args.mapping_csv)
    landmark_tls = dict(good_landmark_tls)
    if args.include_review_mappings:
        landmark_tls.update(review_landmark_tls)

    tls_ids = sorted(set(landmark_tls.values()))
    tls_csv = ",".join(tls_ids)

    hotspot_tls = tls_ids[0]
    if args.landmark:
        for name, tid in landmark_tls.items():
            if name.lower() == args.landmark.lower():
                hotspot_tls = tid
                break

    metrics_out = RESULTS_DIR / f"{args.output_prefix}_metrics.json"
    switches_out = RESULTS_DIR / f"{args.output_prefix}_switches.csv"
    tripinfo_out = RESULTS_DIR / f"{args.output_prefix}_tripinfo.xml"
    emissions_out = RESULTS_DIR / f"{args.output_prefix}_emissions.xml"
    hotspot_out = RESULTS_DIR / f"{args.output_prefix}_hotspot_report.csv"
    live_metrics_out = RESULTS_DIR / f"{args.output_prefix}_live_metrics.json"
    vehicle_passages_out = RESULTS_DIR / f"{args.output_prefix}_vehicle_passages.csv"
    traffic_extremes_out = RESULTS_DIR / f"{args.output_prefix}_traffic_extremes.csv"

    cmd = [
        sys.executable,
        str(RUNNER),
        "--config",
        str(args.config),
        "--seed",
        str(args.seed),
        "--end-time",
        str(args.end_time),
        "--decision-interval",
        str(args.decision_interval),
        "--min-green-time",
        str(args.min_green_time),
        "--switch-threshold",
        str(args.switch_threshold),
        "--adaptive-top-k",
        str(args.adaptive_top_k),
        "--min-queue-to-act",
        str(args.min_queue_to_act),
        "--focus-hotspot-interval",
        str(args.focus_hotspot_interval),
        "--focus-min-pressure",
        str(args.focus_min_pressure),
        "--step-delay-ms",
        str(args.step_delay_ms),
        "--auto-focus-switches",
        "--focus-mode",
        "hotspot",
        "--tls-ids",
        tls_csv,
        "--hotspot-report-tls",
        hotspot_tls,
        "--hotspot-report-tls-list",
        tls_csv,
        "--hotspot-report-output",
        str(hotspot_out),
        "--metrics-output",
        str(metrics_out),
        "--switch-log-output",
        str(switches_out),
        "--vehicle-passages-output",
        str(vehicle_passages_out),
        "--traffic-extremes-output",
        str(traffic_extremes_out),
        "--traffic-extremes-top-n",
        "100",
        "--tripinfo-output",
        str(tripinfo_out),
        "--emission-output",
        str(emissions_out),
        "--live-metrics-output",
        str(live_metrics_out),
        "--live-metrics-interval",
        "20",
    ]

    if not args.no_gui:
        cmd.append("--gui")

    print("Running landmark-focused scenario")
    print(f"Good mappings: {len(good_landmark_tls)}")
    print(f"Review mappings: {len(review_landmark_tls)}")
    print(f"Using review mappings: {args.include_review_mappings}")
    print("Using TLS IDs:")
    print(tls_csv)
    print("Hotspot report TLS:", hotspot_tls)
    print("Command:")
    print(" ".join(cmd))

    completed = subprocess.run(cmd, cwd=ROOT)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
