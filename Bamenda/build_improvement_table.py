"""
Generate Chapter 4 improvement table showing % deltas between scenarios.
Outputs:  results/improvement_table.csv
          results/improvement_table.md
"""
import json
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"

with open(RESULTS / "full_comparison.json", "r", encoding="utf-8") as f:
    data = json.load(f)

A = data["scenario_a_no_control"]
B = data["scenario_b_fixed_time"]
C = data.get("scenario_c_rl_surgical", data.get("scenario_c_rl_adaptive"))

if C is None:
    raise KeyError("Missing Scenario C metrics in full_comparison.json")

METRICS = [
    ("throughput",           "Throughput (vehicles)",   True),   # higher = better
    ("avg_delay_s",          "Avg Delay (s)",           False),  # lower = better
    ("avg_waiting_time_s",   "Avg Waiting Time (s)",    False),
    ("avg_stops",            "Avg Stops",               False),
    ("total_co2_mg",         "Total CO₂ (mg)",          False),
]


def pct(old: float, new: float) -> str:
    """Return percentage change from old to new, sign matches direction of change."""
    if old == 0:
        return "N/A"
    return f"{(new - old) / old * 100:+.2f}%"


rows = []
for key, label, higher_better in METRICS:
    a_val = A[key]
    b_val = B[key]
    c_val = C[key]
    rows.append({
        "Metric":     label,
        "Scenario A": f"{a_val:.2f}",
        "Scenario B": f"{b_val:.2f}",
        "Scenario C": f"{c_val:.2f}",
        "A→B":        pct(a_val, b_val),
        "A→C":        pct(a_val, c_val),
        "B→C":        pct(b_val, c_val),
    })

# ── CSV ──────────────────────────────────────────────────────────────────────
out_csv = RESULTS / "improvement_table.csv"
fieldnames = ["Metric", "Scenario A", "Scenario B", "Scenario C", "A->B", "A->C", "B->C"]
# Use ASCII-safe fieldnames to avoid UTF-8/CP1252 encoding issues on Windows.
# Remap the row keys to match ASCII fieldnames before writing.
def _remap(row: dict) -> dict:
    return {k.replace("→", "->"): v for k, v in row.items()}

with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
    writer = csv.DictWriter(f, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows([_remap(r) for r in rows])

# ── Markdown ─────────────────────────────────────────────────────────────────
out_md = RESULTS / "improvement_table.md"
header = "| " + " | ".join(fieldnames) + " |"
sep    = "| " + " | ".join("---" for _ in fieldnames) + " |"
lines  = [header, sep]
for row in rows:
    remapped = _remap(row)
    lines.append("| " + " | ".join(remapped[f] for f in fieldnames) + " |")

with open(out_md, "w", encoding="utf-8") as f:
    f.write("## Chapter 4 – Scenario Improvement Table\n\n")
    f.write("\n".join(lines))
    f.write("\n\n*Positive % = improvement direction for throughput; "
            "negative % = reduction for delay/waiting/stops/CO₂.*\n")

print("Improvement table written:")
print(f"  CSV: {out_csv}")
print(f"  MD:  {out_md}")
print()

# Pretty-print to console
print(f"{'Metric':<26} {'A':>12} {'B':>12} {'C':>12} {'A→B':>8} {'A→C':>8} {'B→C':>8}")
print("-" * 90)
for row in rows:
    print(f"{row['Metric']:<26} {row['Scenario A']:>12} {row['Scenario B']:>12} "
          f"{row['Scenario C']:>12} {row['A→B']:>8} {row['A→C']:>8} {row['B→C']:>8}")
