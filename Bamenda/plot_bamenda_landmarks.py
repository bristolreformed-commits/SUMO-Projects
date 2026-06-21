import xml.etree.ElementTree as ET
import matplotlib.pyplot as plt
from pathlib import Path

OSM_FILE = Path("Bamenda/bamenda.osm")

# List of landmark coordinates (lat, lon, name)
LANDMARKS = [
    (5.954216593648384, 10.147093615359502, "Hospital roundabout"),
    (5.957354951992947, 10.14819285609174, "Food market road"),
    (5.961406518296726, 10.151817135289583, "City chemist roundabout"),
    (5.959301441485196, 10.167251845643433, "Finance junction"),
    (5.955238106882755, 10.151549580357894, "Commercial avenue"),
    (5.951255018835117, 10.152260875057353, "Savannah junction"),
    (5.961177926979833, 10.161906210140042, "Ngeng junction"),
    (5.958080421535223, 10.15980786899347, "Vetinary junction"),
]

def extract_osm_nodes(osm_file):
    tree = ET.parse(osm_file)
    root = tree.getroot()
    nodes = []
    for node in root.findall('node'):
        lat = float(node.get('lat'))
        lon = float(node.get('lon'))
        node_id = node.get('id')
        nodes.append((lat, lon, node_id))
    return nodes

def plot_landmarks_on_map(nodes, landmarks, out_path):
    lats = [lat for lat, lon, _ in nodes]
    lons = [lon for lat, lon, _ in nodes]
    plt.figure(figsize=(10, 8))
    plt.scatter(lons, lats, s=1, c='gray', alpha=0.5, label='OSM nodes')
    for lat, lon, name in landmarks:
        plt.scatter(lon, lat, s=80, marker='*', label=name)
        plt.text(lon, lat, name, fontsize=9, ha='left', va='bottom')
    plt.xlabel('Longitude')
    plt.ylabel('Latitude')
    plt.title('Bamenda OSM Map with Landmarks')
    plt.legend()
    plt.tight_layout()
    plt.savefig(out_path)
    plt.close()
    print(f"Saved map to {out_path}")

if __name__ == "__main__":
    nodes = extract_osm_nodes(OSM_FILE)
    plot_landmarks_on_map(nodes, LANDMARKS, "Bamenda/results/bamenda_landmarks_map.png")
