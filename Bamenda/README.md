# Bamenda SUMO Evaluation Project

## Overview

This project evaluates adaptive traffic signal control for the Bamenda SUMO network. It supports:

- building surgical traffic-light timing variants
- running baseline and candidate SUMO scenarios
- multi-seed sweep evaluation
- full A/B/C comparison reports
- live visualization with a Streamlit dashboard
- launching SUMO nogui runs directly from the dashboard

## Prerequisites

- Windows environment
- Python 3.13+ virtual environment in `c:\SUMO-Projects\.venv`
- SUMO installed and available on the PATH
- `SUMO_HOME` set if required by TRACI

## Setup

Activate the project virtualenv:

```powershell
& c:\SUMO-Projects\.venv\Scripts\Activate.ps1
```

Install required Python packages:

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe -m pip install -r Bamenda\requirements.txt
```

## Run sequence

### 1) Build the surgical network variant

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe Bamenda\build_surgical_variant.py
```

### 2) Run the baseline A/B comparison

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe Bamenda\run_baseline_comparison.py --end-time 1800
```

### 3) Run the Scenario C seed sweep

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe Bamenda\run_seed_sweep.py --baseline-config scenario_c_rl_adaptive.sumocfg --candidate-config scenario_c_rl_surgical.sumocfg --seeds 1,7,17,29,43 --end-time 1800 --tag surgical8_4056359872_45_33_5seeds_1800
```

### 4) Build the full comparison report

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe Bamenda\build_full_comparison.py --scenario-c-sweep-summary Bamenda\results\seed_sweep_summary_surgical8_4056359872_45_33_5seeds_1800.json --scenario-c-sweep-results Bamenda\results\seed_sweep_results_surgical8_4056359872_45_33_5seeds_1800.csv
```

### 5) Build the improvement table

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe Bamenda\build_improvement_table.py
```

### 6) Generate comparison plots

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe Bamenda\plot_full_comparison.py
```

### Alternative: run the full pipeline

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe Bamenda\run_everything.py --end-time 1800 --seeds 1,7,17,29,43 --tag surgical8_4056359872_45_33_5seeds_1800
```

## Visualization

Start the Streamlit dashboard:

```powershell
c:\SUMO-Projects\.venv\Scripts\python.exe -m streamlit run Bamenda\live_results_dashboard.py
```

The dashboard can:

- monitor live simulation metrics from `results/live_metrics.json`
- display charts and scenario summaries
- start/stop a nogui SUMO run via `run_scenario_c_adaptive.py`
- write run logs to `Bamenda/results`
- manage an active SUMO PID via `Bamenda/results/active_sumo.pid`

## Expected output files

- `Bamenda/results/baseline_comparison.json`
- `Bamenda/results/baseline_comparison.csv`
- `Bamenda/results/seed_sweep_results_*.csv`
- `Bamenda/results/seed_sweep_summary_*.json`
- `Bamenda/results/full_comparison.json`
- `Bamenda/results/full_comparison.csv`
- `Bamenda/results/improvement_table.csv`
- `Bamenda/results/improvement_table.md`
- `Bamenda/results/plot_throughput.png`
- `Bamenda/results/plot_avg_delay.png`
- `Bamenda/results/plot_avg_waiting_time.png`
- `Bamenda/results/plot_avg_stops.png`
- `Bamenda/results/plot_total_co2.png`
- per-run outputs: `*_tripinfo.xml`, `*_emissions.xml`, `*_switches.csv`, `*_metrics.json`
- dashboard run logs: `sumo_*.out`, `sumo_*.err`

## Notes

- The dashboard does not automatically run the full pipeline.
- It can launch a single `nogui` SUMO run from the sidebar.
- For multi-seed sweeps and report generation, use the batch scripts above.
