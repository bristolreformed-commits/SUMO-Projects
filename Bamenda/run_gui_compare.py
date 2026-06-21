import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNNER_ADAPTIVE = ROOT / "run_scenario_c_adaptive.py"
RUNNER_QLEARNING = ROOT / "run_scenario_c_qlearning.py"


def build_common_args(args: argparse.Namespace, controller: str, live_metrics_output: str) -> list[str]:
    common = [
        "--seed", str(args.seed),
        "--end-time", str(args.end_time),
        "--decision-interval", str(args.decision_interval),
        "--min-green-time", str(args.min_green_time),
        "--adaptive-top-k", str(args.adaptive_top_k),
        "--min-queue-to-act", str(args.min_queue_to_act),
        "--reroute-interval", str(args.reroute_interval),
        "--reroute-min-wait", str(args.reroute_min_wait),
        "--max-reroutes-per-edge", str(args.max_reroutes_per_edge),
        "--jam-halting-threshold", str(args.jam_halting_threshold),
        "--jam-occupancy-threshold", str(args.jam_occupancy_threshold),
        "--jam-speed-ratio-threshold", str(args.jam_speed_ratio_threshold),
        "--step-delay-ms", str(args.step_delay_ms),
        "--live-metrics-output", live_metrics_output,
        "--live-metrics-interval", str(args.live_metrics_interval),
    ]

    if controller == "adaptive":
        common.extend(
            [
                "--switch-threshold", str(args.switch_threshold),
                "--jam-priority-queue-threshold", str(args.jam_priority_queue_threshold),
                "--jam-priority-green-s", str(args.jam_priority_green_s),
                "--focus-mode", args.focus_mode,
                "--focus-hotspot-interval", str(args.focus_hotspot_interval),
                "--focus-every-n-switches", str(args.focus_every_n_switches),
                "--focus-min-pressure", str(args.focus_min_pressure),
                "--focus-zoom", str(args.focus_zoom),
            ]
        )
        if args.auto_focus_switches:
            common.append("--auto-focus-switches")
        if args.enable_spillback_blocking:
            common.append("--enable-spillback-blocking")
        if args.enable_neighbor_coordination:
            common.append("--enable-neighbor-coordination")
        if args.enable_corridor_metering:
            common.append("--enable-corridor-metering")
        if args.tls_ids:
            common.extend(["--tls-ids", args.tls_ids])
        if args.log_events:
            common.append("--log-events")
    else:
        common.extend(
            [
                "--alpha", str(args.alpha),
                "--gamma", str(args.gamma),
                "--epsilon-start", str(args.epsilon_start),
                "--epsilon-min", str(args.epsilon_min),
                "--epsilon-decay", str(args.epsilon_decay),
            ]
        )

    return common


def run_case(
    label: str,
    controller: str,
    runner_path: Path,
    config: str,
    common_args: list[str],
    policy_path: str,
    metrics_output: Path,
    switch_log_output: Path,
    tripinfo_output: Path,
    emission_output: Path,
) -> None:
    cfg_path = ROOT / config
    cmd = [
        sys.executable,
        str(runner_path),
        "--gui",
        "--config",
        str(cfg_path),
        "--metrics-output",
        str(metrics_output),
        "--switch-log-output",
        str(switch_log_output),
        "--tripinfo-output",
        str(tripinfo_output),
        "--emission-output",
        str(emission_output),
    ] + common_args

    if controller == "qlearning":
        cmd.extend(["--policy-path", policy_path])

    print("=" * 80)
    print(f"Starting GUI run: {label}")
    print(f"Controller: {controller}")
    print(f"Config: {cfg_path.name}")
    print("Command:")
    print(" ".join(cmd))
    print("=" * 80)

    completed = subprocess.run(cmd, cwd=ROOT)
    if completed.returncode != 0:
        raise RuntimeError(f"{label} failed with exit code {completed.returncode}")


def load_metrics(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_compare_artifacts(
    output_prefix: str,
    results_dir: Path,
    baseline_config: str,
    candidate_config: str,
    baseline_metrics: dict,
    candidate_metrics: dict,
) -> tuple[Path, Path]:
    compare_json = results_dir / f"{output_prefix}_compare.json"
    compare_csv = results_dir / f"{output_prefix}_compare.csv"

    metric_keys = sorted(set(baseline_metrics.keys()) | set(candidate_metrics.keys()))
    deltas: dict[str, dict[str, float]] = {}
    csv_rows: list[dict[str, object]] = []

    for key in metric_keys:
        b_val = baseline_metrics.get(key)
        c_val = candidate_metrics.get(key)
        if isinstance(b_val, (int, float)) and isinstance(c_val, (int, float)):
            abs_delta = float(c_val) - float(b_val)
            pct_delta = (abs_delta / float(b_val) * 100.0) if float(b_val) != 0 else 0.0
            deltas[key] = {
                "baseline": float(b_val),
                "candidate": float(c_val),
                "abs_delta": abs_delta,
                "pct_delta": pct_delta,
            }
            csv_rows.append(
                {
                    "metric": key,
                    "baseline": float(b_val),
                    "candidate": float(c_val),
                    "abs_delta": abs_delta,
                    "pct_delta": pct_delta,
                }
            )

    payload = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "baseline_config": baseline_config,
        "candidate_config": candidate_config,
        "baseline_metrics": baseline_metrics,
        "candidate_metrics": candidate_metrics,
        "numeric_deltas": deltas,
    }

    with open(compare_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    with open(compare_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["metric", "baseline", "candidate", "abs_delta", "pct_delta"],
        )
        writer.writeheader()
        for row in csv_rows:
            writer.writerow(row)

    return compare_json, compare_csv


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run baseline then candidate in SUMO GUI with identical settings for visual A/B comparison."
    )
    # Use a TLS-enabled baseline so hotspot focusing works in both runs.
    parser.add_argument("--baseline-config", default="scenario_c_rl_controlled.sumocfg")
    parser.add_argument("--candidate-config", default="scenario_c_rl_rowrules.sumocfg")
    parser.add_argument(
        "--baseline-controller",
        choices=["adaptive", "qlearning"],
        default="adaptive",
        help="Controller used for baseline run.",
    )
    parser.add_argument(
        "--candidate-controller",
        choices=["adaptive", "qlearning"],
        default="adaptive",
        help="Controller used for candidate run.",
    )
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--end-time", type=int, default=1800)

    parser.add_argument("--decision-interval", type=int, default=10)
    parser.add_argument("--min-green-time", type=int, default=10)
    # Balanced preemptive defaults: earlier intervention without unstable over-triggering.
    parser.add_argument("--switch-threshold", type=float, default=1.3)
    parser.add_argument("--adaptive-top-k", type=int, default=45)
    parser.add_argument("--min-queue-to-act", type=float, default=2.0)

    parser.add_argument("--reroute-interval", type=int, default=6)
    parser.add_argument("--reroute-min-wait", type=float, default=4.0)
    parser.add_argument("--max-reroutes-per-edge", type=int, default=20)
    parser.add_argument("--jam-halting-threshold", type=float, default=5.0)
    parser.add_argument("--jam-occupancy-threshold", type=float, default=25.0)
    parser.add_argument("--jam-speed-ratio-threshold", type=float, default=0.5)
    parser.add_argument("--jam-priority-queue-threshold", type=float, default=6.0)
    parser.add_argument("--jam-priority-green-s", type=int, default=55)

    parser.add_argument("--auto-focus-switches", action="store_true", default=True)
    parser.add_argument("--focus-mode", choices=["switch", "hotspot"], default="hotspot")
    parser.add_argument("--focus-hotspot-interval", type=int, default=120)
    parser.add_argument("--focus-every-n-switches", type=int, default=3)
    parser.add_argument("--focus-min-pressure", type=float, default=8.0)
    parser.add_argument("--focus-zoom", type=float, default=2500.0)
    parser.add_argument("--step-delay-ms", type=int, default=15)

    parser.add_argument("--alpha", type=float, default=0.15)
    parser.add_argument("--gamma", type=float, default=0.92)
    parser.add_argument("--epsilon-start", type=float, default=0.30)
    parser.add_argument("--epsilon-min", type=float, default=0.03)
    parser.add_argument("--epsilon-decay", type=float, default=0.999)
    parser.add_argument(
        "--baseline-policy-path",
        type=str,
        default=str(ROOT / "results" / "qlearning_policy_gui_baseline.json"),
        help="Policy file used only when baseline controller is qlearning.",
    )
    parser.add_argument(
        "--candidate-policy-path",
        type=str,
        default=str(ROOT / "results" / "qlearning_policy_gui_candidate.json"),
        help="Policy file used only when candidate controller is qlearning.",
    )

    parser.add_argument("--enable-spillback-blocking", action="store_true", default=False)
    parser.add_argument("--enable-neighbor-coordination", action="store_true", default=False)
    parser.add_argument("--enable-corridor-metering", action="store_true", default=False)
    parser.add_argument("--tls-ids", type=str, default="")
    parser.add_argument(
        "--results-dir",
        type=str,
        default=str(ROOT / "results"),
        help="Directory for per-run baseline/candidate outputs and compare summaries.",
    )
    parser.add_argument(
        "--output-prefix",
        type=str,
        default="",
        help="Optional prefix for comparison artifacts. Defaults to gui_compare_seed<seed>_t<end>_<timestamp>.",
    )
    parser.add_argument(
        "--live-metrics-output",
        type=str,
        default=str(ROOT / "results" / "live_metrics.json"),
        help="Path to live telemetry JSON used by real-time dashboards.",
    )
    parser.add_argument(
        "--live-metrics-interval",
        type=int,
        default=10,
        help="Write live telemetry every N simulation steps.",
    )
    parser.add_argument(
        "--log-events",
        action="store_true",
        help="Enable verbose per-step switch/reroute logs (can make GUI less smooth).",
    )

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    results_dir = Path(args.results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    if args.output_prefix.strip():
        output_prefix = args.output_prefix.strip()
    else:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_prefix = f"gui_compare_seed{args.seed}_t{args.end_time}_{ts}"

    baseline_metrics_path = results_dir / f"{output_prefix}_baseline_metrics.json"
    baseline_switches_path = results_dir / f"{output_prefix}_baseline_switches.csv"
    baseline_tripinfo_path = results_dir / f"{output_prefix}_baseline_tripinfo.xml"
    baseline_emissions_path = results_dir / f"{output_prefix}_baseline_emissions.xml"

    candidate_metrics_path = results_dir / f"{output_prefix}_candidate_metrics.json"
    candidate_switches_path = results_dir / f"{output_prefix}_candidate_switches.csv"
    candidate_tripinfo_path = results_dir / f"{output_prefix}_candidate_tripinfo.xml"
    candidate_emissions_path = results_dir / f"{output_prefix}_candidate_emissions.xml"

    baseline_live_metrics = str(results_dir / f"{output_prefix}_baseline_live_metrics.json")
    candidate_live_metrics = str(results_dir / f"{output_prefix}_candidate_live_metrics.json")

    baseline_runner = RUNNER_ADAPTIVE if args.baseline_controller == "adaptive" else RUNNER_QLEARNING
    candidate_runner = RUNNER_ADAPTIVE if args.candidate_controller == "adaptive" else RUNNER_QLEARNING

    baseline_common_args = build_common_args(args, args.baseline_controller, baseline_live_metrics)
    candidate_common_args = build_common_args(args, args.candidate_controller, candidate_live_metrics)

    run_case(
        "Baseline",
        args.baseline_controller,
        baseline_runner,
        args.baseline_config,
        baseline_common_args,
        args.baseline_policy_path,
        baseline_metrics_path,
        baseline_switches_path,
        baseline_tripinfo_path,
        baseline_emissions_path,
    )
    run_case(
        "Candidate",
        args.candidate_controller,
        candidate_runner,
        args.candidate_config,
        candidate_common_args,
        args.candidate_policy_path,
        candidate_metrics_path,
        candidate_switches_path,
        candidate_tripinfo_path,
        candidate_emissions_path,
    )

    baseline_metrics = load_metrics(baseline_metrics_path)
    candidate_metrics = load_metrics(candidate_metrics_path)
    compare_json, compare_csv = write_compare_artifacts(
        output_prefix=output_prefix,
        results_dir=results_dir,
        baseline_config=f"{args.baseline_config} ({args.baseline_controller})",
        candidate_config=f"{args.candidate_config} ({args.candidate_controller})",
        baseline_metrics=baseline_metrics,
        candidate_metrics=candidate_metrics,
    )

    print("Visual A/B compare complete.")
    print(f"Baseline metrics: {baseline_metrics_path}")
    print(f"Candidate metrics: {candidate_metrics_path}")
    print(f"Compare summary JSON: {compare_json}")
    print(f"Compare summary CSV: {compare_csv}")


if __name__ == "__main__":
    main()
