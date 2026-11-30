"""
BUILD THE LIST OF EMERGENCY STATIONS OF DHAKA FROM OPENSTREETMAP (run once)

Downloads every fire station, hospital and police station inside the same bounding box as
the road graph (Overpass API, OpenStreetMap data, ODbL licence) and saves them to
backend/data/dhaka_facilities.json. The server loads that file at start-up.

OpenStreetMap does not say how many vehicles a station has, so every station starts with a
default number of units for its kind. You can change it in the app (click a station).

The raw OpenStreetMap list is noisy, so it is cleaned before saving (see clean()):
  1. Only places that really send vehicles out are kept. Many points tagged "hospital" are
     pharmacies, doctors' chambers, eye / dental clinics, diagnostic centres or one building of a
     bigger hospital; some "police" points are offices or a mess; one "fire station" is a mosque.
  2. The same place mapped 2-3 times (a point and a building, or two spellings) is kept once.

Usage (from the project root folder):
    python3 scripts/build_facilities.py               # download, clean, save
    python3 scripts/build_facilities.py --clean-only  # clean the saved file again (no internet)
"""

import argparse
import difflib
import json
import math
import os
import re
import time
from typing import Any, Dict, List, Tuple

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


# ---- Cleaning rules (checked on the station name, ignoring upper/lower case) ----
# 1. A station is kept only if its name says it sends vehicles out ...
KEEP_IF = {
    "ambulance": r"hospita|hospitl|haspatal|হাসপাতাল|হসপিটাল|medical college|institute|trauma|burn",
    "fire": r"fire",
    "police": r"police|thana|থানা|পুলিশ|\brab\b|rapid action|fari|phari|\bps\b",
}
# ... and nothing in its name says it does not
DROP_IF = {
    "ambulance": (
        r"\beye\b|chokkhu|ophthalm|phaco|retina|dental|dentist|\bent\b|psychiatr|\bmental\b|মানসিক|"   # no emergency ambulance
        r"homeo|homio|humio|veterin|\bvet\b|unani|ayurved|ayrbed|hijama|infertility|vaccination|hearing|nuclear|"
        r"pharma|phermacy|medical hall|clinic|dispensary|consultation|laboratory|information cent|"
        r"health cent|health fair|health services|mch-fp|nursing|"
        r"outdoor|\bopd\b|department|\bward\b|\bicu\b|building|buding|bldg|\bblock\b|"                  # one part of a hospital
        r"head office|supply chain|field office"),
    "fire": r"instrument|mosque|community|response team",
    "police": (r"office|commissioner|mess|staff area|prosecution|intelligence|ansar|bus building|"
               r"\bcid\b|\bpbi\b|carabinieri|head ?quarter|naval"),
}
# 2. Names that say nothing but the kind of place ("Police Box")
GENERIC_NAME = re.compile(r"^(police box|police station|fire station|traffic police box|trafic police box|"
                          r"police checkpost|hospital)$", re.I)
# Words that do not tell two places apart ("Square Hospital Ltd" = "Square Hospitals")
NAME_FILLER = set(("the and of ltd limited pvt private hospital hospitals general dhaka bangladesh medical "
                   "college national institute police station thana ps fire service civil defence model").split())


def distance_km(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    d_lat = math.radians(b["lat"] - a["lat"])
    d_lng = math.radians(b["lng"] - a["lng"])
    h = (math.sin(d_lat / 2) ** 2 +
         math.cos(math.radians(a["lat"])) * math.cos(math.radians(b["lat"])) * math.sin(d_lng / 2) ** 2)
    return 12742.0 * math.asin(math.sqrt(h))


def sends_vehicles(service: str, name: str) -> bool:
    return bool(re.search(KEEP_IF[service], name, re.I)) and not re.search(DROP_IF[service], name, re.I)


def name_words(name: str) -> set:
    """The words that identify a place (Latin letters, text before the first comma)."""
    words = [w for w in re.findall(r"[a-z0-9]+", name.lower().split(",")[0]) if len(w) > 1]
    return {w for w in words if w not in NAME_FILLER} or set(words)


def same_place(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Two entries of one service that are really one station."""
    d = distance_km(a, b)
    if d < 0.06 and (GENERIC_NAME.match(a["name"]) or GENERIC_NAME.match(b["name"])):
        return True                     # "Police Box" 13 m from "Jahangir Gate Police Box"
    wa, wb = name_words(a["name"]), name_words(b["name"])
    if not wa or not wb:
        return False
    if d < 0.3 and len(wa & wb) / len(wa | wb) >= 0.6:
        return True                     # "Square Hospital" and "Square Hospitals" 8 m apart
    ratio = difflib.SequenceMatcher(None, " ".join(sorted(wa)), " ".join(sorted(wb))).ratio()
    return d < 0.1 and ratio >= 0.8     # spelling variants: "Sabujbag" / "Sobujbag" Thana


def clean(stations: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Applies the two cleaning rules. Returns (kept stations, how many each rule removed)."""
    real = [s for s in stations if sends_vehicles(s["service"], s["name"])]
    # Best-named entry first (a real name, no ", Road, Dhaka" address in it, short), so it is the one kept
    real.sort(key=lambda s: (0 if GENERIC_NAME.match(s["name"]) else 1, 0 if "," in s["name"] else 1,
                             -len(s["name"])), reverse=True)
    kept: List[Dict[str, Any]] = []
    for s in real:
        if not any(k["service"] == s["service"] and same_place(k, s) for k in kept):
            kept.append(s)
    kept.sort(key=lambda s: (s["service"], s["name"], s["lat"]))
    return kept, {"doesNotSendVehicles": len(stations) - len(real), "duplicates": len(real) - len(kept)}


def download() -> Dict[str, Any]:
    """Try each Overpass server, with back-off, until one answers."""
    import requests   # only needed here, so --clean-only works without it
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
    meta = {
        "source": "OpenStreetMap contributors (ODbL), downloaded via the Overpass API",
        "builtAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "bbox": {"south": BBOX[0], "west": BBOX[1], "north": BBOX[2], "east": BBOX[3]},
        "defaultUnits": DEFAULT_UNITS,
    }
    return finish(meta, stations)


def finish(meta: Dict[str, Any], stations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Cleans the list and fills in the counts."""
    kept, removed = clean(stations)
    meta = dict(meta)
    meta["counts"] = {svc: sum(1 for s in kept if s["service"] == svc) for svc in DEFAULT_UNITS}
    meta["removedWhenCleaning"] = {k: meta.get("removedWhenCleaning", {}).get(k, 0) + v for k, v in removed.items()}
    print(f"[facilities] kept {meta['counts']}, removed {removed}")
    return {"meta": meta, "stations": kept}


def main():
    parser = argparse.ArgumentParser(description="Build the list of Dhaka emergency stations from OpenStreetMap")
    parser.add_argument("--clean-only", action="store_true",
                        help="clean the saved backend/data/dhaka_facilities.json again instead of downloading")
    args = parser.parse_args()
    if args.clean_only:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        data = finish(saved["meta"], saved["stations"])
    else:
        data = build(download())
    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    print(f"[facilities] saved {OUTPUT_FILE} ({len(data['stations'])} stations)")


if __name__ == "__main__":
    main()
