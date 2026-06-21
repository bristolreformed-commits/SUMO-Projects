import argparse
import datetime as dt
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


def run_step(args: list[str], title: str) -> None:
    print(f"\n=== {title} ===")
    print(" ".join(args))
    completed = subprocess.run(args, cwd=ROOT, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"Step failed ({title}) with exit code {completed.returncode}")


def default_tag(end_time: int) -> str:
    stamp = dt.datetime.now().strftime("%Y%m%d")
    return f"surgical6_fix_5seeds_{end_time}_{stamp}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run full Bamenda A/B/C evaluation pipeline.")
    parser.add_argument("--end-time", type=int, default=1800)
    parser.add_argument("--seeds", default="1,7,17,29,43")
    parser.add_argument("--tag", default="")
    parser.add_argument(
        "--skip-baseline",
        action="store_true",
        help="Skip Scenario A/B baseline rerun (uses existing baseline_comparison files).",
    )
    args = parser.parse_args()

    tag = args.tag.strip() or default_tag(args.end_time)
    py = sys.executable

    run_step([py, str(ROOT / "build_surgical_variant.py")], "Build surgical net")

    if not args.skip_baseline:
        run_step(
            [py, str(ROOT / "run_baseline_comparison.py"), "--end-time", str(args.end_time)],
            "Run Scenario A/B baseline comparison",
        )

    run_step(
        [
            py,
            str(ROOT / "run_seed_sweep.py"),
            "--baseline-config",
            "scenario_c_rl_adaptive.sumocfg",
            "--candidate-config",
            "scenario_c_rl_surgical.sumocfg",
            "--seeds",
            args.seeds,
            "--end-time",
            str(args.end_time),
            "--tag",
            tag,
        ],
        "Run Scenario C seed sweep",
    )

    summary = RESULTS / f"seed_sweep_summary_{tag}.json"
    results_csv = RESULTS / f"seed_sweep_results_{tag}.csv"

    run_step(
        [
            py,
            str(ROOT / "build_full_comparison.py"),
            "--scenario-c-sweep-summary",
            str(summary),
            "--scenario-c-sweep-results",
            str(results_csv),
        ],
        "Build full comparison",
    )

    run_step([py, str(ROOT / "build_improvement_table.py")], "Build improvement table")
    run_step([py, str(ROOT / "plot_full_comparison.py")], "Build comparison plots")

    print("\nPipeline complete.")
    print(f"Sweep summary: {summary}")
    print(f"Sweep results: {results_csv}")
    print(f"Comparison JSON: {RESULTS / 'full_comparison.json'}")
    print(f"Improvement MD: {RESULTS / 'improvement_table.md'}")


if __name__ == "__main__":
    main()
