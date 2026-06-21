import argparse
import csv
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"
RUNNER = ROOT / "run_scenario_c_adaptive.py"


def net_file_from_sumocfg(cfg_path: Path) -> Path:
    root = ET.parse(cfg_path).getroot()
    input_node = root.find("input")
    if input_node is None:
        raise ValueError(f"Missing <input> section in {cfg_path.name}")

    net_node = input_node.find("net-file")
    if net_node is None or "value" not in net_node.attrib:
        raise ValueError(f"Missing <net-file value=...> in {cfg_path.name}")

    return (ROOT / net_node.attrib["value"]).resolve()


def run_one(config: Path, end_time: int, seed: int, common_args: list[str]) -> dict:
    run_key = f"{config.stem}_seed{seed}_t{end_time}"
    tripinfo_path = RESULTS_DIR / f"{run_key}_tripinfo.xml"
    emission_path = RESULTS_DIR / f"{run_key}_emissions.xml"
    switch_log_path = RESULTS_DIR / f"{run_key}_switches.csv"
    metrics_path = RESULTS_DIR / f"{run_key}_metrics.json"

    for path in (tripinfo_path, emission_path, switch_log_path, metrics_path):
        if path.exists():
            path.unlink()

    cmd = [
        sys.executable,
        str(RUNNER),
        "--nogui",
        "--config",
        str(config),
        "--end-time",
        str(end_time),
        "--seed",
        str(seed),
        "--tripinfo-output",
        str(tripinfo_path),
        "--emission-output",
        str(emission_path),
        "--switch-log-output",
        str(switch_log_path),
        "--metrics-output",
        str(metrics_path),
    ] + common_args

    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Run failed for seed={seed} config={config.name}\n"
            f"STDOUT:\n{proc.stdout[-4000:]}\nSTDERR:\n{proc.stderr[-4000:]}"
        )

    if not metrics_path.exists() or metrics_path.stat().st_size == 0:
        raise RuntimeError(
            f"Missing/empty metrics file for seed={seed} config={config.name}: {metrics_path}\n"
            f"STDOUT:\n{proc.stdout[-4000:]}\nSTDERR:\n{proc.stderr[-4000:]}"
        )

    with open(metrics_path, "r", encoding="utf-8") as f:
        metrics = json.load(f)
    metrics["seed"] = seed
    metrics["config"] = config.name
    return metrics


def summarize(rows: list[dict], key: str) -> float:
    vals = [float(r.get(key, 0.0)) for r in rows]
    return median(vals) if vals else 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed sweep for SUMO adaptive controller.")
    parser.add_argument("--baseline-config", default="scenario_c_rl_adaptive.sumocfg")
    parser.add_argument("--candidate-config", required=True)
    parser.add_argument("--seeds", default="1,7,19,31,43")
    parser.add_argument("--end-time", type=int, default=1800)
    parser.add_argument(
        "--tag",
        default="",
        help="Optional suffix tag for output files (e.g. '10seeds_1800').",
    )
    args = parser.parse_args()

    baseline_cfg = ROOT / args.baseline_config
    candidate_cfg = ROOT / args.candidate_config
    seeds = [int(x.strip()) for x in args.seeds.split(",") if x.strip()]

    baseline_net = net_file_from_sumocfg(baseline_cfg)
    candidate_net = net_file_from_sumocfg(candidate_cfg)
    if baseline_net == candidate_net:
        raise ValueError(
            "Baseline and candidate resolve to the same net-file: "
            f"{baseline_net.name}. Adjust --baseline-config or --candidate-config."
        )

    common_args = [
        "--decision-interval", "10",
        "--min-green-time", "10",
        "--switch-threshold", "1.5",
        "--adaptive-top-k", "45",
        "--min-queue-to-act", "2",
        "--reroute-interval", "6",
        "--reroute-min-wait", "4",
        "--max-reroutes-per-edge", "20",
        "--jam-halting-threshold", "5",
        "--jam-occupancy-threshold", "25",
        "--jam-speed-ratio-threshold", "0.5",
        "--jam-priority-queue-threshold", "10",
        "--jam-priority-green-s", "48",
    ]

    baseline_rows: list[dict] = []
    candidate_rows: list[dict] = []

    print(f"Running baseline {baseline_cfg.name} for seeds {seeds}")
    for seed in seeds:
        baseline_rows.append(run_one(baseline_cfg, args.end_time, seed, common_args))

    print(f"Running candidate {candidate_cfg.name} for seeds {seeds}")
    for seed in seeds:
        candidate_rows.append(run_one(candidate_cfg, args.end_time, seed, common_args))

    suffix = f"_{args.tag}" if args.tag else ""
    sweep_csv = RESULTS_DIR / f"seed_sweep_results{suffix}.csv"
    with open(sweep_csv, "w", newline="", encoding="utf-8") as f:
        fieldnames = sorted({k for row in (baseline_rows + candidate_rows) for k in row.keys()})
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in baseline_rows + candidate_rows:
            writer.writerow(row)

    summary = {
        "baseline_config": baseline_cfg.name,
        "candidate_config": candidate_cfg.name,
        "seeds": seeds,
        "baseline_median": {
            "throughput": summarize(baseline_rows, "throughput"),
            "avg_delay_s": summarize(baseline_rows, "avg_delay_s"),
            "avg_waiting_time_s": summarize(baseline_rows, "avg_waiting_time_s"),
            "avg_stops": summarize(baseline_rows, "avg_stops"),
        },
        "candidate_median": {
            "throughput": summarize(candidate_rows, "throughput"),
            "avg_delay_s": summarize(candidate_rows, "avg_delay_s"),
            "avg_waiting_time_s": summarize(candidate_rows, "avg_waiting_time_s"),
            "avg_stops": summarize(candidate_rows, "avg_stops"),
        },
    }

    summary_json = RESULTS_DIR / f"seed_sweep_summary{suffix}.json"
    with open(summary_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(f"Wrote: {sweep_csv}")
    print(f"Wrote: {summary_json}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
