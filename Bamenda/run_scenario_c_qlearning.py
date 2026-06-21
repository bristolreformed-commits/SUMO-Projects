import argparse
import csv
import json
import random
import time
from pathlib import Path

import run_scenario_c_adaptive as base

ROOT = base.ROOT
RESULTS_DIR = base.RESULTS_DIR
SCENARIO_CFG = ROOT / "scenario_c_rl_surgical.sumocfg"
SWITCH_LOG_CSV = RESULTS_DIR / "scenario_c_rl_qlearning_switches.csv"
POLICY_JSON = RESULTS_DIR / "qlearning_policy.json"


def discretize_pressure(pressure: float) -> str:
    if pressure < 2:
        return "p0"
    if pressure < 5:
        return "p1"
    if pressure < 10:
        return "p2"
    if pressure < 18:
        return "p3"
    return "p4"


def discretize_delta(delta: float) -> str:
    if delta <= -1.5:
        return "dN"
    if delta >= 1.5:
        return "dP"
    return "d0"


def make_state(pressure: float, prev_pressure: float) -> str:
    return f"{discretize_pressure(pressure)}_{discretize_delta(pressure - prev_pressure)}"


def load_policy(policy_path: Path) -> dict[str, dict[str, dict[str, float]]]:
    if not policy_path.exists():
        return {}
    try:
        payload = json.loads(policy_path.read_text(encoding="utf-8"))
        table = payload.get("q_table", {}) if isinstance(payload, dict) else {}
        if isinstance(table, dict):
            return table
    except Exception:
        pass
    return {}


def save_policy(policy_path: Path, q_table: dict[str, dict[str, dict[str, float]]]) -> None:
    payload = {
        "q_table": q_table,
        "meta": {
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "tls_count": len(q_table),
            "state_count": sum(len(states) for states in q_table.values()),
        },
    }
    tmp = policy_path.with_suffix(policy_path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(policy_path)


def _ensure_q_state(
    q_table: dict[str, dict[str, dict[str, float]]],
    tls_id: str,
    state: str,
    actions: list[int],
) -> None:
    tls_table = q_table.setdefault(tls_id, {})
    action_map = tls_table.setdefault(state, {})
    for a in actions:
        action_map.setdefault(str(a), 0.0)


def _max_q(
    q_table: dict[str, dict[str, dict[str, float]]],
    tls_id: str,
    state: str,
    actions: list[int],
) -> float:
    _ensure_q_state(q_table, tls_id, state, actions)
    action_map = q_table[tls_id][state]
    return max(action_map.get(str(a), 0.0) for a in actions)


def _choose_action(
    q_table: dict[str, dict[str, dict[str, float]]],
    tls_id: str,
    state: str,
    actions: list[int],
    epsilon: float,
) -> int:
    _ensure_q_state(q_table, tls_id, state, actions)
    if random.random() < epsilon:
        return random.choice(actions)

    action_map = q_table[tls_id][state]
    best = max(actions, key=lambda a: action_map.get(str(a), 0.0))
    return best


def run_qlearning_control(
    scenario_cfg: Path,
    end_time: int,
    decision_interval: int,
    min_green_time: int,
    adaptive_top_k: int,
    min_queue_to_act: float,
    use_gui: bool,
    step_delay_ms: int,
    alpha: float,
    gamma: float,
    epsilon_start: float,
    epsilon_min: float,
    epsilon_decay: float,
    random_seed: int | None,
    policy_path: Path,
    save_policy_on_exit: bool,
    tripinfo_output_path: Path,
    emission_output_path: Path,
    switch_log_path: Path,
    metrics_output_path: Path,
    live_metrics_output_path: Path | None,
    live_metrics_interval: int,
    reroute_interval: int,
    reroute_min_wait: float,
    max_reroutes_per_edge: int,
    jam_halting_threshold: float,
    jam_occupancy_threshold: float,
    jam_speed_ratio_threshold: float,
) -> dict:
    RESULTS_DIR.mkdir(exist_ok=True)

    q_table = load_policy(policy_path)
    epsilon = epsilon_start

    sumo_binary = "sumo-gui" if use_gui else "sumo"
    sumo_cmd = [
        sumo_binary,
        "-c",
        str(scenario_cfg),
        "--tripinfo-output",
        str(tripinfo_output_path),
        "--emission-output",
        str(emission_output_path),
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
        random.seed(random_seed)
        sumo_cmd.extend(["--seed", str(random_seed)])

    base.traci.start(sumo_cmd)

    controlled = list(base.traci.trafficlight.getIDList())
    phase_candidates = {tls: base.candidate_green_phases(tls) for tls in controlled}
    prev_counts = {tls: {} for tls in controlled}
    prev_pressure = {tls: 0.0 for tls in controlled}
    prev_decision: dict[str, tuple[str, int, float]] = {}
    last_switch_step = {tls: -10**9 for tls in controlled}

    incoming_edges_by_tls = {tls: base.get_tls_incoming_edges(tls) for tls in controlled}
    monitored_edges: set[str] = set()
    for edges in incoming_edges_by_tls.values():
        monitored_edges.update(edges)

    switch_events: list[dict[str, object]] = []
    switched_tls: set[str] = set()
    rerouted_vehicle_count = 0
    congested_edge_events = 0

    def _write_live_metrics(step_value: int, state: str, top_hotspots: list[dict[str, float]]) -> None:
        if not live_metrics_output_path:
            return
        payload = {
            "state": state,
            "step": step_value,
            "end_time": end_time,
            "progress_pct": round((step_value / max(1, end_time)) * 100.0, 2),
            "min_expected_vehicles": base._as_int(base.traci.simulation.getMinExpectedNumber()),
            "controlled_tls": len(controlled),
            "switch_count": len(switch_events),
            "adaptive_tls_switched": len(switched_tls),
            "rerouted_vehicles": rerouted_vehicle_count,
            "congested_edge_events": congested_edge_events,
            "top_hotspots": top_hotspots,
            "controller": "qlearning",
            "epsilon": round(epsilon, 5),
        }
        tmp_path = live_metrics_output_path.with_suffix(live_metrics_output_path.suffix + ".tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            tmp_path.replace(live_metrics_output_path)
        except PermissionError:
            return

    print(f"Q-learning control active for {len(controlled)} TLS")

    step = 0
    while step < end_time and base._as_int(base.traci.simulation.getMinExpectedNumber()) > 0:
        base.traci.simulationStep()

        if use_gui and step_delay_ms > 0:
            time.sleep(step_delay_ms / 1000.0)

        if step % decision_interval == 0:
            current_counts_by_tls: dict[str, dict[str, float]] = {}
            pressure_by_tls: dict[str, float] = {}
            state_by_tls: dict[str, str] = {}

            for tls_id in controlled:
                current_counts = base.get_tls_lane_counts(tls_id)
                current_counts_by_tls[tls_id] = current_counts
                pressure = base.anticipated_tls_pressure(current_counts, prev_counts[tls_id], trend_weight=0.5)
                pressure_by_tls[tls_id] = pressure
                state_by_tls[tls_id] = make_state(pressure, prev_pressure.get(tls_id, pressure))

            # Q update from previous decision to current observed pressure.
            for tls_id, exp in list(prev_decision.items()):
                prev_state, prev_action, p_before = exp
                p_now = pressure_by_tls.get(tls_id, p_before)
                reward = (p_before - p_now) - 0.10 * p_now
                actions = phase_candidates[tls_id]
                next_state = state_by_tls[tls_id]
                _ensure_q_state(q_table, tls_id, prev_state, actions)
                old_q = q_table[tls_id][prev_state][str(prev_action)]
                td_target = reward + gamma * _max_q(q_table, tls_id, next_state, actions)
                q_table[tls_id][prev_state][str(prev_action)] = old_q + alpha * (td_target - old_q)

            # Focus actions on hotspots first.
            queue_totals = sorted(pressure_by_tls.items(), key=lambda kv: kv[1], reverse=True)
            active_tls: set[str] = {
                tls_id for tls_id, pressure in queue_totals if pressure >= min_queue_to_act
            }
            if adaptive_top_k > 0:
                active_tls.update(tls_id for tls_id, _ in queue_totals[:adaptive_top_k])

            new_prev_decision: dict[str, tuple[str, int, float]] = {}
            for tls_id in active_tls:
                actions = phase_candidates[tls_id]
                current_phase = base.traci.trafficlight.getPhase(tls_id)
                if current_phase not in actions:
                    current_phase = actions[0]

                if step - last_switch_step[tls_id] < min_green_time:
                    chosen_phase = current_phase
                else:
                    state = state_by_tls[tls_id]
                    chosen_phase = _choose_action(q_table, tls_id, state, actions, epsilon)
                    if chosen_phase != current_phase:
                        base.traci.trafficlight.setPhase(tls_id, chosen_phase)
                        base.traci.trafficlight.setPhaseDuration(tls_id, float(min_green_time))
                        last_switch_step[tls_id] = step
                        switched_tls.add(tls_id)
                        switch_events.append(
                            {
                                "step": step,
                                "tls_id": tls_id,
                                "from_phase": current_phase,
                                "to_phase": chosen_phase,
                                "gain": round(pressure_by_tls[tls_id], 3),
                            }
                        )

                new_prev_decision[tls_id] = (state_by_tls[tls_id], chosen_phase, pressure_by_tls[tls_id])

            prev_decision = new_prev_decision

            for tls_id in controlled:
                prev_counts[tls_id] = current_counts_by_tls[tls_id]
                prev_pressure[tls_id] = pressure_by_tls[tls_id]

            epsilon = max(epsilon_min, epsilon * epsilon_decay)

            if step % max(1, live_metrics_interval) == 0:
                top_hotspots = [
                    {"tls_id": tls_id, "pressure": round(pressure, 3)}
                    for tls_id, pressure in queue_totals[:5]
                ]
                _write_live_metrics(step, "running", top_hotspots)

        if reroute_interval > 0 and step % reroute_interval == 0:
            congested_edges: set[str] = set()
            for edge_id in monitored_edges:
                congested = base.edge_is_congested(
                    edge_id,
                    jam_halting_threshold=jam_halting_threshold,
                    jam_occupancy_threshold=jam_occupancy_threshold,
                    jam_speed_ratio_threshold=jam_speed_ratio_threshold,
                )
                base.set_edge_travel_time_penalty(edge_id, congested)
                if congested:
                    congested_edges.add(edge_id)

            if congested_edges:
                congested_edge_events += len(congested_edges)
                rerouted_vehicle_count += base.reroute_vehicles_from_congested_edges(
                    congested_edges,
                    reroute_min_wait=reroute_min_wait,
                    max_reroutes_per_edge=max_reroutes_per_edge,
                )

        step += 1

    try:
        base.traci.close()
    except Exception:
        pass

    with open(switch_log_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["step", "tls_id", "from_phase", "to_phase", "gain"])
        writer.writeheader()
        for event in switch_events:
            writer.writerow(event)

    metrics, _trip_rows = base.parse_tripinfo(tripinfo_output_path)
    metrics.update(base.parse_emissions(emission_output_path))
    metrics["controlled_tls"] = len(controlled)
    metrics["switch_count"] = len(switch_events)
    metrics["adaptive_tls_switched"] = len(switched_tls)
    metrics["rerouted_vehicles"] = rerouted_vehicle_count
    metrics["congested_edge_events"] = congested_edge_events
    metrics["completed_steps"] = step
    metrics["qlearning_epsilon_final"] = epsilon
    metrics["qlearning_tls_entries"] = len(q_table)
    metrics["qlearning_state_entries"] = sum(len(s) for s in q_table.values())

    if save_policy_on_exit:
        save_policy(policy_path, q_table)

    if live_metrics_output_path:
        final_payload = {
            "state": "completed",
            "step": step,
            "end_time": end_time,
            "progress_pct": 100.0,
            "controller": "qlearning",
            "metrics": metrics,
        }
        tmp = live_metrics_output_path.with_suffix(live_metrics_output_path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(final_payload, f, indent=2)
        try:
            tmp.replace(live_metrics_output_path)
        except PermissionError:
            pass

    with open(metrics_output_path, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    return metrics


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Scenario C with a true Q-learning signal controller that learns across runs."
    )
    parser.add_argument("--end-time", type=int, default=1800)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--config", type=str, default=str(SCENARIO_CFG))

    parser.add_argument("--tripinfo-output", type=str, default=str(RESULTS_DIR / "scenario_c_rl_qlearning_tripinfo.xml"))
    parser.add_argument("--emission-output", type=str, default=str(RESULTS_DIR / "scenario_c_rl_qlearning_emissions.xml"))
    parser.add_argument("--switch-log-output", type=str, default=str(SWITCH_LOG_CSV))
    parser.add_argument("--metrics-output", type=str, default=str(RESULTS_DIR / "scenario_c_rl_qlearning_metrics.json"))
    parser.add_argument("--live-metrics-output", type=str, default=str(RESULTS_DIR / "live_metrics.json"))
    parser.add_argument("--live-metrics-interval", type=int, default=20)

    parser.add_argument("--decision-interval", type=int, default=10)
    parser.add_argument("--min-green-time", type=int, default=10)
    parser.add_argument("--adaptive-top-k", type=int, default=60)
    parser.add_argument("--min-queue-to-act", type=float, default=2.0)
    parser.add_argument("--step-delay-ms", type=int, default=0)

    parser.add_argument("--alpha", type=float, default=0.15)
    parser.add_argument("--gamma", type=float, default=0.92)
    parser.add_argument("--epsilon-start", type=float, default=0.30)
    parser.add_argument("--epsilon-min", type=float, default=0.03)
    parser.add_argument("--epsilon-decay", type=float, default=0.999)
    parser.add_argument("--policy-path", type=str, default=str(POLICY_JSON))
    parser.add_argument("--no-save-policy", action="store_true")

    parser.add_argument("--reroute-interval", type=int, default=6)
    parser.add_argument("--reroute-min-wait", type=float, default=4.0)
    parser.add_argument("--max-reroutes-per-edge", type=int, default=20)
    parser.add_argument("--jam-halting-threshold", type=float, default=5.0)
    parser.add_argument("--jam-occupancy-threshold", type=float, default=25.0)
    parser.add_argument("--jam-speed-ratio-threshold", type=float, default=0.5)

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--gui", action="store_true", help="Run with SUMO GUI.")
    mode.add_argument("--nogui", action="store_true", help="Run headless with SUMO CLI.")

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    use_gui = not args.nogui

    metrics = run_qlearning_control(
        scenario_cfg=Path(args.config),
        end_time=args.end_time,
        decision_interval=args.decision_interval,
        min_green_time=args.min_green_time,
        adaptive_top_k=args.adaptive_top_k,
        min_queue_to_act=args.min_queue_to_act,
        use_gui=use_gui,
        step_delay_ms=args.step_delay_ms,
        alpha=args.alpha,
        gamma=args.gamma,
        epsilon_start=args.epsilon_start,
        epsilon_min=args.epsilon_min,
        epsilon_decay=args.epsilon_decay,
        random_seed=args.seed,
        policy_path=Path(args.policy_path),
        save_policy_on_exit=not args.no_save_policy,
        tripinfo_output_path=Path(args.tripinfo_output),
        emission_output_path=Path(args.emission_output),
        switch_log_path=Path(args.switch_log_output),
        metrics_output_path=Path(args.metrics_output),
        live_metrics_output_path=Path(args.live_metrics_output) if args.live_metrics_output.strip() else None,
        live_metrics_interval=args.live_metrics_interval,
        reroute_interval=args.reroute_interval,
        reroute_min_wait=args.reroute_min_wait,
        max_reroutes_per_edge=args.max_reroutes_per_edge,
        jam_halting_threshold=args.jam_halting_threshold,
        jam_occupancy_threshold=args.jam_occupancy_threshold,
        jam_speed_ratio_threshold=args.jam_speed_ratio_threshold,
    )

    print("Scenario C Q-learning run complete")
    print(f"Metrics file: {Path(args.metrics_output)}")
    print(f"Switch log: {Path(args.switch_log_output)}")
    print(f"Policy file: {Path(args.policy_path)}")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
