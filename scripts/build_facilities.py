"""
BUILD THE LIST OF EMERGENCY STATIONS OF DHAKA FROM OPENSTREETMAP (run once)

Downloads every fire station, hospital and police station inside the same bounding box as
the road graph (Overpass API, OpenStreetMap data, ODbL licence) and saves them to
backend/data/dhaka_facilities.json. The server loads that file at start-up.

OpenStreetMap does not say how many vehicles a station has, so every station starts with a
default number of units for its kind. You can change it in the app (click a station).

Usage (from the project root folder):
    python3 scripts/build_facilities.py
"""

import json
import os
import time
from typing import Any, Dict, List

import requests

# Same area as scripts/build_osm_graph.py: south, west, north, east
BBOX = (23.69, 90.33, 23.90, 90.48)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_FILE = os.path.join(PROJECT_ROOT, "backend", "data", "dhaka_facilities.json")

OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

OVERPASS_QUERY = (
    '[out:json][timeout:120];'
    'nwr["amenity"~"^(fire_station|hospital|police)$"]({s},{w},{n},{e});'
    'out center tags;'
).format(s=BBOX[0], w=BBOX[1], n=BBOX[2], e=BBOX[3])

# OSM amenity -> the service that station sends, and how many units it starts with
SERVICE_OF = {"fire_station": "fire", "hospital": "ambulance", "police": "police"}
DEFAULT_UNITS = {"fire": 3, "ambulance": 2, "police": 3}
DEFAULT_NAME = {"fire": "Fire station", "ambulance": "Hospital", "police": "Police station"}


def download() -> Dict[str, Any]:
    """Try each Overpass server, with back-off, until one answers."""
    headers = {"User-Agent": "Dhaka-Route-Finder/1.0 (student project)"}
    wait = 5
    for _ in range(3):
        for url in OVERPASS_URLS:
            try:
                print(f"[osm] downloading from {url} ...")
                res = requests.post(url, data={"data": OVERPASS_QUERY}, headers=headers, timeout=150)
                if res.status_code == 200 and res.text.lstrip().startswith("{"):
                    return res.json()
                print(f"[osm]   server answered {res.status_code}, trying the next one")
            except requests.RequestException as exc:
                print(f"[osm]   failed: {exc}")
        print(f"[osm] all servers busy, waiting {wait}s")
        time.sleep(wait)
        wait *= 2
    raise SystemExit("Could not download OSM data. Try again later.")


def build(raw: Dict[str, Any]) -> Dict[str, Any]:
    stations: List[Dict[str, Any]] = []
    seen = set()
    for el in raw.get("elements", []):
        tags = el.get("tags") or {}
        service = SERVICE_OF.get(tags.get("amenity"))
        if service is None:
            continue
        lat = el.get("lat", (el.get("center") or {}).get("lat"))
        lng = el.get("lon", (el.get("center") or {}).get("lon"))
        if lat is None or lng is None:
            continue
        name = (tags.get("name:en") or tags.get("name") or "").strip()
        if service == "ambulance" and not name:
            continue   # unnamed "hospital" points in OSM are mostly small clinics or mapping noise
        # The same place is sometimes mapped twice (as a point and as a building)
        key = (service, name.lower(), round(lat, 3), round(lng, 3))
        if key in seen:
            continue
        seen.add(key)
        stations.append({
            "service": service,
            "name": name or DEFAULT_NAME[service],
            "lat": round(lat, 6),
            "lng": round(lng, 6),
            "units": DEFAULT_UNITS[service],
            "osmId": f"{el['type']}/{el['id']}",
        })
    stations.sort(key=lambda s: (s["service"], s["name"], s["lat"]))
    counts = {svc: sum(1 for s in stations if s["service"] == svc) for svc in DEFAULT_UNITS}
    print(f"[facilities] {counts}")
    return {
        "meta": {
            "source": "OpenStreetMap contributors (ODbL), downloaded via the Overpass API",
            "builtAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "bbox": {"south": BBOX[0], "west": BBOX[1], "north": BBOX[2], "east": BBOX[3]},
            "counts": counts,
            "defaultUnits": DEFAULT_UNITS,
        },
        "stations": stations,
    }


def main():
    data = build(download())
    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    print(f"[facilities] saved {OUTPUT_FILE} ({len(data['stations'])} stations)")


if __name__ == "__main__":
    main()
