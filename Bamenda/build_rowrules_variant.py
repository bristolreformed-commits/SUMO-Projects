import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC_NET = ROOT / "bamenda_with_tls_controlled.net.xml"
DST_NET = ROOT / "bamenda_with_tls_rowrules.net.xml"

# Keep corridor through movement as major, demote corridor turns to minor at hotspots.
TARGET_FROM_EDGES = {
    "93471733#2",
    "93471733#4",
    "93712106#4",
    "93712106#8",
}


def main() -> None:
    root = ET.parse(SRC_NET).getroot()
    changed = 0

    for conn in root.findall("connection"):
        from_edge = conn.attrib.get("from", "")
        if from_edge not in TARGET_FROM_EDGES:
            continue

        direction = conn.attrib.get("dir", "")
        state = conn.attrib.get("state", "")

        # For hotspot corridor edges, only the straight movement stays major.
        if direction in ("l", "r") and state in ("M", "m"):
            if state != "m":
                conn.attrib["state"] = "m"
                changed += 1

    ET.ElementTree(root).write(DST_NET, encoding="UTF-8", xml_declaration=True)
    print(f"Wrote: {DST_NET}")
    print(f"Connections changed: {changed}")


if __name__ == "__main__":
    main()
