import csv
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import matplotlib.pyplot as plt
from pyproj import Transformer

ROOT = Path(__file__).resolve().parent
NET_FILE = ROOT / "bamenda_with_tls_surgical.net.xml"
RESULTS_DIR = ROOT / "results"
LABELS_ADD_FILE = ROOT / "landmark_focus_labels.add.xml"

LANDMARKS = [
    ("Hospital roundabout", 5.954216593648384, 10.147093615359502),
    ("Food market road", 5.957354951992947, 10.14819285609174),
    ("City chemist roundabout", 5.961406518296726, 10.151817135289583),
    ("Finance junction", 5.959301441485196, 10.167251845643433),
    ("Commercial avenue", 5.955238106882755, 10.151549580357894),
    ("Savannah junction", 5.951255018835117, 10.152260875057353),
    ("Ngeng junction", 5.961177926979833, 10.161906210140042),
    ("Vetinary junction", 5.958080421535223, 10.15980786899347),
]


def _parse_location(root: ET.Element) -> tuple[float, float, str]:
    location = root.find("location")
    if location is None:
        raise RuntimeError("Missing <location> in network file")

    net_offset = location.attrib.get("netOffset", "0,0")
    offset_x_str, offset_y_str = net_offset.split(",")
    offset_x = float(offset_x_str)
    offset_y = float(offset_y_str)
    proj = location.attrib.get("projParameter", "+proj=utm +zone=32 +ellps=WGS84 +datum=WGS84 +units=m +no_defs")
    return offset_x, offset_y, proj


def _is_tls_junction(j_type: str) -> bool:
    return j_type.startswith("traffic_light")


def load_junctions(net_file: Path) -> tuple[list[dict], list[dict], float, float, str]:
    tree = ET.parse(net_file)
    root = tree.getroot()

    offset_x, offset_y, proj = _parse_location(root)

    all_junctions = []
    tls = []
    for junction in root.findall("junction"):
        j_type = junction.attrib.get("type", "")
        item = {
            "id": junction.attrib["id"],
            "x": float(junction.attrib["x"]),
            "y": float(junction.attrib["y"]),
            "type": j_type,
        }
        all_junctions.append(item)
        if not _is_tls_junction(j_type):
            continue
        tls.append(item)

    if not tls:
        raise RuntimeError("No traffic-light junctions found in network")

    return all_junctions, tls, offset_x, offset_y, proj


def _nearest_node(nodes: list[dict], x: float, y: float) -> tuple[dict, float]:
    nearest = None
    nearest_dist = float("inf")
    for node in nodes:
        dist = math.hypot(node["x"] - x, node["y"] - y)
        if dist < nearest_dist:
            nearest_dist = dist
            nearest = node
    if nearest is None:
        raise RuntimeError("No candidate nodes available")
    return nearest, nearest_dist


def map_landmarks() -> tuple[list[dict], list[dict], list[dict]]:
    all_junctions, tls, offset_x, offset_y, proj = load_junctions(NET_FILE)
    transformer = Transformer.from_crs("epsg:4326", proj, always_xy=True)

    rows = []
    for name, lat, lon in LANDMARKS:
        proj_x, proj_y = transformer.transform(lon, lat)
        sumo_x = proj_x + offset_x
        sumo_y = proj_y + offset_y

        nearest_junction, nearest_junction_dist = _nearest_node(all_junctions, sumo_x, sumo_y)
        nearest_tls, nearest_tls_dist = _nearest_node(tls, sumo_x, sumo_y)

        quality = "good" if nearest_tls_dist <= 50.0 else "review"
        rows.append(
            {
                "landmark": name,
                "lat": lat,
                "lon": lon,
                "sumo_x": round(sumo_x, 3),
                "sumo_y": round(sumo_y, 3),
                "nearest_junction_id": nearest_junction["id"],
                "nearest_junction_type": nearest_junction["type"],
                "distance_to_junction_m": round(nearest_junction_dist, 3),
                "nearest_tls_id": nearest_tls["id"],
                "nearest_tls_type": nearest_tls["type"],
                "distance_to_tls_m": round(nearest_tls_dist, 3),
                "tls_mapping_quality": quality,
            }
        )

    return rows, all_junctions, tls


def write_labels_additional(rows: list[dict], out_path: Path) -> None:
    lines = [
        "<additional>",
    ]

    for row in rows:
        lm = row["landmark"].replace('"', "")
        poi_id = "landmark_" + "_".join(lm.lower().split())
        x = row["sumo_x"]
        y = row["sumo_y"]
        j_id = row["nearest_junction_id"]
        tls_id = row["nearest_tls_id"]
        quality = row["tls_mapping_quality"]
        color = "0,160,0" if quality == "good" else "220,120,0"
        lines.append(
            f'    <poi id="{poi_id}" x="{x}" y="{y}" color="{color}" type="landmark" layer="100" width="2" height="2">'
        )
        lines.append(f'        <param key="name" value="{lm}"/>')
        lines.append(f'        <param key="nearest_junction" value="{j_id}"/>')
        lines.append(f'        <param key="nearest_tls" value="{tls_id}"/>')
        lines.append("    </poi>")

    lines.append("</additional>")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_outputs(rows: list[dict], all_junctions: list[dict], tls: list[dict]) -> None:
    RESULTS_DIR.mkdir(exist_ok=True)

    csv_path = RESULTS_DIR / "landmark_focus_tls_mapping.csv"
    json_path = RESULTS_DIR / "landmark_focus_tls_mapping.json"
    ids_path = RESULTS_DIR / "landmark_focus_tls_ids.txt"
    map_path = RESULTS_DIR / "landmark_focus_tls_map.png"
    validation_path = RESULTS_DIR / "landmark_focus_validation.json"

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "landmark",
                "lat",
                "lon",
                "sumo_x",
                "sumo_y",
                "nearest_junction_id",
                "nearest_junction_type",
                "distance_to_junction_m",
                "nearest_tls_id",
                "nearest_tls_type",
                "distance_to_tls_m",
                "tls_mapping_quality",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)

    unique_ids = sorted({row["nearest_tls_id"] for row in rows})
    with open(ids_path, "w", encoding="utf-8") as f:
        for tls_id in unique_ids:
            f.write(f"{tls_id}\n")

    validation = {
        "total_landmarks": len(rows),
        "total_unique_focus_tls": len(unique_ids),
        "good_tls_mappings": sum(1 for r in rows if r["tls_mapping_quality"] == "good"),
        "review_tls_mappings": sum(1 for r in rows if r["tls_mapping_quality"] == "review"),
        "max_distance_to_junction_m": max(r["distance_to_junction_m"] for r in rows),
        "max_distance_to_tls_m": max(r["distance_to_tls_m"] for r in rows),
        "all_focus_tls_are_traffic_lights": all(r["nearest_tls_type"].startswith("traffic_light") for r in rows),
    }
    with open(validation_path, "w", encoding="utf-8") as f:
        json.dump(validation, f, indent=2)

    write_labels_additional(rows, LABELS_ADD_FILE)

    tls_x = [t["x"] for t in tls]
    tls_y = [t["y"] for t in tls]
    junction_x = [j["x"] for j in all_junctions]
    junction_y = [j["y"] for j in all_junctions]
    focus_x = [row["sumo_x"] for row in rows]
    focus_y = [row["sumo_y"] for row in rows]

    plt.figure(figsize=(10, 7))
    plt.scatter(junction_x, junction_y, s=5, alpha=0.12, label="All junctions")
    plt.scatter(tls_x, tls_y, s=8, alpha=0.25, label="All TLS junctions")
    plt.scatter(focus_x, focus_y, s=90, marker="*", label="Target landmarks")

    for row in rows:
        plt.text(row["sumo_x"], row["sumo_y"], row["landmark"], fontsize=8)

    plt.title("Bamenda Landmark Focus Targets (SUMO Coordinates)")
    plt.xlabel("SUMO X")
    plt.ylabel("SUMO Y")
    plt.legend()
    plt.tight_layout()
    plt.savefig(map_path, dpi=160)
    plt.close()

    print(f"Wrote {csv_path}")
    print(f"Wrote {json_path}")
    print(f"Wrote {ids_path}")
    print(f"Wrote {map_path}")
    print(f"Wrote {validation_path}")
    print(f"Wrote {LABELS_ADD_FILE}")


def main() -> None:
    rows, all_junctions, tls = map_landmarks()
    write_outputs(rows, all_junctions, tls)


if __name__ == "__main__":
    main()
