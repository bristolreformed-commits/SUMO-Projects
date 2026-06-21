import math
import xml.etree.ElementTree as ET

from pyproj import Transformer

# Real-world key intersections in Bamenda (lat, lon, name)
major_junctions = [
    (5.961406518296726, 10.151817135289583, "City Chemist"),
    (5.954216593648384, 10.147093615359502, "Hospital Roundabout"),
    (5.957354951992947, 10.14819285609174, "Food Market"),
    (5.955238106882755, 10.151549580357894, "Commercial Junction"),
]

# WGS84 -> UTM zone 32N (Bamenda)
transformer = Transformer.from_crs(
    "epsg:4326",
    "+proj=utm +zone=32 +ellps=WGS84 +datum=WGS84 +units=m +no_defs",
    always_xy=True,
)


def wgs84_to_utm(lon, lat):
    return transformer.transform(lon, lat)


def euclidean(p1, p2):
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def main():
    if not major_junctions:
        raise ValueError("major_junctions is empty. Add at least one (lat, lon, name) tuple.")

    netfile = "bamenda.net.xml"
    tree = ET.parse(netfile)
    root = tree.getroot()

    location = root.find("location")
    if location is None or "netOffset" not in location.attrib:
        raise ValueError("Missing <location netOffset=...> in network file.")

    offset_x, offset_y = map(float, location.attrib["netOffset"].split(","))

    # Exclude internal junctions (ids that start with ':').
    junctions = []
    for j in root.findall("junction"):
        jid = j.attrib.get("id", "")
        if jid.startswith(":"):
            continue
        if "x" in j.attrib and "y" in j.attrib:
            junctions.append(
                {
                    "id": jid,
                    "x": float(j.attrib["x"]),
                    "y": float(j.attrib["y"]),
                    "element": j,
                }
            )

    if not junctions:
        raise ValueError("No non-internal junctions found in network file.")

    matched = []
    for lat, lon, name in major_junctions:
        utm_x, utm_y = wgs84_to_utm(lon, lat)
        sumo_x = utm_x + offset_x
        sumo_y = utm_y + offset_y

        min_j = min(junctions, key=lambda j: euclidean((sumo_x, sumo_y), (j["x"], j["y"])))
        min_dist = euclidean((sumo_x, sumo_y), (min_j["x"], min_j["y"]))
        matched.append(
            {
                "name": name,
                "lat": lat,
                "lon": lon,
                "sumo_id": min_j["id"],
                "sumo_x": min_j["x"],
                "sumo_y": min_j["y"],
                "dist": min_dist,
            }
        )

    print("Matched major junctions:")
    for m in matched:
        print(
            f"{m['name']}: SUMO node {m['sumo_id']} "
            f"at ({m['sumo_x']:.2f}, {m['sumo_y']:.2f}), dist={m['dist']:.2f}m"
        )

    updated_ids = set()
    for m in matched:
        for j in junctions:
            if j["id"] == m["sumo_id"]:
                j["element"].set("type", "traffic_light")
                updated_ids.add(j["id"])

    outfile = "bamenda_with_tls.net.xml"
    tree.write(outfile, encoding="utf-8", xml_declaration=True)
    print(f"Converted {len(updated_ids)} junction(s) to traffic_light")
    print(f"Updated network written to {outfile}")


if __name__ == "__main__":
    main()
