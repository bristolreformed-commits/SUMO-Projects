import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC_NET = ROOT / "bamenda_with_tls_controlled.net.xml"
DST_NET = ROOT / "bamenda_with_tls_speedmeter.net.xml"

# Ultra-short links where shockwave spillback is strongest.
CORE_EDGE_SPEEDS = {
    "93471733#2": 11.11,
    "93471733#4": 8.33,
    "93712106#4": 8.33,
    "93712106#9": 8.33,
}

# Upstream feeders to smooth inflow into core choke links.
FEEDER_EDGE_SPEEDS = {
    "93471733#1": 13.89,
    "93471733#3": 13.89,
    "93712106#3": 13.89,
    "93712106#8": 13.89,
}

TARGET_SPEEDS = {}
TARGET_SPEEDS.update(CORE_EDGE_SPEEDS)
TARGET_SPEEDS.update(FEEDER_EDGE_SPEEDS)


def main() -> None:
    root = ET.parse(SRC_NET).getroot()
    changed = 0

    for edge in root.findall("edge"):
        edge_id = edge.attrib.get("id", "")
        if edge_id not in TARGET_SPEEDS:
            continue

        target_speed = TARGET_SPEEDS[edge_id]
        for lane in edge.findall("lane"):
            lane.attrib["speed"] = f"{target_speed:.2f}"
            changed += 1

    ET.ElementTree(root).write(DST_NET, encoding="UTF-8", xml_declaration=True)
    print(f"Wrote: {DST_NET}")
    print(f"Edges changed: {len(TARGET_SPEEDS)}, lanes changed: {changed}")


if __name__ == "__main__":
    main()
