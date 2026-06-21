import csv
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NET_FILE = ROOT / "bamenda_with_tls_controlled.net.xml"
OUT_CSV = ROOT / "results" / "corridor_bottleneck_report.csv"

CORRIDOR_PREFIXES = ("93471733", "93712106")


def parse_net(path: Path):
    root = ET.parse(path).getroot()

    edges = {}
    junctions = {}
    incoming_edges_by_junction = {}
    outgoing_edges_by_junction = {}

    for elem in root:
        if elem.tag == "edge":
            edge_id = elem.attrib.get("id", "")
            if not edge_id or edge_id.startswith(":"):
                continue

            lanes = [child for child in elem if child.tag == "lane"]
            lane_count = len(lanes)
            length = float(lanes[0].attrib.get("length", 0.0)) if lanes else 0.0
            speed = float(lanes[0].attrib.get("speed", 0.0)) if lanes else 0.0

            from_j = elem.attrib.get("from", "")
            to_j = elem.attrib.get("to", "")

            edges[edge_id] = {
                "edge_id": edge_id,
                "from": from_j,
                "to": to_j,
                "length_m": length,
                "speed_mps": speed,
                "lanes": lane_count,
            }

            incoming_edges_by_junction.setdefault(to_j, set()).add(edge_id)
            outgoing_edges_by_junction.setdefault(from_j, set()).add(edge_id)

        elif elem.tag == "junction":
            j_id = elem.attrib.get("id", "")
            if not j_id or j_id.startswith(":"):
                continue
            junctions[j_id] = {
                "junction_id": j_id,
                "type": elem.attrib.get("type", ""),
                "inc_lanes": elem.attrib.get("incLanes", "").split(),
            }

    return edges, junctions, incoming_edges_by_junction, outgoing_edges_by_junction


def main():
    edges, junctions, incoming_by_j, outgoing_by_j = parse_net(NET_FILE)

    rows = []
    for edge_id, edge in edges.items():
        if not any(edge_id.startswith(prefix + "#") for prefix in CORRIDOR_PREFIXES):
            continue

        to_j = edge["to"]
        j = junctions.get(to_j, {"type": "", "inc_lanes": []})

        incoming_count = len(incoming_by_j.get(to_j, set()))
        outgoing_count = len(outgoing_by_j.get(to_j, set()))

        # Heuristic bottleneck risk score.
        # Short links, single lane, high-speed transitions and priority junctions increase spillback risk.
        short_link_penalty = 2.0 if edge["length_m"] <= 25 else 1.0 if edge["length_m"] <= 60 else 0.0
        lane_penalty = 2.0 if edge["lanes"] <= 1 else 0.0
        speed_penalty = 1.0 if edge["speed_mps"] >= 20.0 else 0.0
        junction_penalty = 2.0 if j["type"] == "priority" and incoming_count >= 3 else 0.5 if j["type"] == "priority" else 0.0
        weave_penalty = 1.0 if incoming_count >= 3 and outgoing_count >= 3 else 0.0

        risk_score = short_link_penalty + lane_penalty + speed_penalty + junction_penalty + weave_penalty

        rows.append(
            {
                "corridor": edge_id.split("#", 1)[0],
                "edge_id": edge_id,
                "edge_length_m": round(edge["length_m"], 2),
                "edge_speed_mps": round(edge["speed_mps"], 2),
                "edge_lanes": edge["lanes"],
                "to_junction": to_j,
                "junction_type": j["type"],
                "junction_incoming_edges": incoming_count,
                "junction_outgoing_edges": outgoing_count,
                "risk_score": round(risk_score, 2),
            }
        )

    rows.sort(key=lambda r: (-r["risk_score"], r["corridor"], r["edge_id"]))

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "corridor",
                "edge_id",
                "edge_length_m",
                "edge_speed_mps",
                "edge_lanes",
                "to_junction",
                "junction_type",
                "junction_incoming_edges",
                "junction_outgoing_edges",
                "risk_score",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"Bottleneck report written: {OUT_CSV}")
    print("Top 12 hotspots:")
    for row in rows[:12]:
        print(
            f"{row['corridor']} {row['edge_id']} -> {row['to_junction']} "
            f"({row['junction_type']}, in={row['junction_incoming_edges']}, "
            f"out={row['junction_outgoing_edges']}, len={row['edge_length_m']}m, "
            f"lanes={row['edge_lanes']}, score={row['risk_score']})"
        )


if __name__ == "__main__":
    main()
