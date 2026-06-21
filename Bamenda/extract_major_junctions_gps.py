import xml.etree.ElementTree as ET
from pyproj import Proj, Transformer
from collections import Counter
import re

# --- Settings ---
rou_file = 'bamenda_random.rou.xml'
net_file = 'bamenda.net.xml'
utm_zone = 32
utm_proj = Proj(proj='utm', zone=utm_zone, ellps='WGS84', south=False)
transformer = Transformer.from_crs('epsg:32632', 'epsg:4326', always_xy=True)

# 1. Extract all edge IDs from 'from' and 'to' in trips
def extract_edge_ids(rou_file):
    edge_ids = []
    edge_pattern = re.compile(r'from="([^"]+)" to="([^"]+)"')
    with open(rou_file, 'r', encoding='utf-8') as f:
        for line in f:
            m = edge_pattern.search(line)
            if m:
                edge_ids.extend([m.group(1), m.group(2)])
    return edge_ids

# 2. Map edge IDs to node IDs using the network file
def map_edges_to_nodes(net_file, edge_ids):
    tree = ET.parse(net_file)
    root = tree.getroot()
    edge_to_nodes = {}
    for edge in root.findall('edge'):
        eid = edge.attrib.get('id')
        if eid in edge_ids:
            from_node = edge.attrib.get('from')
            to_node = edge.attrib.get('to')
            edge_to_nodes[eid] = (from_node, to_node)
    return edge_to_nodes

# 3. Map node IDs to coordinates
def map_nodes_to_coords(net_file, node_ids):
    tree = ET.parse(net_file)
    root = tree.getroot()
    node_to_coords = {}
    for node in root.findall('junction'):
        nid = node.attrib.get('id')
        if nid in node_ids:
            x = float(node.attrib['x'])
            y = float(node.attrib['y'])
            node_to_coords[nid] = (x, y)
    return node_to_coords

# 4. Convert UTM to GPS
def utm_to_gps(x, y):
    lon, lat = transformer.transform(x, y)
    return lat, lon

# --- Main ---
edge_ids = extract_edge_ids(rou_file)
edge_counts = Counter(edge_ids)
# Get the top 10 most common edges as 'major'
major_edges = [eid for eid, _ in edge_counts.most_common(10)]

edge_to_nodes = map_edges_to_nodes(net_file, major_edges)
all_nodes = set()
for nodes in edge_to_nodes.values():
    all_nodes.update(nodes)

node_to_coords = map_nodes_to_coords(net_file, all_nodes)

print('Major junctions (by edge endpoints):')
for nid, (x, y) in node_to_coords.items():
    lat, lon = utm_to_gps(x, y)
    print(f'Node {nid}: UTM=({x:.2f}, {y:.2f})  GPS=({lat:.6f}, {lon:.6f})')
