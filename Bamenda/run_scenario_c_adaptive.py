import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"
SCENARIO_CFG = ROOT / "scenario_c_rl_adaptive.sumocfg"
SWITCH_LOG_CSV = RESULTS_DIR / "scenario_c_rl_adaptive_switches.csv"

# Leave empty to control ALL traffic lights in the network automatically.
# Populate with specific IDs to restrict control to a subset.
TARGET_TLS_IDS: set[str] = set()


def _ensure_traci_import():
    try:
        import traci  # type: ignore

        return traci
    except Exception:
        pass

    sumo_home = os.environ.get("SUMO_HOME")
    if sumo_home:
        tools = Path(sumo_home) / "tools"
        if tools.exists() and str(tools) not in sys.path:
            sys.path.append(str(tools))

    if not sumo_home:
        where = subprocess.run(
            ["where", "sumo"], capture_output=True, text=True, check=False
        )
        first = where.stdout.strip().splitlines()[0] if where.stdout.strip() else ""
        if first:
            maybe_tools = Path(first).resolve().parent.parent / "tools"
            if maybe_tools.exists() and str(maybe_tools) not in sys.path:
                sys.path.append(str(maybe_tools))

    import traci  # type: ignore

    return traci


traci = _ensure_traci_import()


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    pct = max(0.0, min(1.0, pct))
    pos = (len(values) - 1) * pct
    low = int(pos)
    high = min(low + 1, len(values) - 1)
    if high == low:
        return values[low]
    frac = pos - low
    return values[low] * (1.0 - frac) + values[high] * frac


def _tripinfo_empty_metrics() -> dict:
    return {
        "throughput": 0,
        "avg_delay_s": 0.0,
        "avg_waiting_time_s": 0.0,
        "avg_stops": 0.0,
        "max_waiting_time_s": 0.0,
        "max_waiting_vehicle_id": "",
        "max_delay_s": 0.0,
        "max_delay_vehicle_id": "",
        "max_travel_time_s": 0.0,
        "max_travel_time_vehicle_id": "",
        "p95_waiting_time_s": 0.0,
        "p95_delay_s": 0.0,
        "p95_travel_time_s": 0.0,
    }


def parse_tripinfo(tripinfo_path: Path) -> tuple[dict, list[dict[str, object]]]:
    if not tripinfo_path.exists():
        return _tripinfo_empty_metrics(), []
    try:
        root = ET.parse(tripinfo_path).getroot()
        trips = root.findall("tripinfo")

        if not trips:
            return _tripinfo_empty_metrics(), []

        total_time_loss = 0.0
        total_waiting_time = 0.0
        total_waiting_count = 0.0
        waiting_values: list[float] = []
        delay_values: list[float] = []
        travel_values: list[float] = []
        max_waiting_time = -1.0
        max_waiting_vehicle = ""
        max_delay = -1.0
        max_delay_vehicle = ""
        max_travel = -1.0
        max_travel_vehicle = ""
        trip_rows: list[dict[str, object]] = []

        for t in trips:
            attrs = t.attrib
            veh_id = str(attrs.get("id", ""))
            depart_s = float(attrs.get("depart", 0.0))
            arrival_s = float(attrs.get("arrival", 0.0))
            duration_s = float(attrs.get("duration", 0.0))
            route_length_m = float(attrs.get("routeLength", 0.0))
            time_loss_s = float(attrs.get("timeLoss", 0.0))
            waiting_time_s = float(attrs.get("waitingTime", 0.0))
            waiting_count = float(attrs.get("waitingCount", 0.0))
            depart_delay_s = float(attrs.get("departDelay", 0.0))

            total_time_loss += time_loss_s
            total_waiting_time += waiting_time_s
            total_waiting_count += waiting_count
            waiting_values.append(waiting_time_s)
            delay_values.append(time_loss_s)
            travel_values.append(duration_s)

            if waiting_time_s > max_waiting_time:
                max_waiting_time = waiting_time_s
                max_waiting_vehicle = veh_id
            if time_loss_s > max_delay:
                max_delay = time_loss_s
                max_delay_vehicle = veh_id
            if duration_s > max_travel:
                max_travel = duration_s
                max_travel_vehicle = veh_id

            trip_rows.append(
                {
                    "vehicle_id": veh_id,
                    "depart_s": depart_s,
                    "arrival_s": arrival_s,
                    "duration_s": duration_s,
                    "route_length_m": route_length_m,
                    "time_loss_s": time_loss_s,
                    "waiting_time_s": waiting_time_s,
                    "waiting_count": waiting_count,
                    "depart_delay_s": depart_delay_s,
                    "depart_lane": str(attrs.get("departLane", "")),
                    "arrival_lane": str(attrs.get("arrivalLane", "")),
                    "depart_pos": str(attrs.get("departPos", "")),
                    "arrival_pos": str(attrs.get("arrivalPos", "")),
                    "depart_speed": str(attrs.get("departSpeed", "")),
                    "arrival_speed": str(attrs.get("arrivalSpeed", "")),
                }
            )

        n = len(trips)
        waiting_values.sort()
        delay_values.sort()
        travel_values.sort()
        return {
            "throughput": n,
            "avg_delay_s": total_time_loss / n,
            "avg_waiting_time_s": total_waiting_time / n,
            "avg_stops": total_waiting_count / n,
            "max_waiting_time_s": max(0.0, max_waiting_time),
            "max_waiting_vehicle_id": max_waiting_vehicle,
            "max_delay_s": max(0.0, max_delay),
            "max_delay_vehicle_id": max_delay_vehicle,
            "max_travel_time_s": max(0.0, max_travel),
            "max_travel_time_vehicle_id": max_travel_vehicle,
            "p95_waiting_time_s": _percentile(waiting_values, 0.95),
            "p95_delay_s": _percentile(delay_values, 0.95),
            "p95_travel_time_s": _percentile(travel_values, 0.95),
        }, trip_rows
    except Exception:
        # Fallback for malformed files: regex extraction of tripinfo attributes.
        trip_count = 0
        total_time_loss = 0.0
        total_waiting_time = 0.0
        total_waiting_count = 0.0
        
        pattern_trip = re.compile(r'<tripinfo')
        pattern_time_loss = re.compile(r'timeLoss="([0-9eE+\-.]+)"')
        pattern_waiting_time = re.compile(r'waitingTime="([0-9eE+\-.]+)"')
        pattern_waiting_count = re.compile(r'waitingCount="([0-9eE+\-.]+)"')
        
        try:
            with open(tripinfo_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if pattern_trip.search(line):
                        trip_count += 1
                        for match in pattern_time_loss.findall(line):
                            try:
                                total_time_loss += float(match)
                            except ValueError:
                                continue
                        for match in pattern_waiting_time.findall(line):
                            try:
                                total_waiting_time += float(match)
                            except ValueError:
                                continue
                        for match in pattern_waiting_count.findall(line):
                            try:
                                total_waiting_count += float(match)
                            except ValueError:
                                continue
        except OSError:
            return _tripinfo_empty_metrics(), []
        
        if trip_count == 0:
            return _tripinfo_empty_metrics(), []
        
        return {
            "throughput": trip_count,
            "avg_delay_s": total_time_loss / trip_count,
            "avg_waiting_time_s": total_waiting_time / trip_count,
            "avg_stops": total_waiting_count / trip_count,
            "max_waiting_time_s": 0.0,
            "max_waiting_vehicle_id": "",
            "max_delay_s": 0.0,
            "max_delay_vehicle_id": "",
            "max_travel_time_s": 0.0,
            "max_travel_time_vehicle_id": "",
            "p95_waiting_time_s": 0.0,
            "p95_delay_s": 0.0,
            "p95_travel_time_s": 0.0,
        }, []


def parse_emissions(emission_path: Path) -> dict:
    total_co2 = 0.0
    if not emission_path.exists():
        return {"total_co2_mg": total_co2}
    try:
        root = ET.parse(emission_path).getroot()
        for ts in root.findall("timestep"):
            for veh in ts.findall("vehicle"):
                total_co2 += float(veh.attrib.get("CO2", 0.0))
        return {"total_co2_mg": total_co2}
    except ET.ParseError:
        # Fallback for partially malformed files: sum all CO2 attributes we can read.
        pattern = re.compile(r'CO2="([0-9eE+\-.]+)"')
        try:
            with open(emission_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    for match in pattern.findall(line):
                        try:
                            total_co2 += float(match)
                        except ValueError:
                            continue
        except OSError:
            return {"total_co2_mg": total_co2}
        return {"total_co2_mg": total_co2}


def _as_float(value: object) -> float:
    if isinstance(value, tuple):
        value = value[0] if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return 0.0
    return 0.0


def _as_int(value: object) -> int:
    if isinstance(value, tuple):
        value = value[0] if value else 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0


def candidate_green_phases(tls_id: str) -> list[int]:
    logic = traci.trafficlight.getAllProgramLogics(tls_id)[0]
    green_indexes = []
    for idx, phase in enumerate(logic.phases):
        state = phase.state
        # Keep decision phases only; skip transition/all-red phases.
        if "y" in state or ("G" not in state and "g" not in state):
            continue
        green_indexes.append(idx)
    if not green_indexes:
        green_indexes = [0]
    return green_indexes


def get_tls_lane_counts(tls_id: str) -> dict[str, float]:
    links = traci.trafficlight.getControlledLinks(tls_id)
    lanes: set[str] = set()

    for controlled in links:
        if not controlled:
            continue
        lanes.add(controlled[0][0])

    return {lane: _as_float(traci.lane.getLastStepHaltingNumber(lane)) for lane in lanes}


def _lane_to_edge_id(lane_id: str) -> str:
    if "_" not in lane_id:
        return lane_id
    return lane_id.rsplit("_", 1)[0]


def _edge_reference_lane(edge_id: str) -> str:
    return f"{edge_id}_0"


def _edge_length(edge_id: str) -> float:
    lane_id = _edge_reference_lane(edge_id)
    try:
        return max(1.0, _as_float(traci.lane.getLength(lane_id)))
    except Exception:
        return 1.0


def _edge_max_speed(edge_id: str) -> float:
    lane_id = _edge_reference_lane(edge_id)
    try:
        return max(0.1, _as_float(traci.lane.getMaxSpeed(lane_id)))
    except Exception:
        return 13.9


def get_tls_incoming_edges(tls_id: str) -> set[str]:
    links = traci.trafficlight.getControlledLinks(tls_id)
    edges: set[str] = set()
    for controlled in links:
        if not controlled:
            continue
        from_lane = controlled[0][0]
        edges.add(_lane_to_edge_id(from_lane))
    return edges


def get_neighboring_tls(tls_id: str, all_tls_ids: list[str]) -> set[str]:
    """
    Get TLS that are directly connected (share outgoing/incoming edges).
    Returns set of neighbor TLS IDs.
    """
    neighbors: set[str] = set()
    try:
        # Get outgoing edges from current TLS
        links = traci.trafficlight.getControlledLinks(tls_id)
        outgoing_edges = set()
        for controlled in links:
            if not controlled:
                continue
            to_lane = controlled[0][1] if len(controlled[0]) > 1 else ""
            if to_lane:
                to_edge = to_lane.rsplit("_", 1)[0] if "_" in to_lane else to_lane
                outgoing_edges.add(to_edge)
        
        # Find other TLS that have these edges as incoming
        for other_tls in all_tls_ids:
            if other_tls == tls_id:
                continue
            try:
                other_incoming = get_tls_incoming_edges(other_tls)
                if outgoing_edges & other_incoming:  # If there's overlap
                    neighbors.add(other_tls)
            except Exception:
                continue
    except Exception:
        pass
    
    return neighbors


def get_tls_outgoing_edges(tls_id: str) -> set[str]:
    """Get all edges that leave this TLS junction (via outgoing lanes)."""
    links = traci.trafficlight.getControlledLinks(tls_id)
    edges: set[str] = set()
    for controlled in links:
        if not controlled:
            continue
        # Each link is (from_lane, to_lane, ...)
        to_lane = controlled[0][1]
        edges.add(_lane_to_edge_id(to_lane))
    return edges


def check_downstream_blocking(
    outgoing_edges: set[str],
    downstream_occupancy_threshold: float,
) -> bool:
    """
    Check if ANY outgoing edge is sufficiently congested to prevent flow.
    Returns True if downstream is blocked (green should be suppressed).
    
    Strategy: Check for halting vehicles on outgoing edges. If vehicles are
    queuing/halting on the exit, it means the next intersection is congested.
    Also check occupancy as secondary signal.
    """
    if not outgoing_edges:
        return False
    
    # Check each outgoing edge for signs of downstream blockage
    for edge_id in outgoing_edges:
        try:
            halting = _as_float(traci.edge.getLastStepHaltingNumber(edge_id))
            occupancy = _as_float(traci.edge.getLastStepOccupancy(edge_id))
            mean_speed = _as_float(traci.edge.getLastStepMeanSpeed(edge_id))
            max_speed = _edge_max_speed(edge_id)
            speed_ratio = mean_speed / max_speed if max_speed > 0 else 1.0
            
            # Downstream is blocked if:
            # 1. There are halting vehicles on the exit (vehicles can't move), OR
            # 2. High occupancy with very low speed (queue forming on exit)
            halting_on_exit = halting >= 2  # Any queued vehicles indicate blockage
            occupancy_and_slow = occupancy >= downstream_occupancy_threshold and speed_ratio <= 0.3
            
            if halting_on_exit or occupancy_and_slow:
                return True
        except Exception:
            continue
    
    return False


def edge_is_congested(
    edge_id: str,
    jam_halting_threshold: float,
    jam_occupancy_threshold: float,
    jam_speed_ratio_threshold: float,
) -> bool:
    halting = _as_float(traci.edge.getLastStepHaltingNumber(edge_id))
    occupancy = _as_float(traci.edge.getLastStepOccupancy(edge_id))
    mean_speed = _as_float(traci.edge.getLastStepMeanSpeed(edge_id))
    max_speed = _edge_max_speed(edge_id)
    speed_ratio = mean_speed / max_speed

    return (
        halting >= jam_halting_threshold
        or occupancy >= jam_occupancy_threshold
        or speed_ratio <= jam_speed_ratio_threshold
    )


def set_edge_travel_time_penalty(edge_id: str, congested: bool) -> None:
    length = _edge_length(edge_id)
    max_speed = _edge_max_speed(edge_id)
    free_flow_tt = length / max_speed
    mean_speed = max(0.1, _as_float(traci.edge.getLastStepMeanSpeed(edge_id)))
    measured_tt = length / mean_speed

    if congested:
        penalty_tt = max(measured_tt, free_flow_tt) * 2.5
        traci.edge.adaptTraveltime(edge_id, penalty_tt)
    else:
        traci.edge.adaptTraveltime(edge_id, free_flow_tt)


def reroute_vehicles_from_congested_edges(
    congested_edges: set[str],
    reroute_min_wait: float,
    max_reroutes_per_edge: int,
) -> int:
    rerouted = 0
    per_edge_limit = max(1, max_reroutes_per_edge)

    for edge_id in congested_edges:
        vehicle_ids = traci.edge.getLastStepVehicleIDs(edge_id)
        candidates = 0
        for veh_id in vehicle_ids:
            if candidates >= per_edge_limit:
                break
            waiting_time = _as_float(traci.vehicle.getWaitingTime(veh_id))
            if waiting_time < reroute_min_wait:
                continue

            try:
                traci.vehicle.rerouteTraveltime(veh_id)
                rerouted += 1
                candidates += 1
            except Exception:
                continue

    return rerouted


def predicted_queue_score_for_phase(
    tls_id: str,
    phase_index: int,
    current_lane_counts: dict[str, float],
    prev_lane_counts: dict[str, float],
    trend_weight: float,
) -> float:
    logic = traci.trafficlight.getAllProgramLogics(tls_id)[0]
    state = logic.phases[phase_index].state
    links = traci.trafficlight.getControlledLinks(tls_id)

    score = 0.0
    for link_idx, controlled in enumerate(links):
        if link_idx >= len(state):
            break
        if state[link_idx] not in ("G", "g"):
            continue
        if not controlled:
            continue

        from_lane = controlled[0][0]
        current_q = current_lane_counts.get(from_lane, 0.0)
        prev_q = prev_lane_counts.get(from_lane, current_q)
        predicted_q = max(0.0, current_q + trend_weight * (current_q - prev_q))
        score += predicted_q

    return score


def predicted_lane_counts(
    current_lane_counts: dict[str, float],
    prev_lane_counts: dict[str, float],
    trend_weight: float,
) -> dict[str, float]:
    predicted: dict[str, float] = {}
    for lane, current_q in current_lane_counts.items():
        prev_q = prev_lane_counts.get(lane, current_q)
        predicted[lane] = round(
            max(0.0, current_q + trend_weight * (current_q - prev_q)),
            3,
        )
    return predicted


def phase_scores_for_tls(
    tls_id: str,
    current_lane_counts: dict[str, float],
    prev_lane_counts: dict[str, float],
    trend_weight: float,
) -> dict[int, float]:
    return {
        phase_index: round(
            predicted_queue_score_for_phase(
                tls_id,
                phase_index,
                current_lane_counts,
                prev_lane_counts,
                trend_weight,
            ),
            3,
        )
        for phase_index in candidate_green_phases(tls_id)
    }


def anticipated_tls_pressure(
    current_lane_counts: dict[str, float],
    prev_lane_counts: dict[str, float],
    trend_weight: float,
) -> float:
    pressure = 0.0
    for lane, current_q in current_lane_counts.items():
        prev_q = prev_lane_counts.get(lane, current_q)
        predicted_q = max(0.0, current_q + trend_weight * (current_q - prev_q))
        pressure += predicted_q
    return pressure


def adaptive_green_extension_s(pressure: float) -> int:
    if pressure >= 12:
        return 20
    if pressure >= 8:
        return 14
    if pressure >= 5:
        return 8
    if pressure >= 3:
        return 4
    return 0


def phase_serves_target_edges(
    tls_id: str,
    phase_index: int,
    target_edges: set[str],
) -> bool:
    if not target_edges:
        return False

    logic = traci.trafficlight.getAllProgramLogics(tls_id)[0]
    state = logic.phases[phase_index].state
    links = traci.trafficlight.getControlledLinks(tls_id)

    for link_idx, controlled in enumerate(links):
        if link_idx >= len(state) or state[link_idx] not in ("G", "g"):
            continue
        if not controlled:
            continue
        to_lane = controlled[0][1]
        to_edge = _lane_to_edge_id(to_lane)
        if to_edge in target_edges:
            return True

    return False


def build_corridor_edge_sets(corridor_prefixes: list[str]) -> dict[str, set[str]]:
    all_edges = traci.edge.getIDList()
    corridor_edges: dict[str, set[str]] = {}
    for prefix in corridor_prefixes:
        corridor_edges[prefix] = {edge_id for edge_id in all_edges if edge_id.startswith(prefix)}
    return corridor_edges


def build_corridor_feeder_edges(target_edges: set[str]) -> set[str]:
    feeder_edges: set[str] = set()
    for edge_id in traci.edge.getIDList():
        if edge_id in target_edges or edge_id.startswith(":"):
            continue
        try:
            links = traci.lane.getLinks(_edge_reference_lane(edge_id))
        except Exception:
            continue

        for link in links:
            if len(link) < 1:
                continue
            to_lane = link[0]
            to_edge = _lane_to_edge_id(to_lane)
            if to_edge in target_edges:
                feeder_edges.add(edge_id)
                break
    return feeder_edges


def corridor_pressure(target_edges: set[str]) -> tuple[float, int]:
    total_halting = 0.0
    congested_count = 0
    for edge_id in target_edges:
        halting = _as_float(traci.edge.getLastStepHaltingNumber(edge_id))
        occupancy = _as_float(traci.edge.getLastStepOccupancy(edge_id))
        total_halting += halting
        if halting >= 3 or occupancy >= 25.0:
            congested_count += 1
    return total_halting, congested_count


def run_adaptive_control(
    scenario_cfg: Path = SCENARIO_CFG,
    end_time: int = 3600,
    decision_interval: int = 30,
    min_green_time: int = 30,
    trend_weight: float = 0.5,
    switch_threshold: float = 4.0,
    use_gui: bool = True,
    step_delay_ms: int = 0,
    tls_filter: set[str] | None = None,
    adaptive_top_k: int = 20,
    min_queue_to_act: float = 6.0,
    auto_focus_switches: bool = False,
    focus_mode: str = "hotspot",
    focus_every_n_switches: int = 1,
    focus_hotspot_interval: int = 30,
    focus_min_pressure: float = 8.0,
    focus_zoom: float = 2500.0,
    reroute_interval: int = 15,
    jam_halting_threshold: float = 8.0,
    jam_occupancy_threshold: float = 35.0,
    jam_speed_ratio_threshold: float = 0.35,
    reroute_min_wait: float = 20.0,
    max_reroutes_per_edge: int = 8,
    jam_priority_queue_threshold: float = 18.0,
    jam_priority_green_s: int = 55,
    downstream_occupancy_threshold: float = 30.0,
    enable_spillback_blocking: bool = False,
    enable_neighbor_coordination: bool = False,
    neighbor_hold_steps: int = 8,
    enable_corridor_metering: bool = False,
    corridor_prefixes: tuple[str, ...] = ("93471733", "93712106"),
    corridor_halting_threshold: float = 12.0,
    corridor_congested_edges_threshold: int = 2,
    random_seed: int | None = None,
    tripinfo_output_path: Path | None = None,
    emission_output_path: Path | None = None,
    switch_log_path: Path | None = None,
    vehicle_passages_output_path: Path | None = None,
    traffic_extremes_output_path: Path | None = None,
    traffic_extremes_top_n: int = 50,
    hotspot_report_tls: str | None = None,
    hotspot_report_tls_list: set[str] | None = None,
    hotspot_report_output_path: Path | None = None,
    log_events: bool = False,
    live_metrics_output_path: Path | None = None,
    live_metrics_interval: int = 10,
) -> dict:
    RESULTS_DIR.mkdir(exist_ok=True)
    tripinfo_path = tripinfo_output_path or (RESULTS_DIR / "scenario_c_rl_adaptive_tripinfo.xml")
    emission_path = emission_output_path or (RESULTS_DIR / "scenario_c_rl_adaptive_emissions.xml")
    switch_log_output = switch_log_path or SWITCH_LOG_CSV
    hotspot_report_output = hotspot_report_output_path

    sumo_binary = "sumo-gui" if use_gui else "sumo"
    sumo_cmd = [
        sumo_binary,
        "-c",
        str(scenario_cfg),
        "--tripinfo-output",
        str(tripinfo_path),
        "--emission-output",
        str(emission_path),
        "--start",
        "true",
        "--quit-on-end",
        "true",
        "--duration-log.disable",
        "true",
        "--no-step-log",
        "true",
    ]
    if random_seed is not None:
        sumo_cmd.extend(["--seed", str(random_seed)])

    traci.start(sumo_cmd)

    def _focus_on_tls(tls_id: str) -> None:
        try:
            x, y = traci.junction.getPosition(tls_id)
            traci.gui.setOffset("View #0", x, y)
            traci.gui.setZoom("View #0", focus_zoom)
        except Exception:
            # Ignore GUI focus issues and keep simulation running.
            return

    all_tls = traci.trafficlight.getIDList()
    if tls_filter:
        controlled = [tls for tls in all_tls if tls in tls_filter]
    else:
        controlled = list(all_tls)

    phase_candidates = {tls: candidate_green_phases(tls) for tls in controlled}
    prev_counts = {tls: {} for tls in controlled}
    last_switch_step = {tls: -10**9 for tls in controlled}
    phase_hold_until = {tls: -10**9 for tls in controlled}
    switch_events: list[dict] = []
    switched_tls: set[str] = set()
    incoming_edges_by_tls = {tls: get_tls_incoming_edges(tls) for tls in controlled}
    outgoing_edges_by_tls = {tls: get_tls_outgoing_edges(tls) for tls in controlled}
    monitored_edges: set[str] = set()
    for edges in incoming_edges_by_tls.values():
        monitored_edges.update(edges)
    rerouted_vehicle_count = 0
    congested_edge_events = 0
    hotspot_focus_events = 0
    green_extensions_applied = 0
    spillback_suppressions = 0
    coordination_deferrals = 0
    corridor_metering_deferrals = 0
    corridor_extension_suppressions = 0
    hotspot_rows: list[dict[str, object]] = []

    report_tls_set: set[str] = set()
    if hotspot_report_tls:
        report_tls_set.add(hotspot_report_tls)
    if hotspot_report_tls_list:
        report_tls_set.update(hotspot_report_tls_list)

    def _write_live_metrics(
        step_value: int,
        state: str,
        top_hotspots: list[dict[str, float]] | None = None,
        final_metrics: dict | None = None,
    ) -> None:
        if not live_metrics_output_path:
            return
        try:
            min_expected_vehicles = _as_int(traci.simulation.getMinExpectedNumber())
        except Exception:
            min_expected_vehicles = 0
        payload: dict[str, object] = {
            "state": state,
            "step": step_value,
            "end_time": end_time,
            "progress_pct": round((step_value / max(1, end_time)) * 100.0, 2),
            "min_expected_vehicles": min_expected_vehicles,
            "controlled_tls": len(controlled),
            "switch_count": len(switch_events),
            "adaptive_tls_switched": len(switched_tls),
            "rerouted_vehicles": rerouted_vehicle_count,
            "congested_edge_events": congested_edge_events,
            "hotspot_focus_events": hotspot_focus_events,
            "top_hotspots": top_hotspots or [],
        }
        if final_metrics is not None:
            payload["metrics"] = final_metrics
        tmp_path = live_metrics_output_path.with_suffix(live_metrics_output_path.suffix + ".tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, live_metrics_output_path)
        except PermissionError:
            # On Windows, file readers may briefly lock telemetry files.
            # Skip this frame instead of failing the whole simulation.
            return

    neighbors_by_tls: dict[str, set[str]] = {}
    if enable_neighbor_coordination:
        for tls_id in controlled:
            neighbors_by_tls[tls_id] = get_neighboring_tls(tls_id, controlled)

    corridor_edges_by_prefix: dict[str, set[str]] = {}
    corridor_feeder_edges_by_prefix: dict[str, set[str]] = {}
    active_corridors: set[str] = set()
    if enable_corridor_metering:
        corridor_edges_by_prefix = build_corridor_edge_sets(list(corridor_prefixes))
        for prefix, target_edges in corridor_edges_by_prefix.items():
            corridor_feeder_edges_by_prefix[prefix] = build_corridor_feeder_edges(target_edges)
            monitored_edges.update(target_edges)
            monitored_edges.update(corridor_feeder_edges_by_prefix[prefix])

    if log_events:
        print("Adaptive control active for TLS:", ", ".join(controlled))
    else:
        print(f"Adaptive control active for {len(controlled)} TLS")

    _write_live_metrics(0, "starting")

    step = 0
    sumo_disconnected = False
    while step < end_time and _as_int(traci.simulation.getMinExpectedNumber()) > 0:
        try:
            traci.simulationStep()
        except Exception as exc:
            fatal_cls = getattr(getattr(traci, "exceptions", None), "FatalTraCIError", None)
            if fatal_cls is not None and isinstance(exc, fatal_cls):
                sumo_disconnected = True
                print("SUMO connection closed unexpectedly; finishing with partial results.")
                _write_live_metrics(step, "disconnected")
                break
            raise

        if use_gui and step_delay_ms > 0:
            time.sleep(step_delay_ms / 1000.0)

        if step % decision_interval == 0:
            current_counts_by_tls: dict[str, dict[str, float]] = {}
            queue_totals: list[tuple[str, float]] = []
            pressure_by_tls: dict[str, float] = {}
            active_corridors = set()

            for tls_id in controlled:
                current_counts = get_tls_lane_counts(tls_id)
                current_counts_by_tls[tls_id] = current_counts
                previous_counts = prev_counts[tls_id]
                pressure = anticipated_tls_pressure(
                    current_counts,
                    previous_counts,
                    trend_weight,
                )
                pressure_by_tls[tls_id] = pressure
                queue_totals.append((tls_id, pressure))

            for report_tls in report_tls_set:
                if report_tls not in current_counts_by_tls:
                    continue

                hotspot_current_counts = current_counts_by_tls[report_tls]
                hotspot_previous_counts = prev_counts[report_tls]
                hotspot_phase_scores = phase_scores_for_tls(
                    report_tls,
                    hotspot_current_counts,
                    hotspot_previous_counts,
                    trend_weight,
                )
                hotspot_current_phase = traci.trafficlight.getPhase(report_tls)
                hotspot_best_phase = (
                    max(hotspot_phase_scores, key=hotspot_phase_scores.get)
                    if hotspot_phase_scores
                    else hotspot_current_phase
                )
                hotspot_current_score = round(
                    hotspot_phase_scores.get(hotspot_current_phase, 0.0),
                    3,
                )
                hotspot_best_score = round(
                    hotspot_phase_scores.get(hotspot_best_phase, hotspot_current_score),
                    3,
                )
                hotspot_pressure = round(
                    pressure_by_tls.get(report_tls, 0.0),
                    3,
                )
                hotspot_max_lane_q = round(
                    max(hotspot_current_counts.values()) if hotspot_current_counts else 0.0,
                    3,
                )
                hotspot_jam_priority = (
                    hotspot_pressure >= jam_priority_queue_threshold
                    or hotspot_max_lane_q >= jam_priority_queue_threshold / 2.0
                )
                hotspot_downstream_blocked = (
                    enable_spillback_blocking
                    and check_downstream_blocking(
                        outgoing_edges_by_tls[report_tls],
                        downstream_occupancy_threshold,
                    )
                )
                hotspot_rows.append(
                    {
                        "step": step,
                        "tls_id": report_tls,
                        "active": hotspot_pressure >= min_queue_to_act,
                        "current_phase": hotspot_current_phase,
                        "best_phase": hotspot_best_phase,
                        "current_score": hotspot_current_score,
                        "best_score": hotspot_best_score,
                        "gain": round(hotspot_best_score - hotspot_current_score, 3),
                        "pressure": hotspot_pressure,
                        "max_lane_q": hotspot_max_lane_q,
                        "jam_priority_active": hotspot_jam_priority,
                        "downstream_blocked": hotspot_downstream_blocked,
                        "hold_remaining": max(0, phase_hold_until[report_tls] - step),
                        "phase_scores_json": json.dumps(hotspot_phase_scores, sort_keys=True),
                        "lane_counts_json": json.dumps(hotspot_current_counts, sort_keys=True),
                        "predicted_lane_counts_json": json.dumps(
                            predicted_lane_counts(
                                hotspot_current_counts,
                                hotspot_previous_counts,
                                trend_weight,
                            ),
                            sort_keys=True,
                        ),
                    }
                )

            if enable_corridor_metering:
                for prefix, target_edges in corridor_edges_by_prefix.items():
                    total_halting, congested_count = corridor_pressure(target_edges)
                    if (
                        total_halting >= corridor_halting_threshold
                        or congested_count >= corridor_congested_edges_threshold
                    ):
                        active_corridors.add(prefix)

            if use_gui and auto_focus_switches and focus_mode == "hotspot":
                hotspot_stride = max(1, focus_hotspot_interval)
                if step % hotspot_stride == 0 and pressure_by_tls:
                    hotspot_tls, hotspot_pressure = max(
                        pressure_by_tls.items(),
                        key=lambda kv: kv[1],
                    )
                    if hotspot_pressure >= focus_min_pressure:
                        _focus_on_tls(hotspot_tls)
                        hotspot_focus_events += 1

            if step % max(1, live_metrics_interval) == 0:
                top_hotspots = [
                    {"tls_id": tls_id, "pressure": round(pressure, 3)}
                    for tls_id, pressure in sorted(queue_totals, key=lambda x: x[1], reverse=True)[:5]
                ]
                _write_live_metrics(step, "running", top_hotspots=top_hotspots)

            active_tls: set[str] = {
                tls_id for tls_id, total_q in queue_totals if total_q >= min_queue_to_act
            }
            if adaptive_top_k > 0:
                top_tls = sorted(queue_totals, key=lambda x: x[1], reverse=True)[:adaptive_top_k]
                active_tls.update(tls_id for tls_id, _ in top_tls)

            for tls_id in active_tls:
                candidates = phase_candidates[tls_id]
                current_phase = traci.trafficlight.getPhase(tls_id)
                if current_phase not in candidates:
                    continue

                # Respect any explicit phase duration previously applied.
                if step < phase_hold_until[tls_id]:
                    continue

                # Use longer hold for junctions already in jam-priority state so
                # the extended green phase has time to actually drain the queue
                # before the controller can switch away again.
                _pre_pressure = pressure_by_tls.get(tls_id, 0.0)
                _effective_hold = (
                    jam_priority_green_s
                    if _pre_pressure >= jam_priority_queue_threshold
                    else min_green_time
                )
                if step - last_switch_step[tls_id] < _effective_hold:
                    continue

                current_counts = current_counts_by_tls[tls_id]
                previous_counts = prev_counts[tls_id]

                current_score = predicted_queue_score_for_phase(
                    tls_id,
                    current_phase,
                    current_counts,
                    previous_counts,
                    trend_weight,
                )

                best_phase = max(
                    candidates,
                    key=lambda p: predicted_queue_score_for_phase(
                        tls_id, p, current_counts, previous_counts, trend_weight
                    ),
                )
                best_score = predicted_queue_score_for_phase(
                    tls_id,
                    best_phase,
                    current_counts,
                    previous_counts,
                    trend_weight,
                )

                current_pressure = pressure_by_tls.get(tls_id, 0.0)
                max_lane_q = max(current_counts.values()) if current_counts else 0.0
                jam_priority_active = (
                    current_pressure >= jam_priority_queue_threshold
                    or max_lane_q >= jam_priority_queue_threshold / 2.0
                )

                metered_best_phase = False
                metered_current_phase = False
                if enable_corridor_metering and active_corridors:
                    for prefix in active_corridors:
                        target_edges = corridor_edges_by_prefix.get(prefix, set())
                        if phase_serves_target_edges(tls_id, best_phase, target_edges):
                            metered_best_phase = True
                        if phase_serves_target_edges(tls_id, current_phase, target_edges):
                            metered_current_phase = True

                # Check downstream blocking before applying green decisions
                outgoing_edges = outgoing_edges_by_tls[tls_id]
                downstream_blocked = (
                    enable_spillback_blocking 
                    and check_downstream_blocking(outgoing_edges, downstream_occupancy_threshold)
                )

                if jam_priority_active:
                    # In jam-priority mode, still allow phase switches for jam relief
                    # but suppress EXTENSION (extra green), not the base switch
                    if best_phase != current_phase:
                        traci.trafficlight.setPhase(tls_id, best_phase)
                        last_switch_step[tls_id] = step
                        switched_tls.add(tls_id)
                        event = {
                            "step": step,
                            "tls_id": tls_id,
                            "from_phase": current_phase,
                            "to_phase": best_phase,
                            "gain": round(best_score - current_score, 3),
                        }
                        switch_events.append(event)
                        if log_events:
                            print(
                                f"[step {step}] JAM-PRIORITY switch tls={tls_id} "
                                f"phase {current_phase}->{best_phase} pred_gain={event['gain']}"
                            )
                    
                    # Apply full green duration only if downstream not blocked
                    if downstream_blocked:
                        # Use reduced green if blocked
                        hold_s = max(1, int(min_green_time))
                        traci.trafficlight.setPhaseDuration(tls_id, float(hold_s))
                        phase_hold_until[tls_id] = max(phase_hold_until[tls_id], step + hold_s)
                        spillback_suppressions += 1
                    else:
                        hold_s = max(1, int(max(min_green_time, jam_priority_green_s)))
                        traci.trafficlight.setPhaseDuration(tls_id, float(hold_s))
                        phase_hold_until[tls_id] = max(phase_hold_until[tls_id], step + hold_s)
                        green_extensions_applied += 1
                    
                    if use_gui and auto_focus_switches and focus_mode == "switch":
                        n = max(1, focus_every_n_switches)
                        if len(switch_events) % n == 0:
                            _focus_on_tls(tls_id)
                    continue

                # Normal adaptive phase switching (allow switches, suppress extension if blocked)
                if best_phase != current_phase and (best_score - current_score) >= switch_threshold:
                    if enable_corridor_metering and active_corridors and metered_best_phase and not metered_current_phase:
                        corridor_metering_deferrals += 1
                        continue

                    if enable_neighbor_coordination:
                        hold = max(0, neighbor_hold_steps)
                        neighbors = neighbors_by_tls.get(tls_id, set())
                        if any((step - last_switch_step.get(n, -10**9)) < hold for n in neighbors):
                            coordination_deferrals += 1
                            continue

                    traci.trafficlight.setPhase(tls_id, best_phase)
                    last_switch_step[tls_id] = step
                    switched_tls.add(tls_id)
                    
                    # Apply green extension only if downstream not blocked
                    if not downstream_blocked:
                        extra_green = adaptive_green_extension_s(pressure_by_tls.get(tls_id, 0.0))
                        if extra_green > 0:
                            hold_s = max(1, int(round(min_green_time + extra_green)))
                            traci.trafficlight.setPhaseDuration(tls_id, float(hold_s))
                            phase_hold_until[tls_id] = max(phase_hold_until[tls_id], step + hold_s)
                            green_extensions_applied += 1
                    else:
                        spillback_suppressions += 1
                    
                    event = {
                        "step": step,
                        "tls_id": tls_id,
                        "from_phase": current_phase,
                        "to_phase": best_phase,
                        "gain": round(best_score - current_score, 3),
                    }
                    switch_events.append(event)
                    if log_events:
                        print(
                            f"[step {step}] switch tls={tls_id} phase {current_phase}->{best_phase} "
                            f"pred_gain={event['gain']}"
                        )
                    if use_gui and auto_focus_switches:
                        if focus_mode == "switch":
                            n = max(1, focus_every_n_switches)
                            if len(switch_events) % n == 0:
                                _focus_on_tls(tls_id)

                else:
                    # No phase switch, but can apply green extension if downstream not blocked
                    if not downstream_blocked:
                        extra_green = adaptive_green_extension_s(pressure_by_tls.get(tls_id, 0.0))
                        if enable_corridor_metering and active_corridors and metered_current_phase:
                            corridor_extension_suppressions += 1
                            extra_green = 0
                        if extra_green > 0:
                            hold_s = max(1, int(round(min_green_time + extra_green)))
                            traci.trafficlight.setPhaseDuration(tls_id, float(hold_s))
                            phase_hold_until[tls_id] = max(phase_hold_until[tls_id], step + hold_s)
                            green_extensions_applied += 1
                    else:
                        # Downstream is blocked, suppress extension but keep current phase
                        spillback_suppressions += 1

            for tls_id in controlled:
                prev_counts[tls_id] = current_counts_by_tls[tls_id]

        if reroute_interval > 0 and step % reroute_interval == 0:
            congested_edges: set[str] = set()
            for edge_id in monitored_edges:
                congested = edge_is_congested(
                    edge_id,
                    jam_halting_threshold=jam_halting_threshold,
                    jam_occupancy_threshold=jam_occupancy_threshold,
                    jam_speed_ratio_threshold=jam_speed_ratio_threshold,
                )
                set_edge_travel_time_penalty(edge_id, congested)
                if congested:
                    congested_edges.add(edge_id)

            if enable_corridor_metering and active_corridors:
                for prefix in active_corridors:
                    for edge_id in corridor_edges_by_prefix.get(prefix, set()):
                        set_edge_travel_time_penalty(edge_id, True)
                        congested_edges.add(edge_id)
                    for edge_id in corridor_feeder_edges_by_prefix.get(prefix, set()):
                        set_edge_travel_time_penalty(edge_id, True)
                        congested_edges.add(edge_id)

            if congested_edges:
                congested_edge_events += len(congested_edges)
                rerouted_now = reroute_vehicles_from_congested_edges(
                    congested_edges,
                    reroute_min_wait=reroute_min_wait,
                    max_reroutes_per_edge=max_reroutes_per_edge,
                )
                rerouted_vehicle_count += rerouted_now
                if rerouted_now > 0 and log_events:
                    print(
                        f"[step {step}] reroute congested_edges={len(congested_edges)} "
                        f"vehicles_rerouted={rerouted_now}"
                    )

        step += 1

    _write_live_metrics(step, "finalizing")

    try:
        traci.close()
    except Exception:
        pass

    with open(switch_log_output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["step", "tls_id", "from_phase", "to_phase", "gain"]
        )
        writer.writeheader()
        for event in switch_events:
            writer.writerow(event)

    if report_tls_set and hotspot_report_output and hotspot_rows:
        with open(hotspot_report_output, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "step",
                    "tls_id",
                    "active",
                    "current_phase",
                    "best_phase",
                    "current_score",
                    "best_score",
                    "gain",
                    "pressure",
                    "max_lane_q",
                    "jam_priority_active",
                    "downstream_blocked",
                    "hold_remaining",
                    "phase_scores_json",
                    "lane_counts_json",
                    "predicted_lane_counts_json",
                ],
            )
            writer.writeheader()
            for row in hotspot_rows:
                writer.writerow(row)

    metrics, trip_rows = parse_tripinfo(tripinfo_path)
    metrics.update(parse_emissions(emission_path))
    metrics["controlled_tls"] = len(controlled)
    metrics["switch_count"] = len(switch_events)
    metrics["adaptive_tls_switched"] = len(switched_tls)
    metrics["rerouted_vehicles"] = rerouted_vehicle_count
    metrics["congested_edge_events"] = congested_edge_events
    metrics["hotspot_focus_events"] = hotspot_focus_events
    metrics["green_extensions_applied"] = green_extensions_applied
    metrics["spillback_suppressions"] = spillback_suppressions
    metrics["coordination_deferrals"] = coordination_deferrals
    metrics["corridor_metering_deferrals"] = corridor_metering_deferrals
    metrics["corridor_extension_suppressions"] = corridor_extension_suppressions
    metrics["completed_steps"] = step
    metrics["sumo_disconnected"] = sumo_disconnected

    if vehicle_passages_output_path and trip_rows:
        with open(vehicle_passages_output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "vehicle_id",
                    "depart_s",
                    "arrival_s",
                    "duration_s",
                    "route_length_m",
                    "time_loss_s",
                    "waiting_time_s",
                    "waiting_count",
                    "depart_delay_s",
                    "depart_lane",
                    "arrival_lane",
                    "depart_pos",
                    "arrival_pos",
                    "depart_speed",
                    "arrival_speed",
                ],
            )
            writer.writeheader()
            for row in trip_rows:
                writer.writerow(row)

    if traffic_extremes_output_path and trip_rows:
        ranked_rows = sorted(
            trip_rows,
            key=lambda r: (
                float(r.get("waiting_time_s", 0.0)),
                float(r.get("time_loss_s", 0.0)),
                float(r.get("duration_s", 0.0)),
            ),
            reverse=True,
        )
        top_n = max(1, int(traffic_extremes_top_n))
        with open(traffic_extremes_output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "rank",
                    "vehicle_id",
                    "waiting_time_s",
                    "time_loss_s",
                    "duration_s",
                    "route_length_m",
                    "waiting_count",
                    "depart_s",
                    "arrival_s",
                ],
            )
            writer.writeheader()
            for idx, row in enumerate(ranked_rows[:top_n], start=1):
                writer.writerow(
                    {
                        "rank": idx,
                        "vehicle_id": row.get("vehicle_id", ""),
                        "waiting_time_s": row.get("waiting_time_s", 0.0),
                        "time_loss_s": row.get("time_loss_s", 0.0),
                        "duration_s": row.get("duration_s", 0.0),
                        "route_length_m": row.get("route_length_m", 0.0),
                        "waiting_count": row.get("waiting_count", 0.0),
                        "depart_s": row.get("depart_s", 0.0),
                        "arrival_s": row.get("arrival_s", 0.0),
                    }
                )

    _write_live_metrics(step, "completed", final_metrics=metrics)
    return metrics


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Scenario C adaptive control with visible TLS switching in SUMO GUI."
    )
    parser.add_argument("--end-time", type=int, default=3600)
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Optional SUMO random seed for reproducible experiments.",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=str(SCENARIO_CFG),
        help="Path to SUMO scenario config (.sumocfg).",
    )
    parser.add_argument(
        "--tripinfo-output",
        type=str,
        default=str(RESULTS_DIR / "scenario_c_rl_adaptive_tripinfo.xml"),
        help="Path for SUMO tripinfo XML output.",
    )
    parser.add_argument(
        "--emission-output",
        type=str,
        default=str(RESULTS_DIR / "scenario_c_rl_adaptive_emissions.xml"),
        help="Path for SUMO emissions XML output.",
    )
    parser.add_argument(
        "--switch-log-output",
        type=str,
        default=str(SWITCH_LOG_CSV),
        help="Path for switch event CSV output.",
    )
    parser.add_argument(
        "--vehicle-passages-output",
        type=str,
        default=str(RESULTS_DIR / "scenario_c_rl_adaptive_vehicle_passages.csv"),
        help="Path for per-vehicle trip passage CSV output.",
    )
    parser.add_argument(
        "--traffic-extremes-output",
        type=str,
        default=str(RESULTS_DIR / "scenario_c_rl_adaptive_traffic_extremes.csv"),
        help="Path for top worst-traffic vehicles CSV output.",
    )
    parser.add_argument(
        "--traffic-extremes-top-n",
        type=int,
        default=50,
        help="Number of vehicles to include in worst-traffic output ranking.",
    )
    parser.add_argument(
        "--metrics-output",
        type=str,
        default=str(RESULTS_DIR / "scenario_c_rl_adaptive_metrics.json"),
        help="Path for summary metrics JSON output.",
    )
    parser.add_argument("--decision-interval", type=int, default=30)
    parser.add_argument("--min-green-time", type=int, default=30)
    parser.add_argument("--trend-weight", type=float, default=0.5)
    parser.add_argument("--switch-threshold", type=float, default=4.0)
    parser.add_argument("--step-delay-ms", type=int, default=0)
    parser.add_argument(
        "--adaptive-top-k",
        type=int,
        default=20,
        help="At each decision step, adaptively control only the top-K busiest TLS (0 disables this filter).",
    )
    parser.add_argument(
        "--min-queue-to-act",
        type=float,
        default=6.0,
        help="Minimum total halting vehicles at a TLS required before adaptive switching is considered.",
    )
    parser.add_argument(
        "--auto-focus-switches",
        action="store_true",
        help="In GUI mode, auto-pan camera to switched traffic lights.",
    )
    parser.add_argument(
        "--focus-mode",
        type=str,
        choices=["hotspot", "switch"],
        default="hotspot",
        help="Camera focus target in GUI: hotspot uses highest predicted congestion; switch follows switched TLS.",
    )
    parser.add_argument(
        "--focus-every-n-switches",
        type=int,
        default=1,
        help="When auto-focus is enabled, move camera every N switch events.",
    )
    parser.add_argument(
        "--focus-hotspot-interval",
        type=int,
        default=30,
        help="When focus-mode=hotspot, move camera every N steps to the most congested TLS.",
    )
    parser.add_argument(
        "--focus-min-pressure",
        type=float,
        default=8.0,
        help="Minimum predicted congestion pressure needed before hotspot camera focus triggers.",
    )
    parser.add_argument(
        "--focus-zoom",
        type=float,
        default=2500.0,
        help="GUI zoom level used by auto-focus mode.",
    )
    parser.add_argument(
        "--reroute-interval",
        type=int,
        default=15,
        help="Simulation steps between congestion checks and dynamic rerouting.",
    )
    parser.add_argument(
        "--jam-halting-threshold",
        type=float,
        default=8.0,
        help="Edge is considered congested when halting vehicles exceed this count.",
    )
    parser.add_argument(
        "--jam-occupancy-threshold",
        type=float,
        default=35.0,
        help="Edge is considered congested when occupancy exceeds this percent.",
    )
    parser.add_argument(
        "--jam-speed-ratio-threshold",
        type=float,
        default=0.35,
        help="Edge is considered congested when mean_speed / max_speed falls below this ratio.",
    )
    parser.add_argument(
        "--reroute-min-wait",
        type=float,
        default=20.0,
        help="Minimum per-vehicle waiting time (s) before rerouting it away from congestion.",
    )
    parser.add_argument(
        "--max-reroutes-per-edge",
        type=int,
        default=8,
        help="Maximum vehicles rerouted per congested edge per reroute interval.",
    )
    parser.add_argument(
        "--jam-priority-queue-threshold",
        type=float,
        default=18.0,
        help="Predicted pressure threshold that triggers jam-priority signal control.",
    )
    parser.add_argument(
        "--jam-priority-green-s",
        type=int,
        default=55,
        help="Green time (s) applied when jam-priority mode is active.",
    )
    parser.add_argument(
        "--downstream-occupancy-threshold",
        type=float,
        default=30.0,
        help="Outgoing edge occupancy threshold (%) above which downstream is considered blocked.",
    )
    parser.add_argument(
        "--enable-spillback-blocking",
        action="store_true",
        default=False,
        help="Enable spillback prevention: check downstream congestion before extending green (default disabled).",
    )
    parser.add_argument(
        "--disable-spillback-blocking",
        action="store_false",
        dest="enable_spillback_blocking",
        help="Disable spillback prevention blocking (allow pushing traffic into downstream jams).",
    )
    parser.add_argument(
        "--enable-neighbor-coordination",
        action="store_true",
        default=False,
        help="Enable local multi-agent coordination that defers switches when adjacent TLS switched recently.",
    )
    parser.add_argument(
        "--neighbor-hold-steps",
        type=int,
        default=8,
        help="When coordination is enabled, suppress local switch if a neighbor switched within this many steps.",
    )
    parser.add_argument(
        "--enable-corridor-metering",
        action="store_true",
        default=False,
        help="Enable corridor agents that meter feeder TLS into hotspot corridors 93471733 and 93712106.",
    )
    parser.add_argument(
        "--corridor-halting-threshold",
        type=float,
        default=12.0,
        help="Activate corridor metering when cumulative halting vehicles across a monitored corridor reach this value.",
    )
    parser.add_argument(
        "--corridor-congested-edges-threshold",
        type=int,
        default=2,
        help="Activate corridor metering when at least this many corridor edges are congested.",
    )

    parser.add_argument(
        "--tls-ids",
        type=str,
        default="",
        help="Comma-separated TLS IDs to control. Leave empty to control ALL TLS (default).",
    )
    parser.add_argument(
        "--hotspot-report-tls",
        type=str,
        default="",
        help="Optional TLS ID to record per-decision phase scores and lane queues for hotspot diagnosis.",
    )
    parser.add_argument(
        "--hotspot-report-output",
        type=str,
        default="",
        help="CSV output path for hotspot diagnostics. Used only when --hotspot-report-tls is set.",
    )
    parser.add_argument(
        "--hotspot-report-tls-list",
        type=str,
        default="",
        help="Optional comma-separated TLS IDs to record hotspot diagnostics for multiple junctions in one run.",
    )
    parser.add_argument(
        "--live-metrics-output",
        type=str,
        default=str(RESULTS_DIR / "live_metrics.json"),
        help="JSON file updated during simulation for real-time dashboards. Empty disables live telemetry.",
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
        help="Print per-step switch/reroute event logs (can reduce GUI smoothness).",
    )

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--gui", action="store_true", help="Run with SUMO GUI (default).")
    mode.add_argument("--nogui", action="store_true", help="Run headless with SUMO CLI.")

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    use_gui = not args.nogui
    tls_filter: set[str] | None = None
    if args.tls_ids.strip():
        tls_filter = {tid.strip() for tid in args.tls_ids.split(",") if tid.strip()}
    hotspot_report_tls = args.hotspot_report_tls.strip() or None
    hotspot_report_tls_list = (
        {tid.strip() for tid in args.hotspot_report_tls_list.split(",") if tid.strip()}
        if args.hotspot_report_tls_list.strip()
        else None
    )
    hotspot_report_output_path = (
        Path(args.hotspot_report_output)
        if args.hotspot_report_output.strip()
        else None
    )
    live_metrics_output_path = (
        Path(args.live_metrics_output)
        if args.live_metrics_output.strip()
        else None
    )
    metrics = run_adaptive_control(
        scenario_cfg=Path(args.config),
        end_time=args.end_time,
        decision_interval=args.decision_interval,
        min_green_time=args.min_green_time,
        trend_weight=args.trend_weight,
        switch_threshold=args.switch_threshold,
        use_gui=use_gui,
        step_delay_ms=args.step_delay_ms,
        tls_filter=tls_filter,
        adaptive_top_k=args.adaptive_top_k,
        min_queue_to_act=args.min_queue_to_act,
        auto_focus_switches=args.auto_focus_switches,
        focus_mode=args.focus_mode,
        focus_every_n_switches=args.focus_every_n_switches,
        focus_hotspot_interval=args.focus_hotspot_interval,
        focus_min_pressure=args.focus_min_pressure,
        focus_zoom=args.focus_zoom,
        reroute_interval=args.reroute_interval,
        jam_halting_threshold=args.jam_halting_threshold,
        jam_occupancy_threshold=args.jam_occupancy_threshold,
        jam_speed_ratio_threshold=args.jam_speed_ratio_threshold,
        reroute_min_wait=args.reroute_min_wait,
        max_reroutes_per_edge=args.max_reroutes_per_edge,
        jam_priority_queue_threshold=args.jam_priority_queue_threshold,
        jam_priority_green_s=args.jam_priority_green_s,
        downstream_occupancy_threshold=args.downstream_occupancy_threshold,
        enable_spillback_blocking=args.enable_spillback_blocking,
        enable_neighbor_coordination=args.enable_neighbor_coordination,
        neighbor_hold_steps=args.neighbor_hold_steps,
        enable_corridor_metering=args.enable_corridor_metering,
        corridor_halting_threshold=args.corridor_halting_threshold,
        corridor_congested_edges_threshold=args.corridor_congested_edges_threshold,
        random_seed=args.seed,
        tripinfo_output_path=Path(args.tripinfo_output),
        emission_output_path=Path(args.emission_output),
        switch_log_path=Path(args.switch_log_output),
        vehicle_passages_output_path=Path(args.vehicle_passages_output),
        traffic_extremes_output_path=Path(args.traffic_extremes_output),
        traffic_extremes_top_n=args.traffic_extremes_top_n,
        hotspot_report_tls=hotspot_report_tls,
        hotspot_report_tls_list=hotspot_report_tls_list,
        hotspot_report_output_path=hotspot_report_output_path,
        log_events=args.log_events,
        live_metrics_output_path=live_metrics_output_path,
        live_metrics_interval=args.live_metrics_interval,
    )

    output_json = Path(args.metrics_output)
    with open(output_json, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    print("Scenario C adaptive run complete")
    print(f"Metrics file: {output_json}")
    print(f"Switch log: {Path(args.switch_log_output)}")
    print(f"Vehicle passages: {Path(args.vehicle_passages_output)}")
    print(f"Traffic extremes: {Path(args.traffic_extremes_output)}")
    if (hotspot_report_tls or hotspot_report_tls_list) and hotspot_report_output_path:
        print(f"Hotspot report: {hotspot_report_output_path}")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
