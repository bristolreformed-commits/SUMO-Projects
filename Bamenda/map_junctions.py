import xml.etree.ElementTree as ET
from pyproj import Transformer
import math

# Junction coordinates from SUMO network file
NETWORK_FILE = r"c:/SUMO-Projects/Bamenda/bamenda.net.xml"

# List of junctions to match
junctions = [
    ("Hospital roundabout", 5.954216593648384, 10.147093615359502),
    ("Food market road", 5.957354951992947, 10.14819285609174),
    ("City chemist roundabout", 5.961406518296726, 10.151817135289583),
    ("Finance junction", 5.959301441485196, 10.167251845643433),
    ("Commercial avenue", 5.955238106882755, 10.151549580357894),
    ("Savannah junction", 5.951255018835117, 10.152260875057353),
    ("Ngeng junction", 5.961177926979833, 10.161906210140042),
    ("Vetinary junction", 5.958080421535223, 10.15980786899347)
]

# UTM zone 32N, WGS84
transformer = Transformer.from_crs("epsg:4326", "+proj=utm +zone=32 +ellps=WGS84 +datum=WGS84 +units=m +no_defs", always_xy=True)

# Parse SUMO network file for junctions
junction_nodes = []
tree = ET.parse(NETWORK_FILE)
root = tree.getroot()
for j in root.findall("junction"):
    node_id = j.get("id")
    x = float(j.get("x"))
    y = float(j.get("y"))
    junction_nodes.append((node_id, x, y))

# Find closest SUMO node for each location
for name, lat, lon in junctions:
    utm_x, utm_y = transformer.transform(lon, lat)
    # Apply netOffset from SUMO network
    netOffset_x = -619086.64
    netOffset_y = -655276.97
    sumo_x = utm_x + netOffset_x
    sumo_y = utm_y + netOffset_y
    # Find closest node
    min_dist = float('inf')
    closest_id = None
    for node_id, node_x, node_y in junction_nodes:
        dist = math.hypot(node_x - sumo_x, node_y - sumo_y)
        if dist < min_dist:
            min_dist = dist
            closest_id = node_id
    print(f"{name}: SUMO node ID = {closest_id}, distance = {min_dist:.2f} meters")
