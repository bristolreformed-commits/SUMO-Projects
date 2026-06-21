import argparse
import csv
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"

SCENARIOS = {
    "scenario_a_no_control": "scenario_a_no_control.sumocfg",
    "scenario_b_fixed_time": "scenario_b_fixed_time.sumocfg",
}


def run_sumo(scenario_name: str, cfg_file: str, end_time: int | None = None, seed: int | None = None) -> tuple[Path, Path]:
    RESULTS_DIR.mkdir(exist_ok=True)
    suffix = f"_seed{seed}" if seed is not None else ""
    tripinfo_path = RESULTS_DIR / f"{scenario_name}{suffix}_tripinfo.xml"
    emission_path = RESULTS_DIR / f"{scenario_name}{suffix}_emissions.xml"

    cmd = [
        "sumo",
        "-c",
        str(ROOT / cfg_file),
        "--tripinfo-output",
        str(tripinfo_path),
        "--emission-output",
        str(emission_path),
        "--duration-log.disable",
        "true",
        "--no-step-log",
        "true",
    ]

    if end_time is not None:
        cmd.extend(["--end", str(end_time)])
    if seed is not None:
        cmd.extend(["--seed", str(seed)])

    completed = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(
            f"SUMO failed for {scenario_name}\n"
            f"Return code: {completed.returncode}\n"
            f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
        )

    return tripinfo_path, emission_path


def parse_tripinfo(tripinfo_path: Path) -> dict:
    root = ET.parse(tripinfo_path).getroot()
    trips = root.findall("tripinfo")

    if not trips:
        return {
            "throughput": 0,
            "avg_delay_s": 0.0,
            "avg_waiting_time_s": 0.0,
            "avg_stops": 0.0,
        }

    total_time_loss = 0.0
    total_waiting_time = 0.0
    total_waiting_count = 0.0

    for t in trips:
        total_time_loss += float(t.attrib.get("timeLoss", 0.0))
        total_waiting_time += float(t.attrib.get("waitingTime", 0.0))
        total_waiting_count += float(t.attrib.get("waitingCount", 0.0))

    n = len(trips)
    return {
        "throughput": n,
        "avg_delay_s": total_time_loss / n,
        "avg_waiting_time_s": total_waiting_time / n,
        "avg_stops": total_waiting_count / n,
    }


def parse_emissions(emission_path: Path) -> dict:
    root = ET.parse(emission_path).getroot()
    total_co2 = 0.0

    for ts in root.findall("timestep"):
        for veh in ts.findall("vehicle"):
            total_co2 += float(veh.attrib.get("CO2", 0.0))

    return {"total_co2_mg": total_co2}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run baseline A/B SUMO comparison.")
    parser.add_argument(
        "--end-time",
        type=int,
        default=None,
        help="Optional simulation end time override passed to SUMO.",
    )
    parser.add_argument(
        "--seeds",
        default="1,7,17,29,43",
        help="Comma-separated list of random seeds to run for each scenario. Median is reported.",
    )
    args = parser.parse_args()

    seeds = [int(s.strip()) for s in args.seeds.split(",") if s.strip()]
    all_metrics: dict = {}

    for scenario_name, cfg in SCENARIOS.items():
        per_seed: list[dict] = []
        for seed in seeds:
            tripinfo_path, emission_path = run_sumo(scenario_name, cfg, end_time=args.end_time, seed=seed)
            m = parse_tripinfo(tripinfo_path)
            m.update(parse_emissions(emission_path))
            m["seed"] = seed
            per_seed.append(m)
            print(f"  {scenario_name} seed={seed}: throughput={m['throughput']}, avg_delay={m['avg_delay_s']:.1f}s")

        numeric_keys = ["throughput", "avg_delay_s", "avg_waiting_time_s", "avg_stops", "total_co2_mg"]
        all_metrics[scenario_name] = {
            k: median([r[k] for r in per_seed])
            for k in numeric_keys
        }
        all_metrics[scenario_name]["seeds"] = seeds
        all_metrics[scenario_name]["n_seeds"] = len(seeds)

    json_path = RESULTS_DIR / "baseline_comparison.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(all_metrics, f, indent=2)

    csv_path = RESULTS_DIR / "baseline_comparison.csv"
    fieldnames = [
        "scenario",
        "throughput",
        "avg_delay_s",
        "avg_waiting_time_s",
        "avg_stops",
        "total_co2_mg",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for scenario_name, metrics in all_metrics.items():
            row = {"scenario": scenario_name}
            row.update({k: v for k, v in metrics.items() if k in fieldnames})
            writer.writerow(row)

    print("Comparison complete.")
    print(f"JSON: {json_path}")
    print(f"CSV:  {csv_path}")


if __name__ == "__main__":
    main()
