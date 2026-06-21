"""
Build the surgical TLS-timing variant.

Starting from bamenda_with_tls_rowrules.net.xml (best network baseline),
this script applies the currently promoted junction retimes discovered by
targeted hotspot diagnostics and seed-sweep validation.

Current interventions
---------------------
- 3296784864: keep the dominant movement favored with a 55 s / 30 s split.
- 4056359872: keep the validated 44 s / 34 s split (surgical6).

Output: bamenda_with_tls_surgical.net.xml
"""

import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC_NET = ROOT / "bamenda_with_tls_rowrules.net.xml"
DST_NET = ROOT / "bamenda_with_tls_surgical.net.xml"

# Junctions to re-time and the new durations for each phase index.
# Phase indices map to the <phase> elements in declaration order (0-based).
RETIMED_JUNCTIONS: dict[str, dict[int, int]] = {
    "3296784864": {0: 55, 2: 30},
    "4056359872": {0: 44, 2: 34},
}


def main() -> None:
    ET.register_namespace("", "")
    tree = ET.parse(SRC_NET)
    root = tree.getroot()
    changed = 0

    for tl_logic in root.findall("tlLogic"):
        jid = tl_logic.attrib.get("id", "")
        if jid not in RETIMED_JUNCTIONS:
            continue
        phase_map = RETIMED_JUNCTIONS[jid]
        phases = tl_logic.findall("phase")
        for idx, phase in enumerate(phases):
            if idx in phase_map:
                old = phase.attrib.get("duration", "?")
                phase.attrib["duration"] = str(phase_map[idx])
                print(
                    f"  junction {jid}  phase {idx}: {old}s → {phase_map[idx]}s"
                    f"  state={phase.attrib.get('state', '?')}"
                )
                changed += 1

    tree.write(DST_NET, encoding="UTF-8", xml_declaration=True)
    print(f"\nWrote: {DST_NET}")
    print(f"Phase durations changed: {changed}")


if __name__ == "__main__":
    main()
