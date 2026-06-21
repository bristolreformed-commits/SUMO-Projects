#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.append("c:/SUMO-Programs/sumo-1.20.0/tools")
import traci

# Start with a short simulation
SCENARIO = Path.cwd() / "scenario_c_rl_adaptive.sumocfg"
sumo_cmd = ["sumo", "-c", str(SCENARIO), "--quit-on-end", "true", "--duration-log.disable", "true", "--no-step-log", "true"]
traci.start(sumo_cmd)

# Simulate 50 steps to let traffic develop
for _ in range(50):
    traci.simulationStep()

all_tls = traci.trafficlight.getIDList()
test_tls = all_tls[10] if len(all_tls) > 10 else all_tls[0] # type: ignore
print(f"Testing TLS: {test_tls}\n")

# Check the linking structure
links = traci.trafficlight.getControlledLinks(test_tls)
print(f"Controlled links count: {len(links)}")

outgoing_edges_set = set()
for controlled in links:
    if not controlled:
        continue
    if len(controlled[0]) >= 2:
        to_lane = controlled[0][1]
        if to_lane:
            to_edge = to_lane.rsplit("_", 1)[0] if "_" in to_lane else to_lane
            outgoing_edges_set.add(to_edge)

print(f"Outgoing edges found: {len(outgoing_edges_set)}")
for edge in sorted(outgoing_edges_set)[:5]:
    print(f"\nEdge: {edge}")
    try:
        occ = traci.edge.getLastStepOccupancy(edge)
        spd = traci.edge.getLastStepMeanSpeed(edge)
        print(f"  Occupancy: {occ:.2f}%")
        print(f"  Mean speed: {spd:.2f} m/s")
    except Exception as e:
        print(f"  Error: {e}")

traci.close()
print("\nDebug complete.")
