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
ADAPTIVE_RUNNER = ROOT / "run_scenario_c_adaptive.py"
QLEARNING_RUNNER = ROOT / "run_scenario_c_qlearning.py"


def parse_seed_list(raw: str) -> list[int]:
    seeds = [int(x.strip()) for x in raw.split(",") if x.strip()]
    if not seeds:
        raise ValueError("Seed list cannot be empty.")
    return seeds


def net_file_from_sumocfg(cfg_path: Path) -> Path:
    root = ET.parse(cfg_path).getroot()
    input_node = root.find("input")
    if input_node is None:
        raise ValueError(f"Missing <input> section in {cfg_path.name}")

    net_node = input_node.find("net-file")
    if net_node is None or "value" not in net_node.attrib:
        raise ValueError(f"Missing <net-file value=...> in {cfg_path.name}")

    return (ROOT / net_node.attrib["value"]).resolve()


def run_command(cmd: list[str]) -> None:
    completed = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(
            "Command failed\n"
            + " ".join(cmd)
            + "\nSTDOUT:\n"
            + completed.stdout[-4000:]
            + "\nSTDERR:\n"
            + completed.stderr[-4000:]
        )


def run_adaptive_eval(
    config: Path,
    seed: int,
    end_time: int,
    metrics_path: Path,
    switch_log_path: Path,
    tripinfo_path: Path,
    emission_path: Path,
) -> dict:
    cmd = [
        sys.executable,
        str(ADAPTIVE_RUNNER),
        "--nogui",
        "--config",
        str(config),
        "--seed",
        str(seed),
        "--end-time",
        str(end_time),
        "--tripinfo-output",
        str(tripinfo_path),
        "--emission-output",
        str(emission_path),
        "--switch-log-output",
        str(switch_log_path),
        "--metrics-output",
        str(metrics_path),
    ]
    run_command(cmd)

    with open(metrics_path, "r", encoding="utf-8") as f:
        metrics = json.load(f)
    metrics["seed"] = seed
    metrics["controller"] = "adaptive"
    return metrics


def run_qlearning_train_or_eval(
    config: Path,
    seed: int,
    end_time: int,
    policy_path: Path,
    metrics_path: Path,
    switch_log_path: Path,
    tripinfo_path: Path,
    emission_path: Path,
    alpha: float,
    gamma: float,
    epsilon_start: float,
    epsilon_min: float,
    epsilon_decay: float,
) -> dict:
    cmd = [
        sys.executable,
        str(QLEARNING_RUNNER),
        "--nogui",
        "--config",
        str(config),
        "--seed",
        str(seed),
        "--end-time",
        str(end_time),
        "--tripinfo-output",
        str(tripinfo_path),
        "--emission-output",
        str(emission_path),
        "--switch-log-output",
        str(switch_log_path),
        "--metrics-output",
        str(metrics_path),
        "--policy-path",
        str(policy_path),
        "--alpha",
        str(alpha),
        "--gamma",
        str(gamma),
        "--epsilon-start",
        str(epsilon_start),
        "--epsilon-min",
        str(epsilon_min),
        "--epsilon-decay",
        str(epsilon_decay),
        "--live-metrics-output",
        "",
    ]
    run_command(cmd)

    with open(metrics_path, "r", encoding="utf-8") as f:
        metrics = json.load(f)
    metrics["seed"] = seed
    metrics["controller"] = "qlearning"
    return metrics


def safe_float(row: dict, key: str) -> float:
    value = row.get(key, 0.0)
    return float(value) if isinstance(value, (int, float)) else 0.0


def median_by(rows: list[dict], key: str) -> float:
    vals = [safe_float(r, key) for r in rows]
    return median(vals) if vals else 0.0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train Q-learning policy across seeds, then compare adaptive vs trained Q-learning."
    )
    parser.add_argument("--baseline-config", default="scenario_c_rl_controlled.sumocfg")
    parser.add_argument("--candidate-config", default="scenario_c_rl_surgical.sumocfg")
    parser.add_argument("--train-seeds", default="1,7,17")
    parser.add_argument("--eval-seeds", default="17")
    parser.add_argument("--train-end-time", type=int, default=600)
    parser.add_argument("--eval-end-time", type=int, default=1800)
    parser.add_argument("--tag", default="")
    parser.add_argument("--results-dir", default=str(RESULTS_DIR))
    parser.add_argument(
        "--policy-path",
        default=str(RESULTS_DIR / "qlearning_policy_train_then_compare.json"),
    )

    parser.add_argument("--alpha", type=float, default=0.15)
    parser.add_argument("--gamma", type=float, default=0.92)
    parser.add_argument("--epsilon-start", type=float, default=0.30)
    parser.add_argument("--epsilon-min", type=float, default=0.03)
    parser.add_argument("--epsilon-decay", type=float, default=0.999)

    args = parser.parse_args()

    train_seeds = parse_seed_list(args.train_seeds)
    eval_seeds = parse_seed_list(args.eval_seeds)
    results_dir = Path(args.results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    baseline_cfg = ROOT / args.baseline_config
    candidate_cfg = ROOT / args.candidate_config

    baseline_net = net_file_from_sumocfg(baseline_cfg)
    candidate_net = net_file_from_sumocfg(candidate_cfg)
    if baseline_net == candidate_net:
        raise ValueError(
            "Baseline and candidate resolve to the same net-file: "
            f"{baseline_net.name}. Use different configs."
        )

    policy_path = Path(args.policy_path)
    policy_path.parent.mkdir(parents=True, exist_ok=True)

    if args.tag.strip():
        tag = args.tag.strip()
    else:
        tag = f"tr{args.train_end_time}_ev{args.eval_end_time}_{len(train_seeds)}train_{len(eval_seeds)}eval"

    print(f"Training Q-learning policy on seeds: {train_seeds}")
    for seed in train_seeds:
        run_key = f"qlearning_train_seed{seed}_t{args.train_end_time}_{tag}"
        run_qlearning_train_or_eval(
            config=candidate_cfg,
            seed=seed,
            end_time=args.train_end_time,
            policy_path=policy_path,
            metrics_path=results_dir / f"{run_key}_metrics.json",
            switch_log_path=results_dir / f"{run_key}_switches.csv",
            tripinfo_path=results_dir / f"{run_key}_tripinfo.xml",
            emission_path=results_dir / f"{run_key}_emissions.xml",
            alpha=args.alpha,
            gamma=args.gamma,
            epsilon_start=args.epsilon_start,
            epsilon_min=args.epsilon_min,
            epsilon_decay=args.epsilon_decay,
        )

    print(f"Evaluating adaptive vs trained Q-learning on seeds: {eval_seeds}")
    adaptive_rows: list[dict] = []
    qlearning_rows: list[dict] = []

    for seed in eval_seeds:
        base_key = f"adaptive_eval_seed{seed}_t{args.eval_end_time}_{tag}"
        rl_key = f"qlearning_eval_seed{seed}_t{args.eval_end_time}_{tag}"

        adaptive_rows.append(
            run_adaptive_eval(
                config=baseline_cfg,
                seed=seed,
                end_time=args.eval_end_time,
                metrics_path=results_dir / f"{base_key}_metrics.json",
                switch_log_path=results_dir / f"{base_key}_switches.csv",
                tripinfo_path=results_dir / f"{base_key}_tripinfo.xml",
                emission_path=results_dir / f"{base_key}_emissions.xml",
            )
        )

        qlearning_rows.append(
            run_qlearning_train_or_eval(
                config=candidate_cfg,
                seed=seed,
                end_time=args.eval_end_time,
                policy_path=policy_path,
                metrics_path=results_dir / f"{rl_key}_metrics.json",
                switch_log_path=results_dir / f"{rl_key}_switches.csv",
                tripinfo_path=results_dir / f"{rl_key}_tripinfo.xml",
                emission_path=results_dir / f"{rl_key}_emissions.xml",
                alpha=args.alpha,
                gamma=args.gamma,
                epsilon_start=args.epsilon_start,
                epsilon_min=args.epsilon_min,
                epsilon_decay=args.epsilon_decay,
            )
        )

    results_csv = results_dir / f"qlearning_train_then_compare_{tag}_results.csv"
    with open(results_csv, "w", newline="", encoding="utf-8") as f:
        fieldnames = sorted({k for row in (adaptive_rows + qlearning_rows) for k in row.keys()})
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in adaptive_rows + qlearning_rows:
            writer.writerow(row)

    summary = {
        "baseline_config": baseline_cfg.name,
        "candidate_config": candidate_cfg.name,
        "policy_path": str(policy_path),
        "train_seeds": train_seeds,
        "eval_seeds": eval_seeds,
        "train_end_time": args.train_end_time,
        "eval_end_time": args.eval_end_time,
        "adaptive_median": {
            "throughput": median_by(adaptive_rows, "throughput"),
            "avg_delay_s": median_by(adaptive_rows, "avg_delay_s"),
            "avg_waiting_time_s": median_by(adaptive_rows, "avg_waiting_time_s"),
            "avg_stops": median_by(adaptive_rows, "avg_stops"),
            "total_co2_mg": median_by(adaptive_rows, "total_co2_mg"),
        },
        "qlearning_median": {
            "throughput": median_by(qlearning_rows, "throughput"),
            "avg_delay_s": median_by(qlearning_rows, "avg_delay_s"),
            "avg_waiting_time_s": median_by(qlearning_rows, "avg_waiting_time_s"),
            "avg_stops": median_by(qlearning_rows, "avg_stops"),
            "total_co2_mg": median_by(qlearning_rows, "total_co2_mg"),
        },
    }

    summary["delta_candidate_minus_baseline"] = {
        "throughput": summary["qlearning_median"]["throughput"] - summary["adaptive_median"]["throughput"],
        "avg_delay_s": summary["qlearning_median"]["avg_delay_s"] - summary["adaptive_median"]["avg_delay_s"],
        "avg_waiting_time_s": summary["qlearning_median"]["avg_waiting_time_s"] - summary["adaptive_median"]["avg_waiting_time_s"],
        "avg_stops": summary["qlearning_median"]["avg_stops"] - summary["adaptive_median"]["avg_stops"],
        "total_co2_mg": summary["qlearning_median"]["total_co2_mg"] - summary["adaptive_median"]["total_co2_mg"],
    }

    summary_json = results_dir / f"qlearning_train_then_compare_{tag}_summary.json"
    with open(summary_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print("Train-then-compare complete")
    print(f"Results CSV: {results_csv}")
    print(f"Summary JSON: {summary_json}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
