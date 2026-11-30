"""
DYNAMIC EDGE COST ENGINE (PYTHON BACKEND)

Edge cost = travel time in minutes on that road piece (or km in "shortest" mode), from:
  - road length (real OSM curve) and speed (OSM maxspeed or a default per road class)
  - live conditions the user sets by clicking a road: jam, flood, rally, construction, crime, closure
  - the vehicle profile (car, bike, bus, and the emergency vehicles: ambulance, fire truck, police car)

Road pieces in the OSM graph are short (median ~56 m), so every delay and penalty is
charged PER KILOMETRE of road. A fixed per-piece penalty would make the router prefer
routes with fewer intersections instead of shorter/faster ones.
"""

from typing import Any, Dict, Optional, Set

from backend.graph_data import DEFAULT_CRIME_RISK, haversine_km

INF = float("inf")
MIN_CRAWL_SPEED = 3.0  # km/h, even the worst jam still moves

VEHICLES = ("car", "bike", "bus", "ambulance", "fire_truck", "police")
# Emergency vehicles use sirens: they only care about arrival time (no safety term)
EMERGENCY_VEHICLES = ("ambulance", "fire_truck", "police")
# How much of a jam each vehicle feels: 1.0 = all of it (car)
JAM_SHARE = {"bike": 0.35, "ambulance": 0.15, "police": 0.2, "fire_truck": 0.3}
CONSTRUCTION_SPEED = {"ambulance": 0.8, "police": 0.8, "bike": 0.7, "fire_truck": 0.6}
QUEUE_MIN_PER_KM = {"ambulance": 0.5, "police": 0.5, "fire_truck": 1.0, "bike": 1.0, "bus": 4.0}
CONSTRUCTION_MIN_PER_KM = {"ambulance": 1.0, "police": 1.0, "fire_truck": 2.5, "bike": 2.0, "bus": 6.0}


class CostEngine:
    def __init__(self, edges: Dict[str, Dict[str, Any]]):
        self.edges = edges
        self.cost_mode = "balanced"  # 'balanced', 'fastest', 'safest', 'shortest'
        self.vehicle_type = "car"    # one of VEHICLES
        self.safety_weight = 15.0
        self.night_mode = False
        self.modified: Set[str] = set()   # ids of roads the user changed
        self._max_speed_cache: Dict[str, float] = {}

    def set_mode(self, mode: str):
        self.cost_mode = mode if mode in ("balanced", "fastest", "safest", "shortest") else "balanced"

    def set_vehicle_type(self, vehicle: str):
        self.vehicle_type = vehicle.lower() if vehicle.lower() in VEHICLES else "car"

    def invalidate_speed_cache(self):
        self._max_speed_cache.clear()

    def _vehicle_base_speed(self, base_speed: float, lanes: int) -> float:
        if self.vehicle_type == "bike":
            if lanes <= 2:
                base_speed = min(50.0, base_speed * 1.15)
        elif self.vehicle_type in ("ambulance", "police"):
            base_speed = min(75.0, base_speed * 1.1)
        elif self.vehicle_type == "fire_truck":
            base_speed = min(60.0, base_speed)
            if lanes <= 1:
                base_speed *= 0.75  # a big truck is slow in a one-lane street
        elif self.vehicle_type == "bus":
            base_speed = min(45.0, base_speed)
            if lanes <= 2:
                base_speed *= 0.65  # heavy bottleneck in narrow streets
        return base_speed

    def max_speed_kmh(self) -> float:
        """Fastest speed this vehicle can reach on any road - keeps the A* heuristic admissible."""
        cached = self._max_speed_cache.get(self.vehicle_type)
        if cached is not None:
            return cached
        fastest = MIN_CRAWL_SPEED
        for e in self.edges.values():
            fastest = max(fastest, self._vehicle_base_speed(float(e["baseSpeed"]), int(e["lanes"])))
        self._max_speed_cache[self.vehicle_type] = fastest
        return fastest

    def calculate_edge_cost(self, edge: Dict[str, Any]) -> float:
        # Virtual piece of a road (start/destination point): fraction of the real road's cost
        parent_id = edge.get("parentEdgeId")
        if parent_id is not None:
            parent = self.edges.get(parent_id)
            if parent is None:
                return INF
            parent_cost = self.calculate_edge_cost(parent)
            return INF if parent_cost == INF else parent_cost * edge["fraction"]

        # 1. Hard blockages
        if edge["isClosed"] or edge["isWaterlogged"] or edge["isProtestBlocked"]:
            return INF

        dist_km = edge["baseDistance"]

        # 2. Shortest distance mode
        if self.cost_mode == "shortest":
            return dist_km

        # 3. Vehicle profile
        lanes = int(edge["lanes"])
        base_speed = self._vehicle_base_speed(float(edge["baseSpeed"]), lanes)
        jam = float(edge["jamMultiplier"])
        if self.vehicle_type in JAM_SHARE:
            # motorcycles filter through gridlock; sirens clear part of the queue
            jam = 1.0 + (jam - 1.0) * JAM_SHARE[self.vehicle_type]
        elif self.vehicle_type == "bus":
            jam = max(1.0, jam * 1.2)             # buses cannot weave through traffic

        # 4. Effective speed
        speed = base_speed / max(1.0, jam)
        if edge["isConstruction"]:
            speed *= CONSTRUCTION_SPEED.get(self.vehicle_type, 0.5)
        speed = max(MIN_CRAWL_SPEED, speed)

        # 5. Extra queue delay, in minutes per km of road
        jam_excess = max(0.0, jam - 1.0)
        queue_min_per_km = QUEUE_MIN_PER_KM.get(self.vehicle_type, 3.0)
        construction_min_per_km = CONSTRUCTION_MIN_PER_KM.get(self.vehicle_type, 5.0)
        delay_min = dist_km * (jam_excess * queue_min_per_km +
                               (construction_min_per_km if edge["isConstruction"] else 0.0))

        travel_time_min = dist_km / speed * 60.0 + delay_min
        if self.cost_mode == "fastest" or self.vehicle_type in EMERGENCY_VEHICLES:
            return travel_time_min

        # 6. Safety: crime risk penalty, also per km
        safety = 30.0 if self.cost_mode == "safest" else (20.0 if self.night_mode else self.safety_weight)
        if self.vehicle_type == "bike":
            safety *= 1.3   # two-wheelers are more exposed
        return travel_time_min + edge["crimeRisk"] * safety * dist_km

    def calculate_heuristic_coords(self, a, b) -> float:
        """
        h(n): straight-line (Haversine) distance to the goal, turned into the minimum possible
        travel time at the fastest road speed. Never more than the real cost -> admissible.
        """
        dist_km = haversine_km(a[0], a[1], b[0], b[1]) * (1.0 - 1e-9)   # guard against float rounding
        if self.cost_mode == "shortest":
            return dist_km
        return dist_km / self.max_speed_kmh() * 60.0

    # ---------- road condition changes (from map clicks) ----------
    @staticmethod
    def is_troubled(e: Dict[str, Any]) -> bool:
        return (e["isClosed"] or e["isWaterlogged"] or e["isProtestBlocked"] or e["isConstruction"]
                or abs(e["jamMultiplier"] - 1.0) > 1e-9 or abs(e["crimeRisk"] - DEFAULT_CRIME_RISK) > 1e-9
                or e["baseSpeed"] != e["defaultSpeed"])

    def update_edge(self, edge_id: str, changes: Dict[str, Any]):
        e = self.edges[edge_id]
        speed_before = e["baseSpeed"]
        for key in ("jamMultiplier", "isWaterlogged", "isProtestBlocked", "isConstruction", "crimeRisk", "isClosed"):
            if changes.get(key) is not None:
                e[key] = changes[key]
        if changes.get("baseSpeed") is not None and changes["baseSpeed"] > 0:
            e["baseSpeed"] = float(changes["baseSpeed"])
        if e["baseSpeed"] != speed_before:
            self.invalidate_speed_cache()   # the heuristic's speed bound depends on road speeds
        if self.is_troubled(e):
            self.modified.add(edge_id)
        else:
            self.modified.discard(edge_id)

    def reset_all_roads(self):
        for edge_id in list(self.modified):
            e = self.edges[edge_id]
            e["jamMultiplier"] = 1.0
            e["isWaterlogged"] = False
            e["isProtestBlocked"] = False
            e["isConstruction"] = False
            e["crimeRisk"] = DEFAULT_CRIME_RISK
            e["isClosed"] = False
            e["baseSpeed"] = e["defaultSpeed"]
        self.modified.clear()
        self.invalidate_speed_cache()
