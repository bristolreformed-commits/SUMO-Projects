import json
import os
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
DEFAULT_LIVE_PATH = ROOT / "results" / "live_metrics.json"
DEFAULT_RESULTS_DIR = ROOT / "results"

st.set_page_config(page_title="Bamenda Traffic Simulation Dashboard", layout="wide")
st.title("Bamenda Traffic Simulation — Live Dashboard")
st.caption("Monitor traffic, congestion hotspots, and traffic light performance across Bamenda town in real time.")

with st.sidebar:
    st.header("Dashboard Settings")
    st.caption("Configure data sources and refresh behaviour below.")
    live_path_input = st.text_input("Live metrics file (JSON)", str(DEFAULT_LIVE_PATH), help="Path to the live_metrics.json file written by a running simulation.")
    results_dir_input = st.text_input("Results folder", str(DEFAULT_RESULTS_DIR), help="Folder where all simulation output files are stored.")
    st.markdown("---")
    auto_refresh_enabled = st.checkbox("Auto-refresh while simulation is running", value=True)
    auto_refresh_seconds = st.slider("Refresh every (seconds)", min_value=2, max_value=30, value=5, help="How often the dashboard reloads to show the latest data.")
    enable_heavy_charts = st.checkbox(
        "Render heavy historical charts",
        value=True,
        help="Turn off to reduce rendering load and browser warnings on large result archives.",
    )
    refresh_now = st.button("Refresh now", help="Manually reload the dashboard immediately.")
    clear_history = st.button("Clear live trend history", help="Wipe the in-page trend charts and start fresh.")

if auto_refresh_enabled:
    st.markdown(
        f"""
<script>
setTimeout(function() {{
  window.location.reload();
}}, {int(auto_refresh_seconds) * 1000});
</script>
""",
        unsafe_allow_html=True,
    )

if refresh_now:
    st.rerun()

live_path = Path(live_path_input)
results_dir = Path(results_dir_input)

if clear_history:
    st.session_state["history"] = []

if "history" not in st.session_state:
    st.session_state["history"] = []


def load_live_payload(path: Path) -> dict | None:
    try:
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def list_files_sorted(path: Path, pattern: str) -> list[Path]:
    if not path.exists():
        return []
    return sorted(path.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)


def load_json(path: Path) -> dict | list | None:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load_csv(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path)
    except Exception:
        return pd.DataFrame()


def clean_chart_df(df: pd.DataFrame, cols: list[str], index_col: str | None = None) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()

    available = [c for c in cols if c in df.columns]
    if not available:
        return pd.DataFrame()

    chart_df = df.copy()
    if index_col and index_col in chart_df.columns:
        chart_df = chart_df.set_index(index_col)

    chart_df = chart_df[available]
    chart_df = chart_df.replace([float("inf"), float("-inf")], pd.NA)
    chart_df = chart_df.dropna(how="all")
    return chart_df


def sanitize_plot_df(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()

    plot_df = df.copy()
    # Coerce to numeric and retain only finite values to avoid Vega/Altair extent warnings.
    for col in plot_df.columns:
        plot_df[col] = pd.to_numeric(plot_df[col], errors="coerce")

    numeric_values = plot_df.to_numpy(dtype="float64", copy=True)
    finite_mask = np.isfinite(numeric_values)
    numeric_values[~finite_mask] = np.nan
    plot_df = pd.DataFrame(numeric_values, index=plot_df.index, columns=plot_df.columns)

    # Keep only rows/columns that still contain at least one finite numeric value.
    plot_df = plot_df.dropna(axis=1, how="all")
    plot_df = plot_df.dropna(axis=0, how="all")

    if plot_df.empty:
        return pd.DataFrame()

    try:
        if plot_df.index.hasnans:
            plot_df = plot_df[~pd.isna(plot_df.index)]
    except Exception:
        pass

    return plot_df


def safe_line_chart(df: pd.DataFrame, min_points: int = 2) -> bool:
    plot_df = sanitize_plot_df(df)
    if plot_df.empty:
        return False

    plot_df = plot_df.reset_index().rename(columns={plot_df.index.name or "index": "_x"})
    y_cols = [c for c in plot_df.columns if c != "_x"]
    if not y_cols:
        return False

    long_df = plot_df.melt(id_vars=["_x"], value_vars=y_cols, var_name="series", value_name="value")
    long_df["value"] = pd.to_numeric(long_df["value"], errors="coerce")
    long_df = long_df[np.isfinite(long_df["value"])].copy()
    long_df = long_df.dropna(subset=["_x", "value"])
    if long_df.empty:
        return False
    if len(long_df) < max(1, int(min_points)):
        return False

    long_df["_x_label"] = long_df["_x"].astype(str)

    chart = (
        alt.Chart(long_df)
        .mark_line()
        .encode(
            x=alt.X("_x_label:O", title=str(df.index.name or "x")),
            y=alt.Y("value:Q", title="Value"),
            color=alt.Color("series:N", title="Series"),
            tooltip=["_x_label", "series", alt.Tooltip("value:Q")],
        )
        .properties(width="container")
    )
    st.altair_chart(chart, width="stretch")
    return True


def safe_bar_chart(df: pd.DataFrame, min_points: int = 1) -> bool:
    plot_df = sanitize_plot_df(df)
    if plot_df.empty:
        return False

    plot_df = plot_df.reset_index().rename(columns={plot_df.index.name or "index": "_x"})
    y_cols = [c for c in plot_df.columns if c != "_x"]
    if not y_cols:
        return False

    long_df = plot_df.melt(id_vars=["_x"], value_vars=y_cols, var_name="series", value_name="value")
    long_df["value"] = pd.to_numeric(long_df["value"], errors="coerce")
    long_df = long_df[np.isfinite(long_df["value"])].copy()
    long_df = long_df.dropna(subset=["_x", "value"])
    if long_df.empty:
        return False
    if len(long_df) < max(1, int(min_points)):
        return False

    long_df["_x_label"] = long_df["_x"].astype(str)

    chart = (
        alt.Chart(long_df)
        .mark_bar()
        .encode(
            x=alt.X("_x_label:N", title=str(df.index.name or "Category")),
            y=alt.Y("value:Q", title="Value"),
            color=alt.Color("series:N", title="Series"),
            xOffset="series:N",
            tooltip=["_x_label", "series", alt.Tooltip("value:Q")],
        )
        .properties(width="container")
    )
    st.altair_chart(chart, width="stretch")
    return True


def append_history(payload: dict) -> None:
    step = int(payload.get("step", 0))
    history = st.session_state["history"]
    if history and int(history[-1]["step"]) == step:
        return
    history.append(
        {
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "step": step,
            "controller": str(payload.get("controller", "adaptive")),
            "progress_pct": float(payload.get("progress_pct", 0.0)),
            "min_expected_vehicles": int(payload.get("min_expected_vehicles", 0)),
            "switch_count": int(payload.get("switch_count", 0)),
            "rerouted_vehicles": int(payload.get("rerouted_vehicles", 0)),
            "congested_edge_events": int(payload.get("congested_edge_events", 0)),
            "hotspot_focus_events": int(payload.get("hotspot_focus_events", 0)),
            "epsilon": float(payload.get("epsilon", 0.0)),
        }
    )



tab_live, tab_landmarks, tab_tls, tab_run, tab_scenarios, tab_sweep, tab_gui, tab_benchmark, tab_artifacts = st.tabs(
    [
        "Live Monitor",
        "Key Locations (Landmarks)",
        "Traffic Lights Over Time",
        "Run Scenarios",
        "Scenario Results",
        "Multi-Run Summary",
        "Run Comparisons",
        "AI vs Adaptive",
        "All Results Files",
    ]
)

# ── helpers for Run Scenarios tab ──────────────────────────────────────────

_RUN_SCENARIOS: list[tuple[str, str, str]] = [
    # (display label, scenario key, cfg filename)
    ("A — No Control",        "scenario_a",          "scenario_a_no_control.sumocfg"),
    ("B — Fixed Timing",      "scenario_b",          "scenario_b_fixed_time.sumocfg"),
    ("C — Adaptive AI",       "scenario_c_adaptive", "scenario_c_rl_adaptive.sumocfg"),
    ("C — Controlled",        "scenario_c_controlled","scenario_c_rl_controlled.sumocfg"),
    ("C — Surgical",          "scenario_c_surgical",  "scenario_c_rl_surgical.sumocfg"),
    ("C — Optimized",         "scenario_c_optimized", "scenario_c_rl_optimized.sumocfg"),
    ("C — Speed Meter",       "scenario_c_speedmeter","scenario_c_rl_speedmeter.sumocfg"),
    ("C — Row Rules",         "scenario_c_rowrules",  "scenario_c_rl_rowrules.sumocfg"),
    ("C — Add One",           "scenario_c_addone",    "scenario_c_rl_addone.sumocfg"),
    ("C — Dual Pilot",        "scenario_c_dualpilot", "scenario_c_rl_dualpilot.sumocfg"),
    ("C — Landmark Focus",    "scenario_c_landmark",  "scenario_c_rl_landmark_focus.sumocfg"),
]
_AVAILABLE_RUN_SCENARIOS = [(lbl, key, cfg) for lbl, key, cfg in _RUN_SCENARIOS if (ROOT / cfg).exists()]

_METRIC_DISPLAY = {
    "throughput":          "Throughput (vehicles)",
    "avg_delay_s":         "Avg Delay (s)",
    "avg_waiting_time_s":  "Avg Wait (s)",
    "avg_stops":           "Avg Stops",
    "total_co2_mg":        "Total CO₂ (mg)",
}


def _parse_tripinfo_quick(tripinfo_path: Path) -> dict:
    """Parse a SUMO tripinfo XML and return summary metrics dict."""
    try:
        root = ET.parse(tripinfo_path).getroot()
        trips = root.findall("tripinfo")
        if not trips:
            return {}
        n = len(trips)
        total_loss = sum(float(t.attrib.get("timeLoss", 0)) for t in trips)
        total_wait = sum(float(t.attrib.get("waitingTime", 0)) for t in trips)
        total_stops = sum(float(t.attrib.get("waitingCount", 0)) for t in trips)
        return {
            "throughput": n,
            "avg_delay_s": round(total_loss / n, 2),
            "avg_waiting_time_s": round(total_wait / n, 2),
            "avg_stops": round(total_stops / n, 2),
        }
    except Exception:
        return {}


def _parse_emissions_quick(emission_path: Path) -> dict:
    """Sum CO₂ from a SUMO emissions XML."""
    try:
        root = ET.parse(emission_path).getroot()
        total_co2 = sum(
            float(v.attrib.get("CO2", 0))
            for ts in root.findall("timestep")
            for v in ts.findall("vehicle")
        )
        return {"total_co2_mg": round(total_co2, 1)}
    except Exception:
        return {}


def _run_scenario_a_b(
    key: str,
    cfg: str,
    seed: int,
    end_time: int,
    results_path: Path,
    gui: bool = False,
) -> tuple[subprocess.Popen, Path, Path]:
    """Launch a SUMO run for Scenario A or B (GUI optional, no TraCI needed)."""
    tripinfo = results_path / f"{key}_seed{seed}_t{end_time}_tripinfo.xml"
    emissions = results_path / f"{key}_seed{seed}_t{end_time}_emissions.xml"
    out_log = results_path / f"{key}_seed{seed}_t{end_time}.out"
    err_log = results_path / f"{key}_seed{seed}_t{end_time}.err"
    sumo_bin = "sumo-gui" if gui else "sumo"
    cmd = [
        sumo_bin, "-c", str(ROOT / cfg),
        "--tripinfo-output", str(tripinfo),
        "--emission-output", str(emissions),
        "--end", str(end_time),
        "--seed", str(seed),
        "--duration-log.disable", "true",
        "--no-step-log", "true",
    ]
    out_f = open(out_log, "w", encoding="utf-8")
    err_f = open(err_log, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=out_f, stderr=err_f)
    return proc, tripinfo, emissions


def _run_scenario_c(
    key: str,
    cfg: str,
    seed: int,
    end_time: int,
    results_path: Path,
    gui: bool = False,
) -> tuple[subprocess.Popen, Path, Path]:
    """Launch run_scenario_c_adaptive.py for Scenario C variants (GUI optional)."""
    tripinfo = results_path / f"{key}_seed{seed}_t{end_time}_tripinfo.xml"
    emissions = results_path / f"{key}_seed{seed}_t{end_time}_emissions.xml"
    metrics_json = results_path / f"{key}_seed{seed}_t{end_time}_metrics.json"
    out_log = results_path / f"{key}_seed{seed}_t{end_time}.out"
    err_log = results_path / f"{key}_seed{seed}_t{end_time}.err"
    cmd = [
        sys.executable, str(ROOT / "run_scenario_c_adaptive.py"),
        "--config", str(ROOT / cfg),
        "--seed", str(seed),
        "--end-time", str(end_time),
        "--tripinfo-output", str(tripinfo),
        "--emission-output", str(emissions),
        "--metrics-output", str(metrics_json),
    ]
    if gui:
        cmd.append("--gui")
    else:
        cmd.append("--nogui")
    out_f = open(out_log, "w", encoding="utf-8")
    err_f = open(err_log, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=out_f, stderr=err_f)
    return proc, tripinfo, emissions


def _collect_run_results(results_path: Path) -> dict[str, dict]:
    """Scan results folder for completed scenario run metrics (tripinfo XMLs)."""
    collected: dict[str, dict] = {}
    for xml in sorted(results_path.glob("*_tripinfo.xml")):
        stem = xml.stem.replace("_tripinfo", "")
        m = _parse_tripinfo_quick(xml)
        if not m:
            continue
        em_path = xml.parent / (stem + "_emissions.xml")
        if em_path.exists():
            m.update(_parse_emissions_quick(em_path))
        # also try to load a _metrics.json (richer data from scenario C)
        json_path = xml.parent / (stem + "_metrics.json")
        if json_path.exists():
            try:
                jd = json.loads(json_path.read_text(encoding="utf-8"))
                for k in ("throughput", "avg_delay_s", "avg_waiting_time_s", "avg_stops"):
                    if k in jd and k not in m:
                        m[k] = jd[k]
            except Exception:
                pass
        collected[stem] = m
    return collected


# initialise session state for run tracking
if "run_procs" not in st.session_state:
    st.session_state["run_procs"] = {}  # key -> {proc, tripinfo, emissions, label}
if "run_logs" not in st.session_state:
    st.session_state["run_logs"] = {}   # key -> (out_path, err_path)

with tab_run:
    st.subheader("Run Scenarios & Compare")
    st.caption(
        "Launch individual SUMO scenarios directly from this tab. "
        "Results are parsed automatically when each run finishes. "
        "The comparative chart at the bottom updates as runs complete."
    )

    # ── Launch controls ────────────────────────────────────────────────────
    st.markdown("#### Launch a Run")
    _avail_labels = [lbl for lbl, _, _ in _AVAILABLE_RUN_SCENARIOS]
    if not _avail_labels:
        st.warning("No .sumocfg files found in the Bamenda folder. Cannot launch runs.")
    else:
        _rl_col1, _rl_col2, _rl_col3, _rl_col4 = st.columns([3, 1, 1, 1])
        with _rl_col1:
            _sel_label = st.selectbox("Scenario", _avail_labels, key="run_sel_scenario")
        with _rl_col2:
            _run_seed = st.number_input("Seed", min_value=0, max_value=99999, value=1, key="run_seed")
        with _rl_col3:
            _run_end = st.number_input("End time (s)", min_value=60, max_value=86400, value=1800, key="run_end_time")
        with _rl_col4:
            st.markdown("&nbsp;", unsafe_allow_html=True)
            _launch = st.button("▶ Run", key="run_launch_btn")

        _mode_col1, _mode_col2 = st.columns([2, 2])
        with _mode_col1:
            _run_mode = st.radio("Launch mode", ["Headless", "GUI"], horizontal=True, key="run_mode")
        with _mode_col2:
            _switch_active = st.checkbox(
                "Stop active run(s) and switch to selected scenario",
                value=True,
                key="run_switch_active",
            )

        _sel_entry = next((e for e in _AVAILABLE_RUN_SCENARIOS if e[0] == _sel_label), None)

        if _launch and _sel_entry:
            _lbl, _key, _cfg = _sel_entry
            _run_key = f"{_key}_seed{int(_run_seed)}_t{int(_run_end)}_{_run_mode.lower()}"
            _use_gui = _run_mode == "GUI"
            existing = st.session_state["run_procs"].get(_run_key)
            if existing and existing["proc"].poll() is None:
                st.warning(f"'{_lbl}' is already running (seed={_run_seed}, t={_run_end}). Wait for it to finish.")
            else:
                try:
                    _rdir = results_dir
                    _rdir.mkdir(exist_ok=True)
                    _running_items = [(_k, _v) for _k, _v in st.session_state["run_procs"].items() if _v["proc"].poll() is None]
                    if _running_items and not _switch_active:
                        st.warning("A run is currently active. Enable 'switch' or stop it before launching another scenario.")
                        st.stop()
                    if _running_items and _switch_active:
                        for _old_key, _old_info in _running_items:
                            _old_proc = _old_info["proc"]
                            try:
                                _old_proc.terminate()
                                _old_proc.wait(timeout=5)
                            except Exception:
                                try:
                                    _old_proc.kill()
                                except Exception:
                                    pass
                    if _key.startswith("scenario_a") or _key.startswith("scenario_b"):
                        _proc, _tri, _em = _run_scenario_a_b(_run_key, _cfg, int(_run_seed), int(_run_end), _rdir, gui=_use_gui)
                    else:
                        _proc, _tri, _em = _run_scenario_c(_run_key, _cfg, int(_run_seed), int(_run_end), _rdir, gui=_use_gui)
                    st.session_state["run_procs"][_run_key] = {
                        "proc": _proc,
                        "tripinfo": _tri,
                        "emissions": _em,
                        "label": _lbl,
                        "mode": _run_mode,
                        "seed": int(_run_seed),
                        "end_time": int(_run_end),
                        "started": datetime.now().strftime("%H:%M:%S"),
                    }
                    st.success(f"Started '{_lbl}' in {_run_mode} mode — seed={_run_seed}, t={_run_end}s (PID {_proc.pid})")
                except Exception as _e:
                    st.error(f"Failed to launch: {_e}")

    # ── Run queue status ───────────────────────────────────────────────────
    st.markdown("---")
    st.markdown("#### Active & Recent Runs")
    _run_procs: dict = st.session_state.get("run_procs", {})
    if not _run_procs:
        st.info("No runs launched yet in this session. Use the controls above to start one.")
    else:
        _status_rows = []
        for _rk, _ri in list(_run_procs.items()):
            _rc = _ri["proc"].poll()
            _status = "Running ⏳" if _rc is None else ("✅ Done" if _rc == 0 else f"❌ Error (rc={_rc})")
            _status_rows.append({
                "Key": _rk,
                "Scenario": _ri["label"],
                "Mode": _ri.get("mode", "Headless"),
                "Seed": _ri["seed"],
                "End (s)": _ri["end_time"],
                "Started": _ri["started"],
                "Status": _status,
            })
        st.dataframe(pd.DataFrame(_status_rows), width="stretch", hide_index=True)

        _done_keys = [_rk for _rk, _ri in _run_procs.items() if _ri["proc"].poll() == 0]

        if _done_keys:
            st.markdown("---")
            st.markdown("#### Per-Run Results")
            _view_key = st.selectbox("View results for", _done_keys, key="run_view_key")
            _view_info = _run_procs[_view_key]
            _view_metrics: dict = {}
            _tri_path: Path = _view_info["tripinfo"]
            _em_path: Path = _view_info["emissions"]
            if _tri_path.exists():
                _view_metrics.update(_parse_tripinfo_quick(_tri_path))
            if _em_path.exists():
                _view_metrics.update(_parse_emissions_quick(_em_path))
            # also load richer metrics JSON if present
            _json_path = _tri_path.parent / (_tri_path.stem.replace("_tripinfo", "") + "_metrics.json")
            if _json_path.exists():
                try:
                    _jd = json.loads(_json_path.read_text(encoding="utf-8"))
                    for _k in ("throughput", "avg_delay_s", "avg_waiting_time_s", "avg_stops", "total_co2_mg"):
                        if _k in _jd:
                            _view_metrics[_k] = _jd[_k]
                except Exception:
                    pass

            if _view_metrics:
                # KPI headline row
                _km_cols = st.columns(min(len(_view_metrics), 5))
                for _ci, (_mk, _mv) in enumerate(_view_metrics.items()):
                    _km_cols[_ci % len(_km_cols)].metric(
                        _METRIC_DISPLAY.get(_mk) or _mk,
                        f"{_mv:,.2f}" if isinstance(_mv, float) else str(_mv),
                    )

                # Individual metric bar charts
                st.markdown("##### Per-Metric Charts")
                _ind_df = pd.DataFrame([_view_metrics])
                _ind_df.index = [_view_info["label"]]
                _plot_metrics = [c for c in _METRIC_DISPLAY if c in _ind_df.columns]
                if _plot_metrics and enable_heavy_charts:
                    for _pm in _plot_metrics:
                        _pm_sub = clean_chart_df(_ind_df, [_pm])
                        if not _pm_sub.empty:
                            st.markdown(f"**{_METRIC_DISPLAY[_pm]}**")
                            safe_bar_chart(_pm_sub, min_points=1)
                elif not enable_heavy_charts:
                    st.info("Enable 'Render heavy historical charts' in the sidebar to see per-metric charts.")

                # Vehicle distribution chart from tripinfo
                if _tri_path.exists():
                    try:
                        _root_ti = ET.parse(_tri_path).getroot()
                        _trips_ti = _root_ti.findall("tripinfo")
                        if _trips_ti:
                            _delay_vals = [float(t.attrib.get("timeLoss", 0)) for t in _trips_ti]
                            _wait_vals = [float(t.attrib.get("waitingTime", 0)) for t in _trips_ti]
                            _dist_df = pd.DataFrame({"Delay (s)": _delay_vals, "Wait (s)": _wait_vals})

                            st.markdown("##### Vehicle Delay & Wait Distribution")
                            _delay_counts = _dist_df["Delay (s)"].value_counts(bins=20, sort=False).reset_index()
                            _delay_counts.columns = ["Range", "Count"]
                            _delay_counts["Range"] = _delay_counts["Range"].astype(str)
                            _wait_counts = _dist_df["Wait (s)"].value_counts(bins=20, sort=False).reset_index()
                            _wait_counts.columns = ["Range", "Count"]
                            _wait_counts["Range"] = _wait_counts["Range"].astype(str)
                            _dc_col, _wc_col = st.columns(2)
                            with _dc_col:
                                st.markdown("**Delay distribution**")
                                _dc_chart = (
                                    alt.Chart(_delay_counts)
                                    .mark_bar()
                                    .encode(
                                        x=alt.X("Range:N", sort=None, title="Delay (s)"),
                                        y=alt.Y("Count:Q", title="Vehicles"),
                                        tooltip=["Range", "Count"],
                                    )
                                    .properties(width="container")
                                )
                                st.altair_chart(_dc_chart, width="stretch")
                            with _wc_col:
                                st.markdown("**Wait distribution**")
                                _wc_chart = (
                                    alt.Chart(_wait_counts)
                                    .mark_bar()
                                    .encode(
                                        x=alt.X("Range:N", sort=None, title="Wait (s)"),
                                        y=alt.Y("Count:Q", title="Vehicles"),
                                        tooltip=["Range", "Count"],
                                    )
                                    .properties(width="container")
                                )
                                st.altair_chart(_wc_chart, width="stretch")
                    except Exception:
                        pass
            else:
                st.warning(f"Results not yet available for '{_view_key}'. Refresh once the run finishes.")

        # ── Stop button ────────────────────────────────────────────────────
        _running_keys = [_rk for _rk, _ri in _run_procs.items() if _ri["proc"].poll() is None]
        if _running_keys:
            _stop_key = st.selectbox("Stop run", _running_keys, key="run_stop_sel")
            if st.button("⏹ Stop selected run", key="run_stop_btn"):
                _sproc = _run_procs[_stop_key]["proc"]
                try:
                    _sproc.terminate()
                    _sproc.wait(timeout=5)
                except Exception:
                    try:
                        _sproc.kill()
                    except Exception:
                        pass
                st.success(f"Stopped {_stop_key}")
                st.rerun()

    # ── Cross-scenario comparative chart ─────────────────────────────────
    st.markdown("---")
    st.markdown("#### All-Scenario Comparison")
    st.caption(
        "Compares every completed run found in the results folder. "
        "Includes both runs launched above and any previously saved results. "
        "Refresh the page to pick up newly finished runs."
    )
    _all_results = _collect_run_results(results_dir)
    if not _all_results:
        st.info("No completed scenario tripinfo files found in the results folder yet.")
    else:
        _all_df = pd.DataFrame.from_dict(_all_results, orient="index")
        _all_df.index.name = "Run"
        _all_df = _all_df[[c for c in _all_df.columns if pd.api.types.is_numeric_dtype(_all_df[c])]]

        st.markdown("##### Summary Table — All Runs")
        st.dataframe(_all_df.round(2), width="stretch")

        _compare_metrics = [c for c in _METRIC_DISPLAY if c in _all_df.columns]
        if _compare_metrics:
            st.markdown("##### Metric-by-Metric Comparison (bar charts)")
            if not enable_heavy_charts:
                st.info("Enable 'Render heavy historical charts' in the sidebar to see comparison charts.")
            else:
                _cmp_metric = st.selectbox(
                    "Select metric to plot",
                    [_METRIC_DISPLAY[m] for m in _compare_metrics],
                    key="run_cmp_metric",
                )
                _cmp_col = next(k for k, v in _METRIC_DISPLAY.items() if v == _cmp_metric and k in _all_df.columns)
                _cmp_sub = clean_chart_df(_all_df, [_cmp_col])
                if not _cmp_sub.empty:
                    safe_bar_chart(_cmp_sub, min_points=1)

                st.markdown("##### All Metrics Side-by-Side")
                _long_rows = []
                for _run_name, _row in _all_df.iterrows():
                    for _mc in _compare_metrics:
                        if _mc in _row and pd.notna(_row[_mc]) and np.isfinite(float(_row[_mc])):
                            _long_rows.append({
                                "Run": str(_run_name),
                                "Metric": _METRIC_DISPLAY[_mc],
                                "Value": float(_row[_mc]),
                            })
                if _long_rows:
                    _long_cmp = pd.DataFrame(_long_rows)
                    _facet_chart = (
                        alt.Chart(_long_cmp)
                        .mark_bar()
                        .encode(
                            x=alt.X("Run:N", title=None, axis=alt.Axis(labelAngle=-40)),
                            y=alt.Y("Value:Q", title="Value"),
                            color=alt.Color("Run:N", legend=None),
                            tooltip=["Run", "Metric", alt.Tooltip("Value:Q", format=".2f")],
                            facet=alt.Facet("Metric:N", columns=3),
                        )
                        .properties(width=220, height=160)
                        .resolve_scale(y="independent")
                    )
                    st.altair_chart(_facet_chart, width="stretch")

with tab_tls:
    st.subheader("Traffic Light Performance Over Time")
    st.caption("Charts render live from simulation data and update automatically on every dashboard refresh — no static images.")

    _TLS_METRIC_LABELS = {
        "pressure": "Traffic Pressure — vehicles queued on all approaches",
        "max_lane_q": "Max Lane Queue — longest single-lane queue",
        "gain": "Signal Gain — benefit of switching to the best phase",
    }

    _hotspot_reports_tls = list_files_sorted(results_dir, "*hotspot_report*.csv")
    if not _hotspot_reports_tls:
        st.info("No simulation data yet. Run a scenario to see live traffic-light charts here.")
    else:
        _col_r, _col_m = st.columns([2, 1])
        _tls_report = _col_r.selectbox(
            "Simulation run data source",
            _hotspot_reports_tls,
            format_func=lambda p: p.name,
            key="tls_ts_report",
            help="Latest run shown by default. Change to inspect any past run.",
        )
        _hotspot_df_tls = load_csv(_tls_report)
        if _hotspot_df_tls.empty or "tls_id" not in _hotspot_df_tls.columns:
            st.warning("Could not read the selected data file.")
        else:
            _tls_name_map: dict = {}
            _tls_mapping_csv = results_dir / "landmark_focus_tls_mapping.csv"
            if _tls_mapping_csv.exists():
                _tmdf = load_csv(_tls_mapping_csv)
                if "nearest_tls_id" in _tmdf.columns and "landmark" in _tmdf.columns:
                    _tls_name_map = dict(zip(_tmdf["nearest_tls_id"].astype(str), _tmdf["landmark"].astype(str)))

            _tls_ids = sorted(_hotspot_df_tls["tls_id"].astype(str).unique())
            _avail_tls_metrics = [m for m in _TLS_METRIC_LABELS if m in _hotspot_df_tls.columns]

            _cj, _cm = st.columns(2)
            _sel_tls = _cj.selectbox(
                "Select junction",
                _tls_ids,
                format_func=lambda t: f"{_tls_name_map.get(t, 'Junction')} (ID {t})",
                key="tls_ts_junction",
                help="Pick a controlled junction in Bamenda to inspect.",
            )
            _sel_tls_metric = _cm.selectbox(
                "Select metric",
                _avail_tls_metrics,
                format_func=lambda m: (_TLS_METRIC_LABELS.get(m) or m).split(" — ")[0],
                help="Pick which traffic indicator to plot over time.",
            )

            _tls_chart = _hotspot_df_tls[_hotspot_df_tls["tls_id"].astype(str) == _sel_tls][["step", _sel_tls_metric]].copy()
            _tls_chart = _tls_chart.set_index("step")
            _tls_chart.index.name = "Simulation Second"
            _tls_chart.columns = [_TLS_METRIC_LABELS.get(_sel_tls_metric, _sel_tls_metric).split(" — ")[0]]
            _tls_chart = _tls_chart.replace([float("inf"), float("-inf")], pd.NA)
            _tls_chart = _tls_chart.apply(pd.to_numeric, errors="coerce").dropna(how="all")

            _jct_label = _tls_name_map.get(_sel_tls, f"Junction {_sel_tls}")
            st.markdown(f"**{_jct_label}** — {_TLS_METRIC_LABELS.get(_sel_tls_metric, _sel_tls_metric)}")
            if not enable_heavy_charts:
                st.info("Historical charts are disabled in sidebar settings.")
            elif not _tls_chart.empty:
                safe_line_chart(_tls_chart)
                st.caption(f"Auto-updates on each dashboard refresh. Source: {_tls_report.name}")
            else:
                st.info("No non-empty traffic-light values are available yet for this junction and metric.")

            with st.expander("Compare all junctions on one chart"):
                st.caption(f"{_TLS_METRIC_LABELS.get(_sel_tls_metric, _sel_tls_metric)} — all controlled junctions overlaid")
                if not enable_heavy_charts:
                    st.info("Historical charts are disabled in sidebar settings.")
                else:
                    _pivot = _hotspot_df_tls[["step", "tls_id", _sel_tls_metric]].copy()
                    _pivot = _pivot.pivot_table(index="step", columns="tls_id", values=_sel_tls_metric, aggfunc="mean")
                    _pivot.index.name = "Simulation Second"
                    _pivot.columns = [f"{_tls_name_map.get(str(c), str(c))} (ID {c})" for c in _pivot.columns]
                    _pivot = _pivot.replace([float("inf"), float("-inf")], pd.NA)
                    _pivot = _pivot.apply(pd.to_numeric, errors="coerce").dropna(how="all")
                    if not _pivot.empty:
                        safe_line_chart(_pivot)
                    else:
                        st.info("No comparison data is available yet for the selected junctions.")

with tab_live:
    payload = load_live_payload(live_path)

    if payload is None:
        st.warning("No live data yet. Start a simulation run with --live-metrics-output to see real-time updates here.")
    else:
        append_history(payload)

        state = str(payload.get("state", "unknown")).upper()
        controller = str(payload.get("controller", "adaptive")).upper()
        step = int(payload.get("step", 0))
        end_time = int(payload.get("end_time", 0))
        progress = float(payload.get("progress_pct", 0.0))

        st.markdown("#### Simulation Status")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Status", state, help="Whether the simulation is running, paused, or finished.")
        c2.metric("Control Mode", controller, help="Algorithm controlling the traffic lights (e.g. Adaptive AI or Fixed Timing).")
        c3.metric("Time Step", f"{step} / {end_time}", help="Current simulation second out of the total simulation duration.")
        c4.metric("Progress", f"{progress:.1f}%", help="How far through the simulation we are.")

        st.markdown("#### Traffic Activity")
        c5, c6, c7, c8 = st.columns(4)
        c5.metric("Vehicles", int(payload.get("min_expected_vehicles", 0)), help="Number of vehicles currently active in the simulation.")
        c6.metric("TL Switches", int(payload.get("switch_count", 0)), help="Total number of times any traffic light changed its phase.")
        c7.metric("Rerouted", int(payload.get("rerouted_vehicles", 0)), help="Vehicles redirected to an alternative route due to congestion.")
        c8.metric("Congestion", int(payload.get("congested_edge_events", 0)), help="Number of times a road segment became heavily congested.")

        st.markdown("#### AI Controller Diagnostics")
        c9, c10, c11, c12 = st.columns(4)
        c9.metric("AI Hotspots", int(payload.get("hotspot_focus_events", 0)), help="Number of times the AI focused extra attention on a congested hotspot junction.")
        c10.metric("Epsilon (ε)", f"{float(payload.get('epsilon', 0.0)):.4f}", help="Q-learning exploration rate. Closer to 0 means the AI is relying more on learned decisions.")
        c11.metric("TLS Learned", int(payload.get("qlearning_tls_entries", 0)), help="Number of traffic light junctions the AI has learned policies for.")
        c12.metric("States Seen", int(payload.get("qlearning_state_entries", 0)), help="Number of unique traffic conditions the AI has encountered and recorded.")

        top_hotspots = payload.get("top_hotspots", [])
        if top_hotspots:
            st.markdown("#### Most Congested Junctions Right Now")
            st.caption("Junctions with the highest traffic pressure — these are where vehicles are queuing the most.")
            st.dataframe(pd.DataFrame(top_hotspots), width="stretch", hide_index=True)

        history_df = pd.DataFrame(st.session_state["history"])
        if not history_df.empty:
            st.markdown("#### Live Trends (updated each refresh)")
            if not enable_heavy_charts:
                st.info("Historical charts are disabled in sidebar settings.")
            elif len(history_df) < 2:
                st.caption("Waiting for more data points — trends will appear once the simulation has progressed further.")
            else:
                l1, l2 = st.columns(2)
                with l1:
                    st.caption("Vehicles on road, phase changes, and rerouting over time")
                    left_chart = clean_chart_df(
                        history_df,
                        ["min_expected_vehicles", "switch_count", "rerouted_vehicles"],
                        index_col="step",
                    )
                    if not left_chart.empty:
                        safe_line_chart(left_chart)
                with l2:
                    st.caption("Congestion events, hotspot interventions, and AI exploration rate over time")
                    right_chart = clean_chart_df(
                        history_df,
                        ["congested_edge_events", "hotspot_focus_events", "epsilon"],
                        index_col="step",
                    )
                    if not right_chart.empty:
                        safe_line_chart(right_chart)

            with st.expander("View full history table"):
                st.dataframe(history_df, width="stretch", hide_index=True)

        if payload.get("state") == "completed" and isinstance(payload.get("metrics"), dict):
            st.success("Simulation completed successfully.")
            st.markdown("#### Final Simulation Results")
            st.caption("Summary statistics recorded at the end of the run.")
            st.json(payload["metrics"])

            final_metrics = payload["metrics"]
            q_keys = [
                "qlearning_epsilon_final",
                "qlearning_tls_entries",
                "qlearning_state_entries",
            ]
            q_snapshot = {k: final_metrics.get(k) for k in q_keys if k in final_metrics}
            if q_snapshot:
                with st.expander("AI Learning Summary (Q-learning)"):
                    st.json(q_snapshot)

with tab_landmarks:
    st.subheader("Key Locations in Bamenda Town")
    st.caption(
        "This tab shows traffic conditions focused on important landmarks such as Up Station, "
        "Commercial Avenue, Mile 2, and other key junctions in Bamenda. "
        "Each landmark is mapped to its nearest traffic-light junction."
    )

    mapping_csv = results_dir / "landmark_focus_tls_mapping.csv"
    mapping_json = results_dir / "landmark_focus_tls_mapping.json"
    mapping_ids = results_dir / "landmark_focus_tls_ids.txt"
    mapping_map = results_dir / "landmark_focus_tls_map.png"
    mapping_validation = results_dir / "landmark_focus_validation.json"

    c1, c2, c3 = st.columns(3)
    c1.metric("Mapping Table", "Ready" if mapping_csv.exists() else "Not generated", help="CSV mapping each landmark to its nearest traffic light.")
    c2.metric("JSON Data", "Ready" if mapping_json.exists() else "Not generated", help="JSON version of the same mapping.")
    c3.metric("Map Image", "Ready" if mapping_map.exists() else "Not generated", help="Visual map showing landmark locations and their nearest junctions.")

    if mapping_csv.exists():
        mapping_df = load_csv(mapping_csv)
        if not mapping_df.empty:
            st.markdown("##### Landmark to Nearest Traffic Light — Mapping Table")
            st.caption("Each row is a Bamenda landmark and the traffic light junction it has been matched to for monitoring.")
            st.dataframe(mapping_df, width="stretch", hide_index=True)
    else:
        st.info("Landmark mapping not generated yet. Run build_landmark_focus_assets.py to create it.")

    if mapping_ids.exists():
        try:
            ids_text = mapping_ids.read_text(encoding="utf-8").strip()
            with st.expander("Traffic light junction IDs being monitored"):
                st.code(ids_text)
        except Exception:
            st.warning("Could not read the landmark junction IDs file.")

    if mapping_validation.exists():
        validation_payload = load_json(mapping_validation)
        if isinstance(validation_payload, dict):
            st.markdown("##### Mapping Quality Check")
            st.caption("Checks whether each landmark was matched to a junction close enough to be meaningful.")
            v1, v2, v3, v4 = st.columns(4)
            v1.metric("Well Mapped", int(validation_payload.get("good_tls_mappings", 0)), help="Landmarks whose nearest junction is within an acceptable distance.")
            v2.metric("Need Review", int(validation_payload.get("review_tls_mappings", 0)), help="Landmarks that may be too far from any traffic light — check these manually.")
            v3.metric("Jctn Dist (m)", f"{float(validation_payload.get('max_distance_to_junction_m', 0.0)):.1f}", help="Max distance between a landmark and its matched road junction.")
            v4.metric("TL Dist (m)", f"{float(validation_payload.get('max_distance_to_tls_m', 0.0)):.1f}", help="Max distance between a landmark and its matched traffic light controller.")
            with st.expander("Full validation details (JSON)"):
                st.json(validation_payload)

    if mapping_map.exists():
        st.markdown("##### Map: Bamenda Landmarks and their Nearest Traffic Light Junctions")
        st.image(str(mapping_map), caption="Bamenda town — landmark locations mapped to controlled junctions", width="stretch")

    st.markdown("---")
    st.markdown("##### Simulation Results for Landmark-Focused Runs")
    landmark_metrics = list_files_sorted(results_dir, "landmark_focus*_metrics.json")
    landmark_reports = list_files_sorted(results_dir, "landmark_focus*_hotspot_report.csv")
    landmark_summary_csv = list_files_sorted(results_dir, "landmark_focus*_landmark_summary.csv")
    landmark_vehicle_passages = list_files_sorted(results_dir, "landmark_focus*_vehicle_passages.csv")
    landmark_traffic_extremes = list_files_sorted(results_dir, "landmark_focus*_traffic_extremes.csv")
    landmark_plot_pngs = list_files_sorted(results_dir / "landmark_focus_plots", "*.png")

    if landmark_metrics:
        metrics_choice = st.selectbox(
            "Select simulation results file",
            options=landmark_metrics,
            format_func=lambda p: p.name,
            key="landmark_metrics_choice",
            help="Each file corresponds to one landmark-focused simulation run.",
        )
        payload = load_json(metrics_choice)
        if isinstance(payload, dict):
            st.markdown("###### Worst Traffic Delays Recorded")
            st.caption("These are the vehicles that spent the most time stuck in traffic during this run.")
            m1, m2, m3 = st.columns(3)
            m1.metric(
                "Max Wait (s)",
                f"{float(payload.get('max_waiting_time_s', 0.0)):.1f}",
                help=f"Longest time a vehicle waited at a traffic light. Vehicle ID: {payload.get('max_waiting_vehicle_id', 'N/A')}",
            )
            m2.metric(
                "Max Delay (s)",
                f"{float(payload.get('max_delay_s', 0.0)):.1f}",
                help=f"Longest total delay (time lost vs. free-flow travel). Vehicle ID: {payload.get('max_delay_vehicle_id', 'N/A')}",
            )
            m3.metric(
                "Max Journey (s)",
                f"{float(payload.get('max_travel_time_s', 0.0)):.1f}",
                help=f"Longest door-to-door travel time recorded. Vehicle ID: {payload.get('max_travel_time_vehicle_id', 'N/A')}",
            )
            with st.expander("Full metrics detail (JSON)"):
                st.json(payload)
    else:
        st.info("No landmark-focused simulation results found yet. Run a landmark-focused scenario to see results here.")

    if landmark_reports:
        st.markdown("###### Congestion Hotspot Report")
        st.caption("Which junctions near landmarks had the worst congestion during the run.")
        report_choice = st.selectbox(
            "Select hotspot report",
            options=landmark_reports,
            format_func=lambda p: p.name,
            key="landmark_report_choice",
        )
        report_df = load_csv(report_choice)
        if not report_df.empty:
            st.dataframe(report_df, width="stretch")
    else:
        st.info("No congestion hotspot report found yet.")

    if landmark_summary_csv:
        st.markdown("###### Per-Landmark Traffic Summary")
        st.caption("Average queue length, waiting time, and other metrics recorded at each landmark location.")
        summary_choice = st.selectbox(
            "Select landmark summary",
            options=landmark_summary_csv,
            format_func=lambda p: p.name,
            key="landmark_summary_choice",
        )
        summary_df = load_csv(summary_choice)
        if not summary_df.empty:
            st.dataframe(summary_df, width="stretch", hide_index=True)

    if landmark_traffic_extremes:
        st.markdown("###### Vehicles with the Worst Traffic Experience")
        st.caption("The vehicles that waited the longest or had the highest delays during the simulation.")
        extremes_choice = st.selectbox(
            "Select worst-traffic-times report",
            options=landmark_traffic_extremes,
            format_func=lambda p: p.name,
            key="landmark_extremes_choice",
        )
        extremes_df = load_csv(extremes_choice)
        if not extremes_df.empty:
            st.dataframe(extremes_df, width="stretch", hide_index=True)

    if landmark_vehicle_passages:
        st.markdown("###### Vehicle Passage Log")
        st.caption("A record of every vehicle that passed through a monitored landmark junction, with timestamps and travel details.")
        passages_choice = st.selectbox(
            "Select vehicle passage log",
            options=landmark_vehicle_passages,
            format_func=lambda p: p.name,
            key="landmark_passages_choice",
        )
        passages_df = load_csv(passages_choice)
        if not passages_df.empty:
            c1, c2 = st.columns(2)
            c1.metric("Total passages recorded", int(len(passages_df)), help="One row per vehicle-junction crossing event.")
            c2.metric("Unique vehicles", int(passages_df["vehicle_id"].nunique()) if "vehicle_id" in passages_df.columns else 0, help="Number of distinct vehicles recorded passing through monitored junctions.")
            st.dataframe(passages_df, width="stretch", hide_index=True)

    # --- Live: all landmarks combined on one chart ---
    _lm_hotspot_reports = list_files_sorted(results_dir, "landmark_focus*hotspot_report*.csv")
    _LM_METRIC_LABELS = {
        "pressure": "Traffic Pressure — vehicles queued on all approaches",
        "max_lane_q": "Max Lane Queue — longest single-lane queue",
        "gain": "Signal Gain — benefit of switching phase",
    }
    if _lm_hotspot_reports:
        st.markdown("---")
        st.markdown("###### All Monitored Locations — Traffic Over Time")
        st.caption(
            "Each line represents a different Bamenda landmark. "
            "The chart updates automatically on every dashboard refresh."
        )
        _lm_src_col, _lm_met_col = st.columns([2, 1])
        _lm_report = _lm_src_col.selectbox(
            "Simulation run data source",
            _lm_hotspot_reports,
            format_func=lambda p: p.name,
            key="lm_combined_report",
            help="Latest landmark-focused run shown by default.",
        )
        _lm_df = load_csv(_lm_report)
        if not _lm_df.empty and "tls_id" in _lm_df.columns:
            _lm_mapping_csv = results_dir / "landmark_focus_tls_mapping.csv"
            _lm_name_map: dict = {}
            if _lm_mapping_csv.exists():
                _lm_mdf = load_csv(_lm_mapping_csv)
                if "nearest_tls_id" in _lm_mdf.columns and "landmark" in _lm_mdf.columns:
                    _lm_name_map = dict(zip(_lm_mdf["nearest_tls_id"].astype(str), _lm_mdf["landmark"].astype(str)))
            _avail_lm_met = [m for m in _LM_METRIC_LABELS if m in _lm_df.columns]
            _lm_metric = _lm_met_col.selectbox(
                "Select metric",
                _avail_lm_met,
                format_func=lambda m: (_LM_METRIC_LABELS.get(m) or m).split(" — ")[0],
                key="lm_combined_metric",
            )
            _lm_df["tls_id"] = _lm_df["tls_id"].astype(str)
            _lm_pivot = _lm_df.pivot_table(index="step", columns="tls_id", values=_lm_metric, aggfunc="mean")
            _lm_pivot.index.name = "Simulation Second"
            _lm_pivot.columns = [_lm_name_map.get(str(c), f"Junction {c}") for c in _lm_pivot.columns]
            _lm_pivot = _lm_pivot.replace([float("inf"), float("-inf")], pd.NA).dropna(how="all")
            if not enable_heavy_charts:
                st.info("Historical charts are disabled in sidebar settings.")
            elif not _lm_pivot.empty:
                safe_line_chart(_lm_pivot)
                st.caption(f"Auto-updates on each dashboard refresh. Source: {_lm_report.name}")
            else:
                st.info("No time-series data found in the selected file for this metric.")

    # --- Live: per-landmark chart by name ---
    if _lm_hotspot_reports:
        st.markdown("---")
        st.markdown("###### Charts by Location Name (Live)")
        st.caption(
            "Select a Bamenda location to see how its traffic changed throughout the simulation. "
            "Automatically updates on each dashboard refresh."
        )
        _per_lm_mapping = results_dir / "landmark_focus_tls_mapping.csv"
        _per_lm_tls_map: dict = {}
        if _per_lm_mapping.exists():
            _per_mdf = load_csv(_per_lm_mapping)
            if "nearest_tls_id" in _per_mdf.columns and "landmark" in _per_mdf.columns:
                _per_lm_tls_map = dict(zip(_per_mdf["landmark"].astype(str), _per_mdf["nearest_tls_id"].astype(str)))
        _c_loc, _c_met2, _c_src2 = st.columns([2, 1, 2])
        _per_src = _c_src2.selectbox(
            "Run data source",
            _lm_hotspot_reports,
            format_func=lambda p: p.name,
            key="per_lm_report",
        )
        _per_df = load_csv(_per_src)
        if not _per_df.empty and "tls_id" in _per_df.columns:
            _per_df["tls_id"] = _per_df["tls_id"].astype(str)
            _avail_per_tls = set(_per_df["tls_id"].unique())
            _avail_lm_names = [name for name, tls in _per_lm_tls_map.items() if str(tls) in _avail_per_tls]
            if _avail_lm_names:
                _sel_lm = _c_loc.selectbox(
                    "Select location",
                    _avail_lm_names,
                    key="per_lm_name",
                    help="Only locations with active traffic-light monitoring are shown.",
                )
                _avail_per_met = [m for m in _LM_METRIC_LABELS if m in _per_df.columns]
                _sel_per_met = _c_met2.selectbox(
                    "Metric",
                    _avail_per_met,
                    format_func=lambda m: (_LM_METRIC_LABELS.get(m) or m).split(" — ")[0],
                    key="per_lm_metric",
                )
                _per_tls_id = _per_lm_tls_map.get(_sel_lm, "")
                _per_chart = _per_df[_per_df["tls_id"] == _per_tls_id][["step", _sel_per_met]].copy()
                _per_chart = _per_chart.set_index("step")
                _per_chart.index.name = "Simulation Second"
                _per_chart.columns = [_LM_METRIC_LABELS.get(_sel_per_met, _sel_per_met).split(" — ")[0]]
                _per_chart = _per_chart.replace([float("inf"), float("-inf")], pd.NA).dropna()
                st.markdown(f"**{_sel_lm}** — {_LM_METRIC_LABELS.get(_sel_per_met, _sel_per_met)}")
                if not enable_heavy_charts:
                    st.info("Historical charts are disabled in sidebar settings.")
                elif not _per_chart.empty:
                    safe_line_chart(_per_chart)
                    st.caption(f"Auto-updates on each dashboard refresh. Source: {_per_src.name}")
                else:
                    st.info("No data for this location in the selected run. This junction may not be in the active monitoring set for this simulation.")

with tab_scenarios:
    st.subheader("Traffic Scenario Comparison")
    st.caption(
        "Compare three traffic control approaches side by side: "
        "**Scenario A** — no traffic lights (free flow), "
        "**Scenario B** — fixed timing traffic lights, "
        "**Scenario C** — adaptive AI-controlled traffic lights."
    )
    full_path = results_dir / "full_comparison.json"
    baseline_path = results_dir / "baseline_comparison.json"

    full_payload = load_json(full_path)
    baseline_payload = load_json(baseline_path)

    if isinstance(full_payload, dict):
        full_df = pd.DataFrame.from_dict(full_payload, orient="index")
        full_df.index.name = "Scenario"
        st.markdown("##### All Scenarios: No Control (A) vs Fixed Timing (B) vs Adaptive AI (C)")
        st.dataframe(full_df, width="stretch")

        numeric_cols = [c for c in full_df.columns if pd.api.types.is_numeric_dtype(full_df[c])]
        if numeric_cols:
            st.markdown("##### Compare Scenarios by a Single Metric")
            metric_choice = st.selectbox("Select metric to compare", numeric_cols, key="scenario_metric", help="Choose any performance metric to see a bar chart comparing all three scenarios.")
            metric_chart = clean_chart_df(full_df, [metric_choice])
            if not metric_chart.empty:
                safe_bar_chart(metric_chart)

        with st.expander("Full comparison data (JSON)"):
            st.json(full_payload)
    else:
        st.info("No full scenario comparison found. Run build_full_comparison.py to generate it.")

    if isinstance(baseline_payload, dict):
        st.markdown("##### Baseline: No Control (A) vs Fixed Timing (B)")
        st.caption("How much does adding fixed traffic lights improve things over having no control at all?")
        base_df = pd.DataFrame.from_dict(baseline_payload, orient="index")
        base_df.index.name = "Scenario"
        st.dataframe(base_df, width="stretch")
        with st.expander("Baseline comparison data (JSON)"):
            st.json(baseline_payload)

    # --- Live scenario comparison charts (rendered from JSON, no static images needed) ---
    if isinstance(full_payload, dict):
        _sc_chart_df = pd.DataFrame.from_dict(full_payload, orient="index")
        _sc_chart_df.index.name = "Scenario"
        _LIVE_CHART_METRICS = {
            "throughput": "Throughput — Vehicles that Completed their Journey",
            "avg_delay_s": "Average Delay per Vehicle (seconds)",
            "avg_waiting_time_s": "Average Waiting Time at Traffic Lights (seconds)",
            "avg_stops": "Average Number of Stops per Vehicle",
            "total_co2_mg": "Total CO₂ Emissions (mg)",
        }
        _avail_chart_cols = [c for c in _LIVE_CHART_METRICS if c in _sc_chart_df.columns]
        if _avail_chart_cols:
            st.markdown("---")
            st.markdown("##### Visual Comparison Charts")
            st.caption(
                "Charts render live from the results data — they update automatically on each dashboard refresh. "
                "Scenario A = no control, B = fixed timing, C = adaptive AI."
            )
            if not enable_heavy_charts:
                st.info("Historical charts are disabled in sidebar settings.")
            else:
                for _col in _avail_chart_cols:
                    _clabel = _LIVE_CHART_METRICS[_col]
                    _csub = clean_chart_df(_sc_chart_df, [_col])
                    if not _csub.empty:
                        st.markdown(f"**{_clabel}**")
                        _csub.columns = [_clabel]
                        safe_bar_chart(_csub)

    # --- Improvement table ---
    improvement_csv = results_dir / "improvement_table.csv"
    improvement_md = results_dir / "improvement_table.md"
    if improvement_csv.exists() or improvement_md.exists():
        st.markdown("---")
        st.markdown("##### How Much Does Each Step Improve Traffic?")
        st.caption(
            "Percentage change between scenarios. "
            "A→B shows the effect of adding fixed traffic lights; "
            "A→C shows the effect of the adaptive AI; "
            "B→C shows the AI's improvement over fixed timing."
        )
        if improvement_csv.exists():
            imp_df = load_csv(improvement_csv)
            if not imp_df.empty:
                st.dataframe(imp_df, width="stretch", hide_index=True)
        if improvement_md.exists():
            with st.expander("Full improvement report"):
                try:
                    st.markdown(improvement_md.read_text(encoding="utf-8"))
                except Exception:
                    pass

    # --- 3600s finding note ---
    st.markdown("---")
    st.warning(
        "**3600s (1-hour) simulation note:** At longer run times (10-seed, 3600s), the surgical variant "
        "achieves *lower* throughput (3271) than the adaptive baseline (3290). "
        "The surgical optimisation is tuned for 30-minute windows and may not generalise to longer simulations. "
        "The official results above use 1800s (30-minute) runs."
    )

    # --- Corridor bottleneck report ---
    bottleneck_csv = results_dir / "corridor_bottleneck_report.csv"
    if bottleneck_csv.exists():
        st.markdown("---")
        st.markdown("##### Corridor Bottleneck Report")
        st.caption("Which roads and junctions act as bottlenecks, causing delays to spread through the network.")
        bottleneck_df = load_csv(bottleneck_csv)
        if not bottleneck_df.empty:
            st.dataframe(bottleneck_df, width="stretch", hide_index=True)

with tab_sweep:
    st.subheader("Multi-Run Results (Different Traffic Scenarios)")
    st.caption("Results from running the simulation multiple times with different random traffic seeds, showing how consistently each controller performs.")
    summary_files = list_files_sorted(results_dir, "seed_sweep_summary*.json") + list_files_sorted(
        results_dir, "qlearning_train_then_compare*_summary.json"
    )
    results_files = list_files_sorted(results_dir, "seed_sweep_results*.csv") + list_files_sorted(
        results_dir, "qlearning_train_then_compare*_results.csv"
    )

    summary_files = sorted(set(summary_files), key=lambda p: p.stat().st_mtime, reverse=True)
    results_files = sorted(set(results_files), key=lambda p: p.stat().st_mtime, reverse=True)

    if summary_files:
        summary_choice = st.selectbox(
            "Select multi-run summary",
            options=summary_files,
            format_func=lambda p: p.name,
            key="sweep_summary_choice",
            help="Each file summarises results across multiple simulation runs with different random seeds.",
        )
        summary_payload = load_json(summary_choice)
        if isinstance(summary_payload, dict):
            if "adaptive_median" in summary_payload and "qlearning_median" in summary_payload:
                st.markdown("##### Median Performance: Adaptive AI vs Trained Q-Learning")
                st.caption("Median values across all runs — a higher throughput and lower delay means better performance.")
                compare_rows = pd.DataFrame(
                    {
                        "Adaptive AI (median)": pd.Series(summary_payload.get("adaptive_median", {})),
                        "Trained Q-Learning (median)": pd.Series(summary_payload.get("qlearning_median", {})),
                    }
                )
                compare_rows["Difference (Q-Learning minus Adaptive)"] = compare_rows["Trained Q-Learning (median)"] - compare_rows["Adaptive AI (median)"]
                st.dataframe(compare_rows, width="stretch")

                _SWP_SUMM_KEY = {
                    "throughput": "Throughput — Vehicles Completed",
                    "avg_delay_s": "Average Delay (seconds)",
                    "avg_waiting_time_s": "Average Wait Time (seconds)",
                }
                _avail_cmp_rows = [m for m in _SWP_SUMM_KEY if m in compare_rows.index]
                if _avail_cmp_rows:
                    st.markdown("##### Live Charts: Adaptive AI vs Trained Q-Learning")
                    st.caption("Charts update automatically on each dashboard refresh.")
                    if not enable_heavy_charts:
                        st.info("Historical charts are disabled in sidebar settings.")
                    else:
                        for _cr in _avail_cmp_rows:
                            _cr_label = _SWP_SUMM_KEY[_cr]
                            _cr_df = compare_rows.loc[[_cr], ["Adaptive AI (median)", "Trained Q-Learning (median)"]].T
                            _cr_df.index.name = "Controller"
                            st.markdown(f"**{_cr_label}**")
                            safe_bar_chart(_cr_df)
            elif "baseline_median" in summary_payload and "candidate_median" in summary_payload:
                _bl_cfg = str(summary_payload.get("baseline_config", "Baseline")).replace(".sumocfg", "").replace("scenario_c_rl_", "").replace("_", " ").title()
                _cd_cfg = str(summary_payload.get("candidate_config", "Candidate")).replace(".sumocfg", "").replace("scenario_c_rl_", "").replace("_", " ").title()
                _bl_lbl = f"Baseline: {_bl_cfg} (median)"
                _cd_lbl = f"Candidate: {_cd_cfg} (median)"
                _n_seeds = len(summary_payload.get("seeds", []))
                st.markdown(f"##### Median Performance: {_bl_cfg} vs {_cd_cfg}")
                st.caption(f"Median results across {_n_seeds} random seeds. Lower delay and higher throughput = better performance.")
                _sweep_cmp = pd.DataFrame(
                    {
                        _bl_lbl: pd.Series(summary_payload.get("baseline_median", {})),
                        _cd_lbl: pd.Series(summary_payload.get("candidate_median", {})),
                    }
                )
                _sweep_cmp["Difference (Candidate − Baseline)"] = _sweep_cmp[_cd_lbl] - _sweep_cmp[_bl_lbl]
                st.dataframe(_sweep_cmp, width="stretch")

                _SWP_BC_KEY = {
                    "throughput": "Throughput — Vehicles Completed",
                    "avg_delay_s": "Average Delay (seconds)",
                    "avg_waiting_time_s": "Average Wait Time (seconds)",
                }
                _avail_bc = [m for m in _SWP_BC_KEY if m in _sweep_cmp.index]
                if _avail_bc:
                    st.markdown(f"##### Live Charts: {_bl_cfg} vs {_cd_cfg}")
                    st.caption("Charts update automatically on each dashboard refresh.")
                    if not enable_heavy_charts:
                        st.info("Historical charts are disabled in sidebar settings.")
                    else:
                        for _bc in _avail_bc:
                            _bc_label = _SWP_BC_KEY[_bc]
                            _bc_df = _sweep_cmp.loc[[_bc], [_bl_lbl, _cd_lbl]].T
                            _bc_df.index.name = "Controller"
                            st.markdown(f"**{_bc_label}**")
                            safe_bar_chart(_bc_df)
            with st.expander("Full summary data (JSON)"):
                st.json(summary_payload)
    else:
        st.info("No multi-run summary files found. Run run_seed_sweep.py to generate them.")

    if results_files:
        st.markdown("##### Per-Run Results Table")
        results_choice = st.selectbox(
            "Select results table",
            options=results_files,
            format_func=lambda p: p.name,
            key="sweep_results_choice",
        )
        sweep_df = load_csv(results_choice)
        if not sweep_df.empty:
            st.dataframe(sweep_df, width="stretch")
            group_col = None
            if "controller" in sweep_df.columns:
                group_col = "controller"
            elif "config" in sweep_df.columns:
                group_col = "config"

            if group_col:
                st.markdown("##### Median Results by Controller Type")
                st.caption("Median of all runs, grouped by which controller was used.")
                num_cols = [c for c in sweep_df.columns if pd.api.types.is_numeric_dtype(sweep_df[c])]
                if num_cols:
                    grouped = sweep_df.groupby(group_col, as_index=False)[num_cols].median()
                    st.dataframe(grouped, width="stretch")

                    _SWEEP_KEY = {
                        "throughput": "Throughput — Vehicles Completed",
                        "avg_delay_s": "Average Delay (seconds)",
                        "avg_waiting_time_s": "Average Wait Time (seconds)",
                    }
                    _avail_sweep_k = [m for m in _SWEEP_KEY if m in grouped.columns]
                    if _avail_sweep_k:
                        st.markdown("##### Live Comparison Charts")
                        st.caption("Charts update automatically on each dashboard refresh.")
                        if not enable_heavy_charts:
                            st.info("Historical charts are disabled in sidebar settings.")
                        else:
                            for _sk in _avail_sweep_k:
                                _sg = clean_chart_df(grouped, [_sk], index_col=group_col)
                                if not _sg.empty:
                                    _sg.columns = [_SWEEP_KEY[_sk]]
                                    st.markdown(f"**{_SWEEP_KEY[_sk]}**")
                                    safe_bar_chart(_sg)
                    else:
                        m_choice = st.selectbox("Select metric to chart", num_cols, key="sweep_metric")
                        chart_df = clean_chart_df(grouped, [m_choice], index_col=group_col)
                        if not enable_heavy_charts:
                            st.info("Historical charts are disabled in sidebar settings.")
                        elif not chart_df.empty:
                            safe_bar_chart(chart_df)

                    _seed_col = next((c for c in ["seed", "random_seed"] if c in sweep_df.columns), None)
                    _per_seed_k = [m for m in _SWEEP_KEY if m in sweep_df.columns]
                    if _seed_col and _per_seed_k:
                        with st.expander("Per-run results by seed (how consistent is the AI?)"):
                            st.caption("Each group of bars shows one random seed — reveals whether results are consistent across different traffic patterns.")
                            if not enable_heavy_charts:
                                st.info("Historical charts are disabled in sidebar settings.")
                            else:
                                for _psk in _per_seed_k:
                                    st.markdown(f"**{_SWEEP_KEY[_psk]} by seed**")
                                    _sd_pivot = sweep_df.pivot_table(index=_seed_col, columns=group_col, values=_psk, aggfunc="mean")
                                    _sd_pivot.index.name = "Seed"
                                    _sd_pivot = _sd_pivot.replace([float("inf"), float("-inf")], pd.NA).dropna(how="all")
                                    safe_bar_chart(_sd_pivot)
        else:
            st.warning("The selected results file is empty or could not be read.")
    else:
        st.info("No per-run results CSV found. Run the seed sweep script to generate results.")

with tab_gui:
    st.subheader("Side-by-Side Scenario Comparison Runs")
    st.caption("Results from runs where two scenarios were compared head-to-head. The 'delta' columns show the improvement (or worsening) of the candidate scenario versus the baseline.")

    def _is_valid_compare_payload(path: Path) -> bool:
        payload = load_json(path)
        if not isinstance(payload, dict):
            return False
        payload_dict: dict = payload
        return isinstance(payload_dict.get("baseline_metrics"), dict) and isinstance(payload_dict.get("candidate_metrics"), dict)

    compare_json_files = [p for p in list_files_sorted(results_dir, "*_compare.json") if _is_valid_compare_payload(p)]
    compare_csv_files = list_files_sorted(results_dir, "*_compare.csv")

    if compare_json_files:
        compare_choice = st.selectbox(
            "Select comparison run",
            options=compare_json_files,
            format_func=lambda p: p.name,
            key="gui_compare_choice",
        )
        compare_payload = load_json(compare_choice)
        if isinstance(compare_payload, dict):
            st.markdown("##### Run Details")
            st.json(
                {
                    "Run date/time": compare_payload.get("created_at"),
                    "Baseline scenario (reference)": compare_payload.get("baseline_config"),
                    "Candidate scenario (being tested)": compare_payload.get("candidate_config"),
                }
            )

            baseline_metrics = compare_payload.get("baseline_metrics", {})
            candidate_metrics = compare_payload.get("candidate_metrics", {})
            if isinstance(baseline_metrics, dict) and isinstance(candidate_metrics, dict):
                st.markdown("##### Metric Comparison: Baseline vs Candidate")
                st.caption("'abs_delta' = candidate minus baseline. Negative delay/wait delta means the candidate is better.")
                both = pd.DataFrame(
                    {
                        "Baseline": pd.Series(baseline_metrics),
                        "Candidate": pd.Series(candidate_metrics),
                    }
                )
                both["Difference (Candidate − Baseline)"] = both["Candidate"] - both["Baseline"]
                both["% Change"] = both.apply(
                    lambda r: (r["Difference (Candidate − Baseline)"] / r["Baseline"] * 100.0) if r["Baseline"] else 0.0,
                    axis=1,
                )
                st.dataframe(both, width="stretch")

                _GUI_KEY = {
                    "throughput": "Throughput — Vehicles Completed",
                    "avg_delay_s": "Average Delay (seconds)",
                    "avg_waiting_time_s": "Average Wait Time (seconds)",
                }
                _avail_gui_rows = [m for m in _GUI_KEY if m in both.index]
                if _avail_gui_rows:
                    st.markdown("##### Live Charts: Baseline vs Candidate")
                    st.caption("Charts update automatically when a new comparison run is selected.")
                    if not enable_heavy_charts:
                        st.info("Historical charts are disabled in sidebar settings.")
                    else:
                        for _gm in _avail_gui_rows:
                            _gm_label = _GUI_KEY[_gm]
                            _gm_bar = both.loc[[_gm], ["Baseline", "Candidate"]].T
                            _gm_bar.index.name = "Scenario"
                            st.markdown(f"**{_gm_label}**")
                            safe_bar_chart(_gm_bar)

            with st.expander("Full comparison data (JSON)"):
                st.json(compare_payload)

    if compare_csv_files:
        csv_choice = st.selectbox(
            "Select comparison delta table (CSV)",
            options=compare_csv_files,
            format_func=lambda p: p.name,
            key="gui_compare_csv_choice",
        )
        delta_df = load_csv(csv_choice)
        if not delta_df.empty:
            st.dataframe(delta_df, width="stretch")
    if not compare_json_files and not compare_csv_files:
        st.info("No comparison run results found yet. Run run_gui_compare.py to generate them.")

with tab_benchmark:
    st.subheader("AI Learning Progress: Adaptive vs Trained Q-Learning")
    st.caption(
        "After the AI has been trained (Q-learning), does it perform better than the untrained adaptive controller? "
        "A positive throughput delta and negative delay delta means training improved traffic flow."
    )

    benchmark_summary_files = list_files_sorted(results_dir, "qlearning_train_then_compare*_summary.json")
    benchmark_csv_files = list_files_sorted(results_dir, "qlearning_benchmark*.csv")
    benchmark_md_files = list_files_sorted(results_dir, "qlearning_benchmark*.md")

    if benchmark_summary_files:
        summary_choice = st.selectbox(
            "Select benchmark summary",
            options=benchmark_summary_files,
            format_func=lambda p: p.name,
            key="benchmark_summary_choice",
        )
        summary_payload = load_json(summary_choice)
        if isinstance(summary_payload, dict):
            adaptive = summary_payload.get("adaptive_median", {})
            qlearning = summary_payload.get("qlearning_median", {})
            delta = summary_payload.get("delta_candidate_minus_baseline", {})

            st.markdown("##### Key Differences: Trained Q-Learning vs Adaptive AI")
            c1, c2, c3 = st.columns(3)
            c1.metric(
                "Throughput Δ",
                f"{float(delta.get('throughput', 0.0)):+.2f}",
                help="Change in vehicles completed. Positive = more vehicles finished their journey with the trained AI.",
            )
            c2.metric(
                "Delay Δ (s)",
                f"{float(delta.get('avg_delay_s', 0.0)):+.2f}",
                help="Change in average delay. Negative = vehicles had less delay with the trained AI.",
            )
            c3.metric(
                "Wait Δ (s)",
                f"{float(delta.get('avg_waiting_time_s', 0.0)):+.2f}",
                help="Change in average waiting time at traffic lights. Negative = vehicles waited less with the trained AI.",
            )

            if isinstance(adaptive, dict) and isinstance(qlearning, dict):
                st.markdown("##### Full Metric Comparison Table")
                compare_df = pd.DataFrame(
                    {
                        "Adaptive AI (median)": pd.Series(adaptive),
                        "Trained Q-Learning (median)": pd.Series(qlearning),
                        "Difference (Q-Learning − Adaptive)": pd.Series(delta),
                    }
                )
                st.dataframe(compare_df, width="stretch")

                _BM_KEY = {
                    "throughput": "Throughput — Vehicles Completed",
                    "avg_delay_s": "Average Delay (seconds)",
                    "avg_waiting_time_s": "Average Wait Time (seconds)",
                }
                _avail_bm = [m for m in _BM_KEY if m in adaptive and m in qlearning]
                if _avail_bm:
                    st.markdown("##### Live Comparison Charts")
                    st.caption("Charts update automatically on each dashboard refresh.")
                    if not enable_heavy_charts:
                        st.info("Historical charts are disabled in sidebar settings.")
                    else:
                        for _bm in _avail_bm:
                            _bm_label = _BM_KEY[_bm]
                            _bm_df = pd.DataFrame(
                                {"Adaptive AI (median)": [adaptive[_bm]], "Trained Q-Learning (median)": [qlearning[_bm]]},
                                index=[_bm_label],
                            ).T
                            _bm_df.index.name = "Controller"
                            st.markdown(f"**{_bm_label}**")
                            safe_bar_chart(_bm_df)

            with st.expander("Full benchmark data (JSON)"):
                st.json(summary_payload)
    else:
        st.info("No benchmark results found yet. Run the Q-learning training and comparison script to generate them.")

    if benchmark_csv_files:
        csv_choice = st.selectbox(
            "Select benchmark table (CSV)",
            options=benchmark_csv_files,
            format_func=lambda p: p.name,
            key="benchmark_csv_choice",
        )
        bench_df = load_csv(csv_choice)
        if not bench_df.empty:
            st.dataframe(bench_df, width="stretch")

    if benchmark_md_files:
        md_choice = st.selectbox(
            "Select full benchmark report",
            options=benchmark_md_files,
            format_func=lambda p: p.name,
            key="benchmark_md_choice",
        )
        try:
            md_text = md_choice.read_text(encoding="utf-8")
            st.markdown(md_text)
        except Exception:
            st.warning("Unable to load the selected benchmark report file.")
    else:
        st.info("No full benchmark report found yet.")

with tab_artifacts:
    st.subheader("All Simulation Output Files")
    st.caption("Browse and inspect every results file produced by the simulation runs. Use this to dig into the raw data behind any of the other tabs.")
    all_json = list_files_sorted(results_dir, "*.json")
    all_csv = list_files_sorted(results_dir, "*.csv")
    benchmark_md = list_files_sorted(results_dir, "qlearning_benchmark*.md")

    col_a, col_b, col_c = st.columns(3)
    col_a.metric("JSON result files", len(all_json))
    col_b.metric("CSV result files", len(all_csv))
    col_c.metric("Benchmark reports", len(benchmark_md))

    view_type = st.radio("Browse files by type", ["JSON", "CSV"], horizontal=True)
    if view_type == "JSON" and all_json:
        chosen = st.selectbox("Select a JSON file to inspect", options=all_json, format_func=lambda p: p.name, key="artifact_json")
        payload_json = load_json(chosen)
        st.caption(f"File: {chosen}")
        st.json(payload_json)
    elif view_type == "CSV" and all_csv:
        chosen = st.selectbox("Select a CSV file to inspect", options=all_csv, format_func=lambda p: p.name, key="artifact_csv")
        df_csv = load_csv(chosen)
        st.caption(f"File: {chosen}")
        st.dataframe(df_csv, width="stretch")
    else:
        st.info("No result files found for the selected type.")

st.divider()
st.caption(f"Dashboard last refreshed at: {datetime.now().strftime('%H:%M:%S')}  |  Results folder: {results_dir}")
