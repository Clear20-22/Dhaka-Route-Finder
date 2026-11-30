"""
DHAKA ROAD GRAPH (PYTHON BACKEND)

Loads the real OpenStreetMap road network of Dhaka (built once by scripts/build_osm_graph.py)
and gives fast look-ups the rest of the server needs:
  - nodes      : road intersections / dead ends (about 40k), stored by number 0..N-1
  - edges      : road pieces between two nodes, with their full curve, length and speed
  - adjacency  : node -> [(neighbour node, edge id), ...]  (roads are treated as two-way)
  - grid index : finds the road nearest to a clicked map point without checking every road
"""

import json
import math
import os
from collections import defaultdict, deque
from typing import Any, Dict, Iterable, List, Optional, Tuple

GRAPH_FILE = os.path.join(os.path.dirname(__file__), "data", "dhaka_osm_graph.json")

EARTH_RADIUS_KM = 6371.0
INF_KM = float("inf")
GRID_CELL_DEG = 0.002          # spatial index cell size (about 200 m)
DEFAULT_CRIME_RISK = 0.05

ROAD_CLASS_LABELS = {
    "motorway": "Expressway", "motorway_link": "Expressway ramp",
    "trunk": "Highway", "trunk_link": "Highway ramp",
    "primary": "Main road", "primary_link": "Main road link",
    "secondary": "Secondary road", "secondary_link": "Secondary road link",
    "tertiary": "Local road", "tertiary_link": "Local road link",
    "unclassified": "Minor road", "residential": "Residential lane", "living_street": "Narrow lane",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (math.sin(d_lat / 2.0) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         (math.sin(d_lon / 2.0) ** 2))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def polyline_length_km(coords: List[List[float]]) -> float:
    return sum(haversine_km(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
               for i in range(len(coords) - 1))


def project_on_segment(lat: float, lng: float, a: List[float], b: List[float]) -> Tuple[float, List[float]]:
    """
    Closest point to (lat, lng) on segment a-b, using a local flat projection
    (longitude scaled by cos(latitude)) - exact enough for road pieces of a few hundred metres.
    Returns (t along the segment 0..1, projected [lat, lng]).
    """
    k = math.cos(math.radians(lat))
    ax, ay = (a[1] - lng) * k, a[0] - lat
    bx, by = (b[1] - lng) * k, b[0] - lat
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq == 0.0:
        return 0.0, [a[0], a[1]]
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / seg_len_sq))
    return t, [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])]


class RoadGraph:
    def __init__(self, path: str = GRAPH_FILE):
        if not os.path.exists(path):
            raise SystemExit(f"Road graph file not found: {path}\nBuild it with: python3 scripts/build_osm_graph.py")
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        self.meta: Dict[str, Any] = data["meta"]
        road_classes: List[str] = data["roadClasses"]
        names: List[str] = data["names"]

        self.node_lat: List[float] = [n[0] for n in data["nodes"]]
        self.node_lng: List[float] = [n[1] for n in data["nodes"]]
        self.node_count = len(self.node_lat)

        self.edges: Dict[str, Dict[str, Any]] = {}
        self.coords: Dict[str, List[List[float]]] = {}   # edge id -> road curve, ordered u -> v
        self.adjacency: List[List[Tuple[int, str]]] = [[] for _ in range(self.node_count)]

        for i, (u, v, cls_idx, name_idx, lanes, speed, oneway, length_m, way_id, middle) in enumerate(data["edges"]):
            edge_id = f"e{i}"
            road_class = road_classes[cls_idx]
            name = names[name_idx]
            self.edges[edge_id] = {
                "id": edge_id,
                "u": u,
                "v": v,
                "name": name,
                "roadName": name or ROAD_CLASS_LABELS.get(road_class, "Road"),
                "roadClass": road_class,
                "osmWayId": way_id,
                "baseDistance": length_m / 1000.0,   # km (replaced below by the exact curve length)
                "lanes": lanes,
                "baseSpeed": speed,                  # km/h
                "defaultSpeed": speed,
                "oneway": oneway,                    # kept for information; routing is two-way
                # Live road conditions (changed by clicking a road on the map)
                "jamMultiplier": 1.0,
                "isWaterlogged": False,
                "isProtestBlocked": False,
                "isConstruction": False,
                "crimeRisk": DEFAULT_CRIME_RISK,
                "isClosed": False,
            }
            line = [[self.node_lat[u], self.node_lng[u]]]
            line += [[middle[j], middle[j + 1]] for j in range(0, len(middle), 2)]
            line.append([self.node_lat[v], self.node_lng[v]])
            self.coords[edge_id] = line
            # Exact length of the road curve. The file stores it rounded to 0.1 m, which can be a few
            # cm SHORTER than the straight line between the two ends - and then the straight-line
            # heuristic of A* would over-estimate (not admissible).
            self.edges[edge_id]["baseDistance"] = polyline_length_km(line)
            self.adjacency[u].append((v, edge_id))
            self.adjacency[v].append((u, edge_id))

        self._name_cache: Dict[int, str] = {}
        self._grid: Dict[Tuple[int, int], List[Tuple[str, int]]] = defaultdict(list)
        self._build_grid()

    # ---------- spatial index ----------
    @staticmethod
    def _cell(lat: float, lng: float) -> Tuple[int, int]:
        return int(math.floor(lat / GRID_CELL_DEG)), int(math.floor(lng / GRID_CELL_DEG))

    def _build_grid(self):
        """Every road segment (between two consecutive curve points) is stored in each cell its box touches."""
        for edge_id, line in self.coords.items():
            for i in range(len(line) - 1):
                (lat1, lng1), (lat2, lng2) = line[i], line[i + 1]
                r0, c0 = self._cell(min(lat1, lat2), min(lng1, lng2))
                r1, c1 = self._cell(max(lat1, lat2), max(lng1, lng2))
                for r in range(r0, r1 + 1):
                    for c in range(c0, c1 + 1):
                        self._grid[(r, c)].append((edge_id, i))

    def _segments_near(self, lat: float, lng: float, ring: int) -> Iterable[Tuple[str, int]]:
        r0, c0 = self._cell(lat, lng)
        for r in range(r0 - ring, r0 + ring + 1):
            for c in range(c0 - ring, c0 + ring + 1):
                if max(abs(r - r0), abs(c - c0)) == ring:   # only the outer square of this ring
                    yield from self._grid.get((r, c), ())

    # ---------- look-ups ----------
    def node_coord(self, node: int) -> List[float]:
        return [self.node_lat[node], self.node_lng[node]]

    def node_name(self, node: int) -> str:
        """Intersections have no name in OSM, so name them after the roads that meet there."""
        cached = self._name_cache.get(node)
        if cached is not None:
            return cached
        roads: List[str] = []
        for _, edge_id in self.adjacency[node]:
            name = self.edges[edge_id]["name"]
            if name and name not in roads:
                roads.append(name)
        if len(roads) >= 2:
            label = f"{roads[0]} & {roads[1]} junction"
        elif roads:
            label = f"{roads[0]} · node {node}"
        else:
            cls = self.edges[self.adjacency[node][0][1]]["roadClass"] if self.adjacency[node] else ""
            label = f"{ROAD_CLASS_LABELS.get(cls, 'Road')} · node {node}"
        self._name_cache[node] = label
        return label

    def snap(self, lat: float, lng: float, max_km: float = 0.6) -> Optional[Dict[str, Any]]:
        """
        Projects a clicked point onto the nearest road segment.
        Searches the grid ring by ring around the click; stops once no closer road can exist.
        """
        best = None   # (distance_km, edge_id, segment index, t, point)
        cell_km = GRID_CELL_DEG * 111.0 * math.cos(math.radians(lat))  # narrowest side of a cell
        max_ring = int(max_km / cell_km) + 2
        for ring in range(0, max_ring + 1):
            for edge_id, seg in self._segments_near(lat, lng, ring):
                line = self.coords[edge_id]
                t, point = project_on_segment(lat, lng, line[seg], line[seg + 1])
                dist = haversine_km(lat, lng, point[0], point[1])
                if best is None or dist < best[0]:
                    best = (dist, edge_id, seg, t, point)
            # Anything in a farther ring is at least ring * cell size away
            if best is not None and best[0] <= ring * cell_km:
                break
        if best is None or best[0] > max_km:
            return None
        return self.locate_on_edge(best[1], lat, lng, best)

    def locate_on_edge(self, edge_id: str, lat: float, lng: float, hit=None) -> Dict[str, Any]:
        """Where on this road the point lies: segment index, distance from 'u', fraction of the road."""
        line = self.coords[edge_id]
        if hit is None:
            hit = None
            for i in range(len(line) - 1):
                t, point = project_on_segment(lat, lng, line[i], line[i + 1])
                dist = haversine_km(lat, lng, point[0], point[1])
                if hit is None or dist < hit[0]:
                    hit = (dist, edge_id, i, t, point)
        dist, _, seg, t, point = hit
        offset_km = polyline_length_km(line[: seg + 1]) + haversine_km(line[seg][0], line[seg][1], point[0], point[1])
        length_km = polyline_length_km(line)
        return {
            "edgeId": edge_id,
            "lat": point[0],
            "lng": point[1],
            "segIdx": seg,
            "offsetKm": offset_km,         # road distance from the edge's 'u' end to the point
            "lengthKm": length_km,
            "fraction": min(1.0, offset_km / length_km) if length_km > 0 else 0.0,
            "distanceFromClickKm": dist,
        }

    def edges_in_bbox(self, south: float, west: float, north: float, east: float,
                      limit: int = 6000) -> Tuple[List[str], bool]:
        """Edge ids with at least one segment inside the box (for the 'show road graph' overlay)."""
        r0, c0 = self._cell(south, west)
        r1, c1 = self._cell(north, east)
        found, seen = [], set()
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                for edge_id, _ in self._grid.get((r, c), ()):
                    if edge_id not in seen:
                        seen.add(edge_id)
                        found.append(edge_id)
                        if len(found) >= limit:
                            return found, True
        return found, False

    def stretch_along_road(self, edge_id: str, extent_km: float) -> List[str]:
        """
        The clicked road piece plus the pieces of the SAME road (same name, or same OSM way
        if unnamed) on both sides, until about extent_km of road is covered.
        Lets one click block e.g. 500 m of Mirpur Road instead of a single 60 m piece.
        """
        first = self.edges[edge_id]
        same_road = (lambda e: e["name"] == first["name"]) if first["name"] else \
                    (lambda e: e["osmWayId"] == first["osmWayId"])
        picked = [edge_id]
        covered = first["baseDistance"]
        seen = {edge_id}
        queue = deque([(first["u"], 0.0), (first["v"], 0.0)])
        while queue and covered < extent_km:
            node, walked = queue.popleft()
            for _, nb_edge in self.adjacency[node]:
                if nb_edge in seen:
                    continue
                e = self.edges[nb_edge]
                if not same_road(e):
                    continue
                seen.add(nb_edge)
                picked.append(nb_edge)
                covered += e["baseDistance"]
                far = e["v"] if e["u"] == node else e["u"]
                if walked + e["baseDistance"] < extent_km / 2.0 + 0.05:
                    queue.append((far, walked + e["baseDistance"]))
        return picked

    def _distance_to_line_km(self, point: List[float], line: List[List[float]]) -> float:
        best = INF_KM
        for i in range(len(line) - 1):
            _, p = project_on_segment(point[0], point[1], line[i], line[i + 1])
            best = min(best, haversine_km(point[0], point[1], p[0], p[1]))
        return best

    def _travel_direction(self, edge_id: str) -> Tuple[float, float]:
        """Unit vector of the one-way driving direction (OSM oneway=-1 means against u -> v)."""
        line = self.coords[edge_id]
        (lat1, lng1), (lat2, lng2) = line[0], line[-1]
        dx, dy = (lng2 - lng1) * math.cos(math.radians(lat1)), lat2 - lat1
        norm = math.hypot(dx, dy)
        sign = -1.0 if self.edges[edge_id]["oneway"] == -1 else 1.0
        return (sign * dx / norm, sign * dy / norm) if norm > 0 else (0.0, 0.0)

    def twin_carriageways(self, edge_ids: List[str], max_km: float = 0.04) -> List[str]:
        """
        Divided roads (e.g. Kazi Nazrul Islam Avenue) are mapped in OSM as TWO one-way roads
        side by side. Routing here is two-way, so blocking one side alone would let the route
        simply use the other side. This finds the matching pieces of the other carriageway:
        same road name, one-way, within max_km (40 m), and traffic flowing the OPPOSITE way
        (so the next pieces of the same side are not picked).
        """
        chosen = set(edge_ids)
        twins: List[str] = []
        for eid in edge_ids:
            e = self.edges[eid]
            if not e["oneway"] or not e["name"] or e["baseDistance"] < 0.015:
                continue
            line = self.coords[eid]
            d1 = self._travel_direction(eid)
            candidates = set()
            for p in line:
                for ring in (0, 1):
                    for oid, _ in self._segments_near(p[0], p[1], ring):
                        candidates.add(oid)
            for oid in candidates:
                if oid in chosen:
                    continue
                o = self.edges[oid]
                if o["name"] != e["name"] or not o["oneway"] or o["baseDistance"] < 0.015:
                    continue
                # Other carriageway = traffic in the opposite direction, alongside (not crossing)
                d2 = self._travel_direction(oid)
                if d1[0] * d2[0] + d1[1] * d2[1] > -0.7:
                    continue
                other = self.coords[oid]
                mid_o = other[len(other) // 2] if len(other) > 2 else \
                    [(other[0][0] + other[-1][0]) / 2, (other[0][1] + other[-1][1]) / 2]
                mid_e = line[len(line) // 2] if len(line) > 2 else \
                    [(line[0][0] + line[-1][0]) / 2, (line[0][1] + line[-1][1]) / 2]
                if min(self._distance_to_line_km(mid_o, line), self._distance_to_line_km(mid_e, other)) > max_km:
                    continue
                chosen.add(oid)
                twins.append(oid)
        return twins

    def public_edge(self, edge_id: str, with_coords: bool = True) -> Dict[str, Any]:
        """Edge data for the browser (with its curve and the names of its two ends)."""
        e = dict(self.edges[edge_id])
        e["fromName"] = self.node_name(e["u"])
        e["toName"] = self.node_name(e["v"])
        if with_coords:
            e["coordinates"] = self.coords[edge_id]
        return e


ROAD_GRAPH = RoadGraph()
