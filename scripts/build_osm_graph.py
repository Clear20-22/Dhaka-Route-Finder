"""
BUILD THE DHAKA ROAD GRAPH FROM OPENSTREETMAP (run once, the output file is kept in the project)

What it does:
1. Downloads every drivable road inside the Dhaka bounding box from the Overpass API
   (OpenStreetMap data, ODbL licence).
2. Turns the roads into a graph:
     node = a road intersection or a dead end (an OSM point shared by 2+ roads, or a road's end)
     edge = the stretch of road between two nodes, with its full curve (all OSM points on it)
3. Keeps only the largest connected part, so any two clicked points can be connected.
4. Saves a compact JSON file that the FastAPI server loads at start-up (no internet needed later).

Usage (from the project root folder):
    python3 scripts/build_osm_graph.py                 # download, then build
    python3 scripts/build_osm_graph.py --raw FILE.json # build from a saved Overpass response
    python3 scripts/build_osm_graph.py --save-raw FILE.json  # also keep the downloaded response
"""

import argparse
import json
import math
import os
import time
from collections import Counter, defaultdict, deque
from typing import Any, Dict, List, Optional, Tuple

import requests

# south, west, north, east -> Tongi/Abdullahpur (north) to Sadarghat (south), Gabtoli (west) to Purbachal (east)
BBOX = (23.69, 90.33, 23.90, 90.48)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_FILE = os.path.join(PROJECT_ROOT, "backend", "data", "dhaka_osm_graph.json")

OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

OVERPASS_QUERY = (
    '[out:json][timeout:240];'
    'way["highway"~"^(motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|'
    'tertiary|tertiary_link|unclassified|residential|living_street|service)$"]["area"!="yes"]'
    '({s},{w},{n},{e});out body;>;out skel qt;'
).format(s=BBOX[0], w=BBOX[1], n=BBOX[2], e=BBOX[3])

# Road classes used for cars. Service roads (alleys, driveways, parking) are left out.
DRIVE_CLASSES = [
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link",
    "unclassified", "residential", "living_street",
]

# Typical free-flow speed in Dhaka (km/h) when OSM has no "maxspeed" tag
DEFAULT_SPEED = {
    "motorway": 60, "motorway_link": 40,
    "trunk": 45, "trunk_link": 35,
    "primary": 35, "primary_link": 30,
    "secondary": 30, "secondary_link": 25,
    "tertiary": 25, "tertiary_link": 20,
    "unclassified": 20, "residential": 18, "living_street": 12,
}

# Typical number of lanes when OSM has no "lanes" tag
DEFAULT_LANES = {
    "motorway": 4, "motorway_link": 1,
    "trunk": 4, "trunk_link": 1,
    "primary": 4, "primary_link": 1,
    "secondary": 2, "secondary_link": 1,
    "tertiary": 2, "tertiary_link": 1,
    "unclassified": 2, "residential": 1, "living_street": 1,
}

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (math.sin(d_lat / 2.0) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2.0) ** 2)
    return EARTH_RADIUS_KM * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def download() -> Dict[str, Any]:
    """Try each Overpass server, with back-off, until one answers."""
    headers = {"User-Agent": "Dhaka-Route-Finder/1.0 (student project)"}
    wait = 5
    for attempt in range(3):
        for url in OVERPASS_URLS:
            try:
                print(f"[osm] downloading from {url} ...")
                res = requests.post(url, data={"data": OVERPASS_QUERY}, headers=headers, timeout=300)
                if res.status_code == 200 and res.text.lstrip().startswith("{"):
                    return res.json()
                print(f"[osm]   server answered {res.status_code}, trying the next one")
            except requests.RequestException as exc:
                print(f"[osm]   failed: {exc}")
        print(f"[osm] all servers busy, waiting {wait}s")
        time.sleep(wait)
        wait *= 2
    raise SystemExit("Could not download OSM data. Try again later or pass --raw FILE.json")


def keep_way(tags: Dict[str, str]) -> bool:
    if tags.get("highway") not in DEFAULT_SPEED:
        return False
    if tags.get("access") in ("private", "no") or tags.get("motor_vehicle") == "no":
        return False
    return tags.get("area") != "yes"


def parse_number(value: Optional[str]) -> Optional[float]:
    """'40', '40 km/h', '25 mph', '2;3' -> number (km/h for speeds)."""
    if not value:
        return None
    text = value.split(";")[0].strip().lower()
    digits = "".join(ch for ch in text if ch.isdigit() or ch == ".")
    try:
        number = float(digits)
    except ValueError:
        return None
    if "mph" in text:
        number *= 1.609
    return number if number > 0 else None


def road_name(tags: Dict[str, str]) -> str:
    return tags.get("name:en") or tags.get("name") or tags.get("ref") or ""


def build(raw: Dict[str, Any]) -> Dict[str, Any]:
    points = {el["id"]: (el["lat"], el["lon"]) for el in raw["elements"] if el["type"] == "node"}
    ways = [el for el in raw["elements"] if el["type"] == "way" and keep_way(el.get("tags", {}))]
    print(f"[graph] {len(ways)} drivable roads, {len(points)} OSM points")

    # 1. Intersections: points used by 2+ roads (or twice by one road), plus every road's two ends
    use_count = Counter()
    is_node = set()
    for way in ways:
        refs = [r for r in way["nodes"] if r in points]
        way["nodes"] = refs
        if len(refs) < 2:
            continue
        use_count.update(refs)
        is_node.add(refs[0])
        is_node.add(refs[-1])
    is_node.update(r for r, c in use_count.items() if c > 1)

    # 2. Cut every road at its intersections -> edges that keep the full road curve
    raw_edges = []  # (u_osm, v_osm, [osm points between], tags, way_id)
    for way in ways:
        refs = way["nodes"]
        if len(refs) < 2:
            continue
        start = 0
        for i in range(1, len(refs)):
            if refs[i] in is_node:
                u, v = refs[start], refs[i]
                if u != v:  # skip roads that loop back to the same point
                    raw_edges.append((u, v, refs[start + 1:i], way["tags"], way["id"]))
                start = i

    # 3. Keep only the largest connected part of the network
    neighbours = defaultdict(list)
    for u, v, _, _, _ in raw_edges:
        neighbours[u].append(v)
        neighbours[v].append(u)
    seen, best = set(), set()
    for root in neighbours:
        if root in seen:
            continue
        part, queue = {root}, deque([root])
        seen.add(root)
        while queue:
            cur = queue.popleft()
            for nxt in neighbours[cur]:
                if nxt not in seen:
                    seen.add(nxt)
                    part.add(nxt)
                    queue.append(nxt)
        if len(part) > len(best):
            best = part
    print(f"[graph] {len(neighbours)} intersections, largest connected part keeps {len(best)}")

    # 4. Number the nodes 0..N-1 and write compact arrays
    osm_ids = sorted(best)
    index = {osm_id: i for i, osm_id in enumerate(osm_ids)}
    nodes = [[round(points[o][0], 7), round(points[o][1], 7)] for o in osm_ids]

    names: List[str] = [""]
    name_index = {"": 0}
    edges = []
    total_km = 0.0
    for u, v, middle, tags, way_id in raw_edges:
        if u not in index:
            continue
        cls = tags["highway"]
        name = road_name(tags)
        if name not in name_index:
            name_index[name] = len(names)
            names.append(name)
        line = [points[u]] + [points[m] for m in middle] + [points[v]]
        length_km = sum(haversine_km(line[i][0], line[i][1], line[i + 1][0], line[i + 1][1])
                        for i in range(len(line) - 1))
        total_km += length_km
        speed = parse_number(tags.get("maxspeed")) or DEFAULT_SPEED[cls]
        lanes = parse_number(tags.get("lanes")) or DEFAULT_LANES[cls]
        oneway = tags.get("oneway")
        oneway_flag = 1 if oneway in ("yes", "true", "1") else (-1 if oneway == "-1" else 0)
        flat_middle = []
        for m in middle:
            flat_middle += [round(points[m][0], 7), round(points[m][1], 7)]
        edges.append([
            index[u], index[v], DRIVE_CLASSES.index(cls), name_index[name],
            int(lanes), round(float(speed), 1), oneway_flag, round(length_km * 1000.0, 1),
            way_id, flat_middle,
        ])

    print(f"[graph] {len(nodes)} nodes, {len(edges)} edges, {total_km:.0f} km of road")
    return {
        "meta": {
            "source": "OpenStreetMap contributors (ODbL), downloaded via the Overpass API",
            "osmTimestamp": raw.get("osm3s", {}).get("timestamp_osm_base"),
            "builtAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "bbox": {"south": BBOX[0], "west": BBOX[1], "north": BBOX[2], "east": BBOX[3]},
            "nodeCount": len(nodes),
            "edgeCount": len(edges),
            "totalRoadKm": round(total_km, 1),
            "edgeFormat": ["u", "v", "roadClassIndex", "nameIndex", "lanes", "speedKmh",
                           "oneway(1/-1/0)", "lengthM", "osmWayId", "middlePointsFlat[lat,lng,...]"],
        },
        "roadClasses": DRIVE_CLASSES,
        "names": names,
        "nodes": nodes,
        "edges": edges,
    }


def main():
    parser = argparse.ArgumentParser(description="Build the Dhaka road graph from OpenStreetMap")
    parser.add_argument("--raw", help="use a saved Overpass JSON response instead of downloading")
    parser.add_argument("--save-raw", help="save the downloaded Overpass response to this file")
    args = parser.parse_args()

    if args.raw:
        with open(args.raw, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    else:
        raw = download()
        if args.save_raw:
            with open(args.save_raw, "w", encoding="utf-8") as fh:
                json.dump(raw, fh)

    graph = build(raw)
    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as fh:
        json.dump(graph, fh, separators=(",", ":"), ensure_ascii=False)
    print(f"[graph] saved {OUTPUT_FILE} ({os.path.getsize(OUTPUT_FILE) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
