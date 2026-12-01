"""
LAB 3 — ADVERSARIAL EMERGENCY ROUTING (environment, game and simulation)

The Emergency Coordinator (MAX) drives an ambulance to a hospital on the SAME Dhaka road graph as
Lab 2 (backend/graph_data.py, 40,831 intersections). A Disruption Agent (MIN) can jam, flood or
block the road ahead, or spread false information. Each move is decided by Minimax, Alpha-Beta or
MCTS (backend/algorithms.py, Lab 3 section).

Cost of one road (both the TRUE and the PERCEIVED layer use this formula with their own values):
    edge_cost = length_km * (1 + a*congestion + b*waterlogging + g*damage + d*(1 - safety))
              + length_km * SAFETY_PENALTY        if safety < 0.2     (hard penalty: dangerous road)
    edge_cost = +infinity                         if blocked
Every attribute is a float in [0, 1]; a, b, g, d are in CONFIG below.

Road incidents set in the Lab 2 map (block / flood / jam / construction / crime) are part of the
TRUE world here too. Performance rule: the graph is NEVER copied during search; a game state only
carries two small overlays {road: changed attributes} on top of the shared base attributes.
"""
from __future__ import annotations

import heapq
import json
import math
import os
import random
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from backend.algorithms import (MAX, MIN, Game, SearchResult, SearchTimeout, alphabeta, mcts, minimax)

# ==========================================================================================
# CONFIG — every tunable number of Lab 3 lives here
# ==========================================================================================
CONFIG: Dict[str, Any] = {
    # Cost function: length_km * (1 + alpha*congestion + beta*waterlogging + gamma*damage + delta*(1-safety))
    "alpha": 1.5, "beta": 2.0, "gamma": 3.0, "delta": 1.0,
    "safety_threshold": 0.2,          # safety below this ...
    "safety_hard_penalty": 2.0,       # ... adds 2 x length_km on top (hard penalty for dangerous roads)
    "seed": 42,                       # edge attributes (and default episode seed)
    # Default incident -> hospital for the experiments (the web UI uses the clicked points)
    "start": {"name": "Karwan Bazar (incident)", "lat": 23.7510, "lon": 90.3935},
    "goal": {"name": "Dhaka Medical College Hospital", "lat": 23.725907, "lon": 90.398045},
    # Game
    "top_k": 4,                       # MAX keeps the K best neighbours (bounds the branching factor)
    "candidate_m": 3,                 # MIN acts on the first M roads of the Coordinator's plan
    "budget": 3,                      # disruptions per episode
    "max_steps": 150,
    "dead_end_penalty": 50.0,
    "disrupt_congestion": 0.5,        # +congestion of increase_congestion
    "disrupt_waterlogging": 0.6,      # +waterlogging of increase_waterlogging
    "false_info_looks_like": (0.05, 0.0, 0.0, 0.95, False),   # what a lied-about road looks like
    "false_info_min_badness": 2.0,    # only roads costing >= 2x their length are worth lying about
    "disruption_cooldown": 5,         # steps between two disruptions (organising one takes time);
                                      # part of the game rules, so the search tree obeys it too
    # Disruption Agent in the simulation
    "disruption_mode": "adversarial", # or "random"
    "random_disrupt_p": 0.3,
    "disrupt_min_gain": 0.05,         # adversary only spends budget if it hurts by at least this much
    # Search
    "depth": 4,                       # plies for Minimax / Alpha-Beta
    "rollouts": 100,                  # MCTS simulations per decision
    "mcts_c": math.sqrt(2),
    "rollout_depth": 10,
    "rollout_epsilon": 0.2,           # MAX rollout policy: epsilon-greedy toward the goal
    "rollout_disrupt_p": 0.3,         # MIN rollout policy: disrupt at random with this probability
    "mcts_reward_scale": 0.25,        # reward = exp(-extra / (0.25 * remaining)), see RoutingGame.reward
    "mcts_min_scale": 0.3,            # ... with the denominator never below this (cost units)
    # Experiments (scripts/lab3_experiments.py)
    "algorithms": ["minimax", "alphabeta", "mcts"],
    "pruning_depths": [2, 3, 4, 5, 6],
    "mcts_rollout_counts": [50, 100, 200],
    "mcts_seeds": [1, 2, 3, 4, 5],
    "mcts_test_positions": [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40],   # states on the baseline route
    "scalability_sizes": [200, 500, 3000],
    "scalability_pairs": 5,
    "timeout_sec": 60,
    "cache_limit": 200_000,
    "roll_number": "ROLL_NUMBER",     # <- put your roll number here (names the report PDF)
}

FACILITY_FILE = os.path.join(os.path.dirname(__file__), "data", "dhaka_facilities.json")
EARTH_RADIUS_KM = 6371.0
INF = float("inf")
Attr = Tuple[float, float, float, float, bool]     # (congestion, waterlogging, damage, safety, blocked)
MAJOR_ROADS = {"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
               "secondary", "secondary_link"}
SCENARIOS = ("normal", "heavy_traffic", "heavy_rain", "false_info")
ALGORITHMS = ("minimax", "alphabeta", "mcts")


def clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, a)))


# ==========================================================================================
# 1.1 THE ROAD NETWORK (the Lab 2 graph, in compact lists for fast search)
# ==========================================================================================
@dataclass
class RoadNetwork:
    """
    Nodes are 0..n-1, roads are 0..m-1 (road i = Lab 2 edge "e{i}"). List indexing is much faster
    than dictionary look-ups inside a game tree. Like Lab 2, every road is two-way.
    """
    name: str
    node_id: List[int]                 # node number in the Lab 2 graph
    lat: List[float]
    lon: List[float]
    road_u: List[int]
    road_v: List[int]
    length_km: List[float]             # exact road-curve length (Haversine along the curve)
    highway: List[str]
    lanes: List[int]
    speed: List[float]
    road_name: List[str]
    geometry: List[List[List[float]]]  # road curve [[lat, lon], ...] from u to v
    parent_road: List[int]             # road index in the full network (to inherit attributes)
    hospitals: List[Tuple[str, int]] = field(default_factory=list)
    adj: List[List[Tuple[int, int]]] = field(init=False)    # node -> [(neighbour, road)]

    def __post_init__(self) -> None:
        self.adj = [[] for _ in self.lat]
        for r, (u, v) in enumerate(zip(self.road_u, self.road_v)):
            self.adj[u].append((v, r))
            self.adj[v].append((u, r))

    @property
    def n_nodes(self) -> int:
        return len(self.lat)

    @property
    def n_roads(self) -> int:
        return len(self.road_u)

    def nearest_node(self, lat: float, lon: float) -> int:
        k = math.cos(math.radians(lat))
        return min(range(self.n_nodes), key=lambda i: (self.lat[i] - lat) ** 2 + ((self.lon[i] - lon) * k) ** 2)

    def other_end(self, road: int, node: int) -> int:
        return self.road_v[road] if self.road_u[road] == node else self.road_u[road]

    def curve(self, start: int, roads: Sequence[int]) -> List[List[float]]:
        """The real road curve of a path that starts at `start` and follows `roads`."""
        pts: List[List[float]] = [[self.lat[start], self.lon[start]]]
        x = start
        for r in roads:
            line = self.geometry[r] if self.road_u[r] == x else list(reversed(self.geometry[r]))
            pts.extend(line[1:])
            x = self.other_end(r, x)
        return pts


def network_from_road_graph(graph) -> RoadNetwork:
    """The Lab 2 RoadGraph (backend/graph_data.py) as a RoadNetwork - same nodes, same roads, same lengths."""
    m = len(graph.edges)
    edges = [graph.edges[f"e{i}"] for i in range(m)]
    net = RoadNetwork(
        "Dhaka (Lab 2 OSM network)", list(range(graph.node_count)), list(graph.node_lat), list(graph.node_lng),
        [e["u"] for e in edges], [e["v"] for e in edges], [e["baseDistance"] for e in edges],
        [e["roadClass"] for e in edges], [int(e["lanes"]) for e in edges], [float(e["defaultSpeed"]) for e in edges],
        [e["roadName"] for e in edges], [graph.coords[f"e{i}"] for i in range(m)], list(range(m)))
    return net


def largest_component(net: RoadNetwork) -> List[int]:
    """
    Largest STRONGLY connected component. Every road is two-way (an edge u->v always has v->u),
    so strongly connected = connected, and a breadth-first search finds it.
    """
    seen = [False] * net.n_nodes
    best: List[int] = []
    for s in range(net.n_nodes):
        if seen[s]:
            continue
        comp, queue = [s], [s]
        seen[s] = True
        while queue:
            x = queue.pop()
            for y, _ in net.adj[x]:
                if not seen[y]:
                    seen[y] = True
                    comp.append(y)
                    queue.append(y)
        if len(comp) > len(best):
            best = comp
    return best


def load_hospitals(net: RoadNetwork, path: str = FACILITY_FILE, max_km: float = 0.4) -> None:
    """Hospitals of the Lab 2 facility list (OSM hospitals that run ambulances), snapped to intersections."""
    with open(path, encoding="utf-8") as fh:
        stations = json.load(fh)["stations"]
    lat, lon = net.lat, net.lon
    seen = set()
    net.hospitals = []
    for s in stations:
        if s["service"] != "ambulance":
            continue
        node = net.nearest_node(s["lat"], s["lng"])
        if haversine_km(s["lat"], s["lng"], lat[node], lon[node]) <= max_km and node not in seen:
            seen.add(node)
            net.hospitals.append((s["name"], node))


def sub_network(full: RoadNetwork, nodes: Iterable[int], name: str) -> RoadNetwork:
    """The part of `full` spanned by `nodes` (roads with both ends inside), re-numbered from 0."""
    keep = sorted(set(nodes))
    index = {n: i for i, n in enumerate(keep)}
    roads = [r for r in range(full.n_roads) if full.road_u[r] in index and full.road_v[r] in index]
    sub = RoadNetwork(
        name, [full.node_id[n] for n in keep], [full.lat[n] for n in keep], [full.lon[n] for n in keep],
        [index[full.road_u[r]] for r in roads], [index[full.road_v[r]] for r in roads],
        [full.length_km[r] for r in roads], [full.highway[r] for r in roads], [full.lanes[r] for r in roads],
        [full.speed[r] for r in roads], [full.road_name[r] for r in roads], [full.geometry[r] for r in roads],
        [full.parent_road[r] for r in roads])
    sub.hospitals = [(h, index[n]) for h, n in full.hospitals if n in index]
    return sub


def ego_subnetwork(full: RoadNetwork, center: int, n_nodes: int) -> RoadNetwork:
    """
    Scalability graphs: breadth-first search from `center` until `n_nodes` intersections are
    collected, then keep the largest strongly connected component (BFS keeps it connected, so
    the size stays exactly n_nodes). Same Dhaka roads, same attributes - just a smaller piece.
    """
    order, seen, frontier = [center], {center}, [center]
    while frontier and len(order) < n_nodes:
        nxt = []
        for x in frontier:
            for y, _ in full.adj[x]:
                if y not in seen and len(order) < n_nodes:
                    seen.add(y)
                    order.append(y)
                    nxt.append(y)
        frontier = nxt
    sub = sub_network(full, order, f"Dhaka ego-graph ({len(order)} nodes)")
    comp = largest_component(sub)
    return sub if len(comp) == sub.n_nodes else sub_network(sub, comp, sub.name)


# ==========================================================================================
# 1.2 EDGE ATTRIBUTES (seeded, realistic) AND 1.5 SCENARIOS
# ==========================================================================================
# Approximate centres of frequently reported waterlogging spots in Dhaka (low-lying areas)
WATERLOGGING_HOTSPOTS = [
    ("Panthapath / Karwan Bazar", 23.7505, 90.3890, 0.85),
    ("Hatirpool / Kathalbagan", 23.7428, 90.3905, 0.80),
    ("Shantinagar / Malibagh", 23.7410, 90.4150, 0.85),
    ("Motijheel", 23.7320, 90.4180, 0.65),
    ("Mirpur 10", 23.8069, 90.3687, 0.70),
    ("Kazipara / Shewrapara", 23.7975, 90.3730, 0.70),
    ("Dhanmondi 27 / Mirpur Road", 23.7560, 90.3745, 0.60),
]
# Busy commercial hubs: traffic piles up around them on every road class
TRAFFIC_HUBS = [("Farmgate", 23.7580, 90.3897), ("Karwan Bazar", 23.7510, 90.3935),
                ("Shahbag", 23.7383, 90.3958), ("Motijheel", 23.7330, 90.4172),
                ("Gulistan", 23.7236, 90.4110), ("Mohakhali", 23.7780, 90.4050),
                ("Mirpur 10", 23.8069, 90.3687), ("Jatrabari", 23.7104, 90.4347)]
CONGESTION_BY_CLASS = {"motorway": 0.45, "trunk": 0.70, "primary": 0.65, "secondary": 0.55,
                       "tertiary": 0.40, "unclassified": 0.30, "residential": 0.20, "living_street": 0.10}
# Road types where crashes are more frequent (fast traffic, merging at ramps)
ACCIDENT_RISK_BY_CLASS = {"motorway": 0.20, "trunk": 0.20, "primary": 0.15, "motorway_link": 0.10,
                          "trunk_link": 0.10, "primary_link": 0.10, "secondary_link": 0.05}


@dataclass
class EdgeAttributes:
    """One float per road for each attribute (index = road id)."""
    congestion: List[float]
    waterlogging: List[float]
    damage: List[float]
    safety: List[float]
    blocked: List[bool]

    def attr(self, road: int) -> Attr:
        return (self.congestion[road], self.waterlogging[road], self.damage[road],
                self.safety[road], self.blocked[road])

    def subset(self, roads: Sequence[int]) -> "EdgeAttributes":
        return EdgeAttributes(*[[col[r] for r in roads] for col in
                                (self.congestion, self.waterlogging, self.damage, self.safety, self.blocked)])

    def copy(self) -> "EdgeAttributes":
        return EdgeAttributes(list(self.congestion), list(self.waterlogging), list(self.damage),
                              list(self.safety), list(self.blocked))


def _midpoints(net: RoadNetwork) -> List[Tuple[float, float]]:
    return [((net.lat[u] + net.lat[v]) / 2, (net.lon[u] + net.lon[v]) / 2) for u, v in zip(net.road_u, net.road_v)]


def _gaussian_bumps(mids: List[Tuple[float, float]], centres, sigma_km: float) -> List[float]:
    """Sum of amplitude * exp(-d^2 / 2 sigma^2): neighbouring roads get similar values (spatial correlation)."""
    k = math.cos(math.radians(23.77)) * 111.32     # km per degree of longitude at Dhaka
    two_s2 = 2 * sigma_km ** 2
    far = (5 * sigma_km) ** 2                        # beyond 5 sigma the bump is ~0: skip the exp()
    out = []
    for lat, lon in mids:
        total = 0.0
        for c in centres:
            d2 = ((lat - c[1]) * 110.57) ** 2 + ((lon - c[2]) * k) ** 2
            if d2 < far:
                total += c[3] * math.exp(-d2 / two_s2)
        out.append(total)
    return out


def generate_attributes(net: RoadNetwork, seed: int) -> EdgeAttributes:
    """
    Seeded, realistic (not uniform-noise) attributes for every road:
      congestion   : by road class (trunk/primary high, residential low) + a bump near busy hubs + noise
      waterlogging : Gaussian fall-off around low-lying hotspots (sigma 450 m), so nearby roads flood together
      damage       : 0 for most roads; ~5 % damaged (more on residential lanes), severity ~ Beta(2, 4)
      safety       : 1 = very safe. Rule: 0.95 - speed risk - narrow-lane risk - accident-prone-type risk
                     speed risk  = clip((speed_kmh - 20) / 80, 0, 0.45)   (fast traffic is dangerous)
                     narrow lane = 0.15 if the road has a single lane
                     type risk   = ACCIDENT_RISK_BY_CLASS (high-speed classes and ramps)
                     plus 1 % accident black spots (-0.45), small noise, clipped to [0.05, 1]
      blocked      : False everywhere at the start (blocks come from the Disruption Agent / the Lab 2 map)
    """
    rng = random.Random(seed)
    mids = _midpoints(net)
    hubs = _gaussian_bumps(mids, [(n, a, b, 0.25) for n, a, b in TRAFFIC_HUBS], 0.7)
    water = _gaussian_bumps(mids, WATERLOGGING_HOTSPOTS, 0.45)
    cols: Dict[str, list] = {"c": [], "w": [], "d": [], "s": []}
    for r, hw in enumerate(net.highway):
        base = CONGESTION_BY_CLASS.get(hw.replace("_link", ""), 0.3) - (0.05 if hw.endswith("_link") else 0.0)
        cols["c"].append(clip(base + hubs[r] + rng.gauss(0, 0.07)))
        low = 0.08 if hw in ("residential", "living_street", "unclassified") and water[r] > 0.1 else 0.0
        cols["w"].append(clip(water[r] * (1 + rng.gauss(0, 0.15)) + low))
        damaged = rng.random() < (0.07 if hw in ("residential", "living_street") else 0.03)
        cols["d"].append(rng.betavariate(2, 4) if damaged else 0.0)
        risk = (clip((net.speed[r] - 20) / 80, 0, 0.45) + (0.15 if net.lanes[r] <= 1 else 0.0)
                + ACCIDENT_RISK_BY_CLASS.get(hw, 0.0) + (0.45 if rng.random() < 0.01 else 0.0))
        cols["s"].append(clip(0.95 - risk + rng.gauss(0, 0.05), 0.05, 1.0))
    return EdgeAttributes(cols["c"], cols["w"], cols["d"], cols["s"], [False] * net.n_roads)


def scenario_attributes(net: RoadNetwork, base: EdgeAttributes, scenario: str, seed: int) -> EdgeAttributes:
    """
    normal        : the base attributes
    heavy_traffic : congestion x1.8 on major roads (x1.2 elsewhere), clipped to 1
    heavy_rain    : hotspots stronger (x1.7) and wider (x1.5), +0.1 rain everywhere, safety -0.1 (slippery)
    false_info    : base attributes; the Disruption Agent prefers false information
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}")
    out = base.copy()
    if scenario == "heavy_traffic":
        out.congestion = [clip(c * (1.8 if hw in MAJOR_ROADS else 1.2)) for c, hw in zip(base.congestion, net.highway)]
    elif scenario == "heavy_rain":
        rng = random.Random(seed + 1000)
        storm = _gaussian_bumps(_midpoints(net), [(n, a, b, amp * 1.7) for n, a, b, amp in WATERLOGGING_HOTSPOTS],
                                0.45 * 1.5)
        out.waterlogging = [clip(max(w, s) + 0.1 + rng.gauss(0, 0.03)) for w, s in zip(base.waterlogging, storm)]
        out.safety = [clip(s - 0.1, 0.05, 1.0) for s in base.safety]
    return out


def apply_lab2_road_incidents(attrs: EdgeAttributes, edges: Dict[str, Dict[str, Any]],
                              changed: Iterable[str]) -> EdgeAttributes:
    """
    Roads changed in the Lab 2 map become part of the TRUE world:
      closed / rally / flooded -> blocked (Lab 2 treats them as impassable too); flooded -> waterlogging 1
      jam x J                  -> congestion at least (J - 1) / 2
      construction             -> damage at least 0.6
      crime risk               -> safety at most 1 - crime risk
    """
    out = attrs.copy()
    for eid in changed:
        r, e = int(eid[1:]), edges[eid]
        if e["isClosed"] or e["isProtestBlocked"] or e["isWaterlogged"]:
            out.blocked[r] = True
        if e["isWaterlogged"]:
            out.waterlogging[r] = 1.0
        if e["jamMultiplier"] > 1.0:
            out.congestion[r] = max(out.congestion[r], clip((e["jamMultiplier"] - 1.0) / 2.0))
        if e["isConstruction"]:
            out.damage[r] = max(out.damage[r], 0.6)
        out.safety[r] = min(out.safety[r], clip(1.0 - e["crimeRisk"], 0.05, 1.0))
    return out


# ==========================================================================================
# 1.3 COST FUNCTION
# ==========================================================================================
def edge_cost(length_km: float, attr: Attr, cfg: Dict[str, Any]) -> float:
    """
    edge_cost = length_km * (1 + alpha*congestion + beta*waterlogging + gamma*damage + delta*(1 - safety))
              + length_km * safety_hard_penalty   if safety < safety_threshold (0.2)
              = +infinity                          if blocked
    Every term is >= 0, so edge_cost >= length_km >= straight-line distance: this is what makes
    the straight-line part of the heuristic admissible.
    """
    congestion, water, damage, safety, blocked = attr
    if blocked:
        return INF
    factor = (1.0 + cfg["alpha"] * congestion + cfg["beta"] * water + cfg["gamma"] * damage
              + cfg["delta"] * (1.0 - safety))
    if safety < cfg["safety_threshold"]:
        factor += cfg["safety_hard_penalty"]
    return length_km * factor


# ==========================================================================================
# 1.4 PERCEIVED vs TRUE STATE: overlays on top of the shared base attributes
# ==========================================================================================
class Overlay:
    """
    {road: attributes that differ from the scenario's base}. Immutable: a change makes a new
    overlay (copying a handful of entries, never the graph). Equal overlays are shared
    (interned by the World), so `uid` can key the heuristic cache.
    """
    __slots__ = ("data", "costs", "cheaper", "uid")

    def __init__(self, data: Dict[int, Attr], costs: Dict[int, float], cheaper: Tuple[int, ...], uid: int):
        self.data = data            # road -> Attr
        self.costs = costs          # road -> cost under this overlay
        self.cheaper = cheaper      # roads that look CHEAPER than in the base (false information)
        self.uid = uid

    def __len__(self) -> int:
        return len(self.data)


@dataclass(frozen=True)
class Plan:
    cost: float                     # remaining cost to the goal (INF if unreachable)
    nodes: Tuple[int, ...]
    roads: Tuple[int, ...]


class World:
    """
    One scenario on one network with a fixed goal: base costs, the base heuristic, overlays and
    the cached remaining-cost planner used as h(n) by every algorithm.
    """

    def __init__(self, net: RoadNetwork, attrs: EdgeAttributes, goal: int, cfg: Dict[str, Any]):
        self.net, self.attrs, self.goal, self.cfg = net, attrs, goal, cfg
        self.base_attr: List[Attr] = [attrs.attr(r) for r in range(net.n_roads)]
        self.base_cost: List[float] = [edge_cost(net.length_km[r], a, cfg) for r, a in enumerate(self.base_attr)]
        self.lat_r = [math.radians(x) for x in net.lat]
        self.lon_r = [math.radians(x) for x in net.lon]
        self.cos_lat = [math.cos(x) for x in self.lat_r]
        self.dist, self.next_road = self._dijkstra_from_goal()
        self._interned: Dict[tuple, Overlay] = {}
        self._plans: Dict[Tuple[int, int, frozenset], Plan] = {}
        self._next_uid = 0
        self.empty = self.overlay({})

    # ---------- base heuristic: one Dijkstra from the goal ----------
    def _dijkstra_from_goal(self) -> Tuple[List[float], List[int]]:
        """
        Exact remaining cost from EVERY node to the goal under the base costs. Roads are two-way,
        so the reversed graph is the graph itself. next_road[x] = first road of x's best path.
        """
        n = self.net.n_nodes
        dist, next_road = [INF] * n, [-1] * n
        dist[self.goal] = 0.0
        heap = [(0.0, self.goal)]
        adj, cost = self.net.adj, self.base_cost
        while heap:
            d, x = heapq.heappop(heap)
            if d > dist[x]:
                continue
            for y, r in adj[x]:
                nd = d + cost[r]
                if nd < dist[y]:
                    dist[y], next_road[y] = nd, r
                    heapq.heappush(heap, (nd, y))
        return dist, next_road

    # ---------- overlays ----------
    def overlay(self, data: Dict[int, Attr]) -> Overlay:
        key = tuple(sorted(data.items()))
        found = self._interned.get(key)
        if found is not None:
            return found
        if len(self._interned) > self.cfg["cache_limit"]:
            self.clear_cache()
        costs = {r: edge_cost(self.net.length_km[r], a, self.cfg) for r, a in data.items()}
        cheaper = tuple(r for r, c in costs.items() if c < self.base_cost[r] - 1e-12)
        self._next_uid += 1          # never reused, even after a cache clear
        ov = Overlay(data, costs, cheaper, self._next_uid)
        self._interned[key] = ov
        return ov

    def clear_cache(self) -> None:
        """Memory guard (and fair timing in experiments): forget interned overlays and cached plans."""
        self._interned.clear()
        self._plans.clear()

    def changed(self, ov: Overlay, road: int, attr: Attr) -> Overlay:
        """A copy of `ov` where `road` has `attr` (dropped from the overlay if equal to the base)."""
        data = dict(ov.data)
        if attr == self.base_attr[road]:
            data.pop(road, None)
        else:
            data[road] = attr
        return self.overlay(data)

    def attr(self, road: int, ov: Overlay) -> Attr:
        return ov.data.get(road, self.base_attr[road])

    def cost(self, road: int, ov: Overlay) -> float:
        c = ov.costs.get(road)
        return self.base_cost[road] if c is None else c

    def path_cost(self, roads: Iterable[int], ov: Overlay) -> float:
        return sum(self.cost(r, ov) for r in roads)

    # ---------- h(n): remaining cost under an overlay ----------
    def plan(self, node: int, ov: Overlay, avoid: frozenset = frozenset()) -> Plan:
        """
        Cheapest path node -> goal under overlay `ov` that does not pass through the `avoid` nodes
        (the junctions already visited: the ambulance may not drive back through them).
        Cached per (node, overlay, avoid); `avoid` is a frozenset shared between a state and its
        children, so its hash is computed once.
        """
        key = (node, ov.uid, avoid)
        hit = self._plans.get(key)
        if hit is None:
            hit = self._base_path_if_untouched(node, ov, avoid) or self._astar(node, ov, avoid)
            self._plans[key] = hit
        return hit

    def _base_path_if_untouched(self, node: int, ov: Overlay, avoid: frozenset) -> Optional[Plan]:
        """
        Fast path: if nothing looks cheaper than the base, and the base best path touches no changed
        road and no visited node, that path is still optimal (other roads only got MORE expensive,
        and forbidding nodes only removes paths).
        """
        if ov.cheaper or self.dist[node] == INF:
            return None
        nodes, roads, x = [node], [], node
        while x != self.goal:
            r = self.next_road[x]
            if r in ov.data:
                return None
            roads.append(r)
            x = self.net.road_v[r] if self.net.road_u[r] == x else self.net.road_u[r]
            if x in avoid:
                return None
            nodes.append(x)
        return Plan(self.dist[node], tuple(nodes), tuple(roads))

    def _astar(self, start: int, ov: Overlay, avoid: frozenset) -> Plan:
        """
        A* from `start` to the goal under `ov`. Heuristic (admissible AND consistent):
            h(x) = min( dist_base(x),  min over cheaper roads (a->b): straight(x, a) + c'(a, b) + dist_base(b) )
        dist_base is exact for paths that use no cheaper road (other roads only got more expensive);
        visited nodes are simply never entered (that only removes paths, so h stays admissible);
        a path that does use cheaper roads costs at least straight(x, a) + c'(a, b) + dist_base(b)
        for the LAST cheaper road a->b on it. With no false information, h = dist_base: A* then
        only steps off the old best path where a disruption forces it to.
        """
        net, goal, dist = self.net, self.goal, self.dist
        lures = []
        for r in ov.cheaper:
            for a, b in ((net.road_u[r], net.road_v[r]), (net.road_v[r], net.road_u[r])):
                lures.append((a, ov.costs[r] + dist[b]))
        lat_r, lon_r, cos_lat = self.lat_r, self.lon_r, self.cos_lat

        def h(x: int) -> float:
            best = dist[x]
            for a, tail in lures:
                if tail >= best:
                    continue
                s = (math.sin((lat_r[a] - lat_r[x]) / 2) ** 2
                     + cos_lat[x] * cos_lat[a] * math.sin((lon_r[a] - lon_r[x]) / 2) ** 2)
                straight = 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, s))) * (1 - 1e-9)
                if straight + tail < best:
                    best = straight + tail
            return best

        g = {start: 0.0}
        parent: Dict[int, Tuple[int, int]] = {}
        closed = set()
        h0 = h(start)
        if h0 == INF:
            return Plan(INF, (start,), ())
        heap = [(h0, 0.0, start)]           # (f, -g, node): ties go to the deeper node
        base_cost, costs, adj = self.base_cost, ov.costs, net.adj
        while heap:
            f, neg_g, x = heapq.heappop(heap)
            if x in closed:
                continue
            if x == goal:
                return self._rebuild(start, parent, g[goal])
            closed.add(x)
            gx = -neg_g
            for y, r in adj[x]:
                c = costs.get(r)
                if c is None:
                    c = base_cost[r]
                if c == INF or y in closed or y in avoid:
                    continue
                ng = gx + c
                if ng < g.get(y, INF):
                    hy = h(y)
                    if hy == INF:
                        continue
                    g[y] = ng
                    parent[y] = (x, r)
                    heapq.heappush(heap, (ng + hy, -ng, y))
        return Plan(INF, (start,), ())

    def _rebuild(self, start: int, parent: Dict[int, Tuple[int, int]], cost: float) -> Plan:
        nodes, roads, x = [self.goal], [], self.goal
        while x != start:
            p, r = parent[x]
            roads.append(r)
            nodes.append(p)
            x = p
        return Plan(cost, tuple(reversed(nodes)), tuple(reversed(roads)))


# ==========================================================================================
# 2. GAME FORMULATION
# ==========================================================================================
@dataclass(frozen=True)
class Action:
    """kind: 'move' (MAX) or 'none' / 'congestion' / 'waterlogging' / 'block' / 'false_info' (MIN)."""
    kind: str
    road: int = -1
    to: int = -1        # destination node of a move

    def __str__(self) -> str:
        if self.kind == "move":
            return f"move->{self.to}"
        return "no_disruption" if self.kind == "none" else f"{self.kind}(road {self.road})"


NO_DISRUPTION = Action("none")


@dataclass(frozen=True)
class RouteState:
    """
    node      : where the ambulance is
    path      : nodes visited so far, in order (no revisits allowed)
    visited   : the same nodes as a frozenset (fast 'in' test; also the avoid-set for neighbours' plans)
    before    : visited nodes except the current one (the avoid-set for this node's plan)
    g         : cost accumulated so far. For moves really made it is the TRUE cost; for the
                hypothetical moves inside a search tree it is the PERCEIVED (believed) cost.
    perceived : overlay of what the Coordinator believes;  true: overlay of the real world
    budget    : disruptions the adversary may still make
    ready_at  : first step at which the adversary may disrupt again (cooldown between disruptions)
    step      : Coordinator moves made (for the step limit)
    to_move   : MAX (Coordinator) or MIN (Disruption Agent)
    """
    node: int
    path: Tuple[int, ...]
    visited: frozenset
    before: frozenset
    g: float
    perceived: Overlay
    true: Overlay
    budget: int
    ready_at: int
    step: int
    to_move: str


class RoutingGame(Game):
    """Emergency Coordinator (MAX) vs Disruption Agent (MIN) on a World."""

    def __init__(self, world: World, cfg: Dict[str, Any]):
        self.world, self.cfg = world, cfg
        self.net = world.net

    # ---------- setup ----------
    def initial_state(self, start: int) -> RouteState:
        w = self.world
        return self.reveal(RouteState(start, (start,), frozenset([start]), frozenset(), 0.0, w.empty, w.empty,
                                      self.cfg["budget"], 0, 0, MAX))

    def remaining(self, state: RouteState, ov: Optional[Overlay] = None) -> Plan:
        """The Coordinator's best path from where it is, never through visited junctions."""
        return self.world.plan(state.node, state.perceived if ov is None else ov, state.before)

    # ---------- Game interface ----------
    def current_player(self, state: RouteState) -> str:
        return state.to_move

    def is_terminal(self, state: RouteState) -> bool:
        return (state.node == self.world.goal or state.step >= self.cfg["max_steps"]
                or (state.to_move == MAX and not self._has_move(state)))

    def get_actions(self, state: RouteState) -> List[Action]:
        return self.max_actions(state) if state.to_move == MAX else self.min_actions(state, ordered=True)

    def apply(self, state: RouteState, action: Action) -> RouteState:
        if action.kind == "move":            # hypothetical move inside the search: believed cost
            return self._moved(state, action, self.world.cost(action.road, state.perceived))
        if action.kind == "none":
            return replace(state, to_move=MAX)
        perceived, true = self._disrupt(state, action)
        return replace(state, perceived=perceived, true=true, budget=state.budget - 1,
                       ready_at=state.step + self.cfg["disruption_cooldown"], to_move=MAX)

    def _moved(self, state: RouteState, action: Action, paid: float) -> RouteState:
        # `before` of the child IS the parent's `visited` object: plans of the child reuse its hash
        return replace(state, node=action.to, path=state.path + (action.to,), visited=state.visited | {action.to},
                       before=state.visited, g=state.g + paid, step=state.step + 1, to_move=MIN)

    def evaluate(self, state: RouteState) -> float:
        """Utility for MAX = -(cost already travelled + estimated remaining cost h(node))."""
        if state.node == self.world.goal:
            return -state.g
        if state.to_move == MAX and not self._has_move(state):
            return -(state.g + self.cfg["dead_end_penalty"])
        h = self.remaining(state).cost
        if h == INF:
            return -(state.g + self.cfg["dead_end_penalty"])
        return -(state.g + h)

    def rollout_action(self, state: RouteState, rng: random.Random) -> Action:
        """MAX: epsilon-greedy toward the goal (best move by cost + h). MIN: random disruption with prob. p."""
        if state.to_move == MAX:
            actions = self.max_actions(state)
            return rng.choice(actions) if rng.random() < self.cfg["rollout_epsilon"] else actions[0]
        if state.budget > 0 and rng.random() < self.cfg["rollout_disrupt_p"]:
            options = [a for a in self.min_actions(state, ordered=False) if a.kind != "none"]
            if options:
                return rng.choice(options)
        return NO_DISRUPTION

    def reward(self, state: RouteState, root: RouteState) -> float:
        """
        Normalised negative total cost in [0, 1], relative to the root's own estimate:
            reward = exp( -(total - root_total) / (k * root_remaining) ),   k = mcts_reward_scale (0.25)
        1 = as good as the root expected; a detour costing 25 % of the remaining trip gives 0.37;
        a dead end gives ~0. Scaling by the remaining cost keeps the signal sharp far from the
        goal, and exp() never saturates, so close to the goal a better move still scores higher.
        """
        root_total = -self.evaluate(root)
        extra = -self.evaluate(state) - root_total
        scale = max(self.cfg["mcts_reward_scale"] * (root_total - root.g), self.cfg["mcts_min_scale"])
        return min(1.0, math.exp(-max(0.0, extra) / scale))

    # ---------- MAX actions ----------
    def _has_move(self, state: RouteState) -> bool:
        w, ov = self.world, state.perceived
        return any(nbr not in state.visited and w.cost(r, ov) < INF for nbr, r in self.net.adj[state.node])

    def max_actions(self, state: RouteState) -> List[Action]:
        """
        Move to an unvisited neighbour whose road is not blocked (in the perceived state).
        Only the top-K by (perceived road cost + h(neighbour)) are kept: this bounds the
        branching factor AND gives Alpha-Beta its best-first move ordering.
        """
        w, ov = self.world, state.perceived
        scored = []
        for nbr, r in self.net.adj[state.node]:
            if nbr in state.visited:
                continue
            c = w.cost(r, ov)
            if c == INF:
                continue
            scored.append((c + w.plan(nbr, ov, state.visited).cost, nbr, r))
        scored.sort()
        return [Action("move", r, nbr) for _, nbr, r in scored[: self.cfg["top_k"]]]

    # ---------- MIN actions ----------
    def candidate_roads(self, state: RouteState) -> Tuple[List[int], List[int]]:
        """
        (roads to disrupt, roads to lie about):
          disrupt : the first M roads of the Coordinator's current best perceived path
          lie     : 'bad' roads (true cost per km high) leaving nodes 1..M of that path, not on it.
                    Making a bad road look good is what can lure the Coordinator off course; the
                    lie is only discovered when it reaches that junction (reveal).
        """
        w, m = self.world, self.cfg["candidate_m"]
        plan = self.remaining(state)
        on_path = set(plan.roads)
        disrupt = list(plan.roads[:m])
        lies = []
        for x in plan.nodes[1: m + 1]:
            for nbr, r in self.net.adj[x]:
                if r in on_path or nbr in state.visited:
                    continue
                badness = w.cost(r, state.true) / self.net.length_km[r]
                if badness >= self.cfg["false_info_min_badness"]:
                    lies.append((badness, r))
        lies = [r for _, r in sorted(lies, reverse=True)[:m]]
        return disrupt, lies

    def min_actions(self, state: RouteState, ordered: bool = True) -> List[Action]:
        """
        no_disruption, increase_congestion, increase_waterlogging, block (only if the goal stays
        reachable) on the candidate roads, and false_info on the lure roads. Budget 0 -> only
        no_disruption, and so does the cooldown after a disruption (the same rule binds the
        real agent). Ordered = most damaging first (by the child's evaluation), for Alpha-Beta.
        """
        if state.budget <= 0 or state.step < state.ready_at or state.node == self.world.goal:
            return [NO_DISRUPTION]
        disrupt, lies = self.candidate_roads(state)
        actions = [NO_DISRUPTION]
        for r in disrupt:
            for kind in ("congestion", "waterlogging", "block"):
                a = Action(kind, r)
                if self._changes_something(state, a) and (kind != "block" or self._goal_reachable_if_blocked(state, r)):
                    actions.append(a)
        actions += [Action("false_info", r) for r in lies if self._changes_something(state, Action("false_info", r))]
        if ordered:
            actions.sort(key=lambda a: self.evaluate(self.apply(state, a)))
        return actions

    def _effect(self, kind: str, attr: Attr) -> Attr:
        c, wl, d, s, b = attr
        if kind == "congestion":
            return (min(1.0, c + self.cfg["disrupt_congestion"]), wl, d, s, b)
        if kind == "waterlogging":
            return (c, min(1.0, wl + self.cfg["disrupt_waterlogging"]), d, s, b)
        if kind == "block":
            return (c, wl, d, s, True)
        return tuple(self.cfg["false_info_looks_like"])            # false_info: "clear and safe"

    def _changes_something(self, state: RouteState, action: Action) -> bool:
        layer = state.perceived if action.kind == "false_info" else state.true
        old = self.world.attr(action.road, layer)
        return self._effect(action.kind, old) != old

    def _goal_reachable_if_blocked(self, state: RouteState, road: int) -> bool:
        w = self.world
        test = w.changed(state.perceived, road, self._effect("block", w.attr(road, state.perceived)))
        return self.remaining(state, test).cost < INF

    def _disrupt(self, state: RouteState, action: Action) -> Tuple[Overlay, Overlay]:
        """
        Real disruptions (congestion, waterlogging, block) change the TRUE world and are reported,
        so the PERCEIVED layer gets the same new values. False information changes ONLY the
        perceived layer - the world itself is as bad as before.
        """
        w, r = self.world, action.road
        if action.kind == "false_info":
            return w.changed(state.perceived, r, self._effect("false_info", w.attr(r, state.perceived))), state.true
        new_true = self._effect(action.kind, w.attr(r, state.true))
        return w.changed(state.perceived, r, new_true), w.changed(state.true, r, new_true)

    # ---------- the real world (used by the simulation, not by the search) ----------
    def reveal(self, state: RouteState) -> RouteState:
        """Arriving at a junction shows the truth about its roads: perceived := true for them."""
        w, ov = self.world, state.perceived
        for _, r in self.net.adj[state.node]:
            truth = w.attr(r, state.true)
            if w.attr(r, ov) != truth:
                ov = w.changed(ov, r, truth)
        return state if ov is state.perceived else replace(state, perceived=ov)

    def move_for_real(self, state: RouteState, action: Action) -> RouteState:
        """Executing a move in the world: the cost actually paid is the TRUE cost."""
        return self._moved(state, action, self.world.cost(action.road, state.true))


# ==========================================================================================
# 4. THE SIMULATION (receding horizon) AND THE DISRUPTION AGENT
# ==========================================================================================
def run_search(algo: str, game: Game, state: RouteState, cfg: Dict[str, Any], seed: int,
               deadline: Optional[float] = None) -> SearchResult:
    if algo == "minimax":
        return minimax(game, state, cfg["depth"], deadline)
    if algo == "alphabeta":
        return alphabeta(game, state, cfg["depth"], deadline)
    if algo == "mcts":
        return mcts(game, state, cfg["rollouts"], cfg["mcts_c"], cfg["rollout_depth"], seed, deadline)
    raise ValueError(f"unknown algorithm {algo!r}")


def disruption_agent(game: RoutingGame, state: RouteState, scenario: str, mode: str,
                     rng: random.Random, cfg: Dict[str, Any]) -> Action:
    """
    adversarial: one-ply greedy. For every legal disruption, price the path the Coordinator would
                 now plan (perceived) with the TRUE costs, and pick the one that hurts most. This
                 is why false information can win: the plan looks cheap but really is not.
    random     : a random legal disruption with probability p.
    In the false_info scenario the agent only uses false information.
    """
    options = game.min_actions(state, ordered=False)
    if scenario == "false_info":
        options = [a for a in options if a.kind in ("none", "false_info")]
    if len(options) <= 1:
        return NO_DISRUPTION
    if mode == "random":
        return rng.choice(options[1:]) if rng.random() < cfg["random_disrupt_p"] else NO_DISRUPTION
    world = game.world

    def harm(action: Action) -> float:
        after = game.apply(state, action)
        plan = game.remaining(state, after.perceived)
        return world.path_cost(plan.roads, after.true) if plan.cost < INF else cfg["dead_end_penalty"]

    baseline = harm(NO_DISRUPTION)
    best = max(options[1:], key=harm)
    return best if harm(best) - baseline >= cfg["disrupt_min_gain"] else NO_DISRUPTION


@dataclass
class Episode:
    algorithm: str
    scenario: str
    seed: int
    network: str
    start: int
    goal: int
    optimal_cost: float                       # cheapest undisturbed route (base costs)
    initial_plan: Tuple[int, ...]
    initial_plan_roads: Tuple[int, ...] = ()
    path: List[int] = field(default_factory=list)
    roads: List[int] = field(default_factory=list)
    true_cost: float = 0.0
    length_km: float = 0.0
    status: str = "running"
    reroutes: List[Dict[str, Any]] = field(default_factory=list)
    disruptions: List[Dict[str, Any]] = field(default_factory=list)
    frames: List[Dict[str, Any]] = field(default_factory=list)
    searches: List[Dict[str, Any]] = field(default_factory=list)   # one record per decision
    decisions: int = 0
    search_time: float = 0.0
    nodes_visited: int = 0
    nodes_pruned: int = 0
    max_depth: int = 0
    mcts_tree_sizes: List[int] = field(default_factory=list)
    mcts_tree_depths: List[int] = field(default_factory=list)
    mcts_rewards: List[float] = field(default_factory=list)
    final_true: Any = None                    # true overlay at the end (blocked roads etc.)

    def record(self, r: SearchResult) -> None:
        self.decisions += 1
        self.search_time += r.time_sec
        self.nodes_visited += r.nodes_visited
        self.nodes_pruned += r.nodes_pruned
        self.max_depth = max(self.max_depth, r.max_depth_reached)
        if r.n_simulations:
            self.mcts_tree_sizes.append(r.tree_size)
            self.mcts_tree_depths.append(r.max_tree_depth)
            self.mcts_rewards.append(r.avg_rollout_reward)
        self.searches.append({"nodes": r.nodes_visited, "pruned": r.nodes_pruned, "depth": r.max_depth_reached,
                              "ms": round(1000 * r.time_sec, 2), "value": round(r.value, 4),
                              "treeSize": r.tree_size, "treeDepth": r.max_tree_depth,
                              "avgReward": round(r.avg_rollout_reward, 3)})

    def summary(self) -> Dict[str, Any]:
        mean = lambda xs: sum(xs) / len(xs) if xs else 0.0      # noqa: E731
        return {
            "algorithm": self.algorithm, "scenario": self.scenario, "seed": self.seed, "status": self.status,
            "path_cost": round(self.true_cost, 3), "optimal_cost": round(self.optimal_cost, 3),
            "length_km": round(self.length_km, 3), "steps": len(self.roads), "reroutes": len(self.reroutes),
            "disruptions": len(self.disruptions),
            "disruption_types": ",".join(d["type"] for d in self.disruptions) or "-",
            "search_time_s": round(self.search_time, 3),
            "ms_per_decision": round(1000 * self.search_time / max(1, self.decisions), 2),
            "nodes_visited": self.nodes_visited, "nodes_pruned": self.nodes_pruned, "max_depth": self.max_depth,
            "mcts_avg_tree_size": round(mean(self.mcts_tree_sizes), 1),
            "mcts_max_tree_depth": max(self.mcts_tree_depths, default=0),
            "mcts_avg_rollout_reward": round(mean(self.mcts_rewards), 3),
        }


def run_episode(world: World, algo: str, scenario: str, cfg: Dict[str, Any], start: int, seed: int,
                mode: Optional[str] = None) -> Episode:
    """
    Each step: 1) the Coordinator searches and makes ONE move (paying the TRUE cost),
               2) the Disruption Agent may act,
               3) the truth about the new junction's roads is revealed; the best perceived path
                  is recomputed and a re-route is logged if it changed,
               4) repeat until the hospital, a dead end, the step limit or the timeout.
    """
    mode = mode or cfg["disruption_mode"]
    game = RoutingGame(world, cfg)
    rng = random.Random(seed)
    state = game.initial_state(start)
    plan = game.remaining(state)
    ep = Episode(algo, scenario, seed, world.net.name, start, world.goal, world.dist[start], plan.nodes,
                 plan.roads, path=[start])
    ep.frames.append(_frame(state, plan, None, None))
    t_begin = time.perf_counter()
    while not game.is_terminal(state):
        try:
            result = run_search(algo, game, state, cfg, seed * 1000 + state.step, t_begin + cfg["timeout_sec"])
        except SearchTimeout:
            ep.status = "timeout"
            break
        ep.record(result)
        state = game.move_for_real(state, result.best_action)
        ep.roads.append(result.best_action.road)
        ep.path.append(state.node)

        disruption = NO_DISRUPTION
        if state.node != world.goal:
            disruption = disruption_agent(game, state, scenario, mode, rng, cfg)
        state = game.apply(state, disruption)          # MIN's turn (no_disruption just passes it back)
        if disruption.kind != "none":
            ep.disruptions.append({"step": state.step, "type": disruption.kind, "road": disruption.road,
                                   "at_node": state.node})

        before = state.perceived
        state = game.reveal(state)
        new_plan = game.remaining(state)
        expected = plan.nodes[1:] if len(plan.nodes) > 1 and plan.nodes[1] == state.node else None
        reroute = None
        if state.node != world.goal and new_plan.nodes != expected:
            cause = ("disruption: " + disruption.kind if disruption.kind != "none"
                     else "revealed true state" if state.perceived is not before else "search look-ahead")
            reroute = {"step": state.step, "node": state.node, "cause": cause}
            ep.reroutes.append(reroute)
        plan = new_plan
        ep.frames.append(_frame(state, plan, disruption, reroute))

    if ep.status == "running":
        ep.status = ("reached" if state.node == world.goal else
                     "max_steps" if state.step >= cfg["max_steps"] else "dead_end")
    ep.true_cost = state.g
    ep.length_km = sum(world.net.length_km[r] for r in ep.roads)
    ep.final_true = state.true
    return ep


def _frame(state: RouteState, plan: Plan, disruption: Optional[Action], reroute) -> Dict[str, Any]:
    """Everything the animations (web UI and GIF) need about one step."""
    return {"step": state.step, "node": state.node, "path": list(state.path), "plan": list(plan.nodes),
            "plan_roads": list(plan.roads), "cost": state.g, "budget": state.budget,
            "disruption": None if disruption is None or disruption.kind == "none" else (disruption.kind, disruption.road),
            "reroute": reroute}


def state_on_route(game: RoutingGame, plan: Plan, pos: int) -> RouteState:
    """The state after driving the first `pos` roads of `plan` (no disruption yet)."""
    w = game.world
    pos = min(pos, len(plan.roads) - 1)
    state = game.initial_state(plan.nodes[0])
    path = tuple(plan.nodes[: pos + 1])
    state = replace(state, node=plan.nodes[pos], path=path, visited=frozenset(path), before=frozenset(path[:-1]),
                    g=w.path_cost(plan.roads[:pos], w.empty), step=pos)
    return game.reveal(state)


class RandomOrder(Game):
    """The same game with moves in a random order: shows how much Alpha-Beta owes to move ordering."""

    def __init__(self, game: RoutingGame, seed: int):
        self.game, self.seed = game, seed

    def current_player(self, s):
        return self.game.current_player(s)

    def get_actions(self, s):
        actions = list(self.game.get_actions(s))
        random.Random(hash((self.seed, s.node, s.step, s.budget, s.perceived.uid))).shuffle(actions)
        return actions

    def apply(self, s, a):
        return self.game.apply(s, a)

    def is_terminal(self, s):
        return self.game.is_terminal(s)

    def evaluate(self, s):
        return self.game.evaluate(s)

    def rollout_action(self, s, rng):
        return self.game.rollout_action(s, rng)

    def reward(self, s, root):
        return self.game.reward(s, root)


def pruning_study(world: World, start: int, depths: Sequence[int], cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Minimax vs Alpha-Beta (and Alpha-Beta with a random move order) on the SAME state for each
    depth. Alpha-Beta must return exactly Minimax's value and move: checked on every row.
    """
    game = RoutingGame(world, cfg)
    state = game.initial_state(start)
    rows = []
    for d in depths:
        world.clear_cache()                   # fair timing: nobody profits from another run's cache
        mm = minimax(game, state, d)
        world.clear_cache()
        ab = alphabeta(game, state, d)
        world.clear_cache()
        rnd = alphabeta(RandomOrder(game, cfg["seed"]), state, d)
        rows.append({"depth": d, "minimax_visited": mm.nodes_visited, "minimax_time_s": mm.time_sec,
                     "alphabeta_visited": ab.nodes_visited, "alphabeta_pruned": ab.nodes_pruned,
                     "alphabeta_time_s": ab.time_sec, "nodes_saved": mm.nodes_visited - ab.nodes_visited,
                     "random_order_visited": rnd.nodes_visited, "random_order_pruned": rnd.nodes_pruned,
                     "random_order_time_s": rnd.time_sec, "minimax_value": round(mm.value, 6),
                     "alphabeta_value": round(ab.value, 6), "best_action": str(mm.best_action),
                     "same_value_and_action": mm.value == ab.value == rnd.value and mm.best_action == ab.best_action})
    return rows


# ==========================================================================================
# THE WEB API SIDE: one shared service object used by backend/main.py
# ==========================================================================================
class AdversarialService:
    """
    Holds the Lab 3 network (built from the Lab 2 graph), the base attributes, and a small cache
    of Worlds (one per scenario + goal + Lab 2 road incidents). Requests run one at a time.
    """

    def __init__(self, graph, cfg: Dict[str, Any] = CONFIG):
        self.graph, self.cfg = graph, cfg
        self.net = network_from_road_graph(graph)
        self.component = set(largest_component(self.net))
        load_hospitals(self.net)
        self.base = generate_attributes(self.net, cfg["seed"])
        self._attrs: "OrderedDict[tuple, EdgeAttributes]" = OrderedDict()
        self._worlds: "OrderedDict[tuple, World]" = OrderedDict()
        self.lock = threading.Lock()

    # ---------- helpers ----------
    def node_at(self, lat: float, lng: float) -> int:
        """Snap a clicked point to the nearer end of the nearest road (like Lab 2's click snapping)."""
        hit = self.graph.snap(lat, lng)
        if hit is None:
            raise ValueError("That point is too far from any road.")
        e = self.graph.edges[hit["edgeId"]]
        node = e["u"] if hit["fraction"] < 0.5 else e["v"]
        if node not in self.component:
            raise ValueError("That road is not connected to the main network.")
        return node

    def _incidents_key(self, changed: Iterable[str]) -> tuple:
        edges = self.graph.edges
        return tuple(sorted((eid, edges[eid]["isClosed"], edges[eid]["isProtestBlocked"], edges[eid]["isWaterlogged"],
                             edges[eid]["jamMultiplier"], edges[eid]["isConstruction"], edges[eid]["crimeRisk"])
                            for eid in changed))

    def attributes(self, scenario: str, changed: Iterable[str]) -> EdgeAttributes:
        changed = list(changed)
        key = (scenario, self._incidents_key(changed))
        attrs = self._attrs.get(key)
        if attrs is None:
            attrs = scenario_attributes(self.net, self.base, scenario, self.cfg["seed"])
            if changed:
                attrs = apply_lab2_road_incidents(attrs, self.graph.edges, changed)
            self._attrs[key] = attrs
            while len(self._attrs) > 8:
                self._attrs.popitem(last=False)
        return attrs

    def world(self, scenario: str, goal: int, changed: Iterable[str]) -> World:
        changed = list(changed)
        key = (scenario, goal, self._incidents_key(changed))
        w = self._worlds.get(key)
        if w is None:
            w = World(self.net, self.attributes(scenario, changed), goal, self.cfg)
            self._worlds[key] = w
            while len(self._worlds) > 6:
                self._worlds.popitem(last=False)
        self._worlds.move_to_end(key)
        return w

    def _options(self, opts: Dict[str, Any]) -> Dict[str, Any]:
        cfg = dict(self.cfg)
        if opts.get("depth") is not None:
            cfg["depth"] = max(1, min(6, int(opts["depth"])))
        if opts.get("rollouts") is not None:
            cfg["rollouts"] = max(10, min(500, int(opts["rollouts"])))
        if opts.get("disruption") in ("adversarial", "random"):
            cfg["disruption_mode"] = opts["disruption"]
        if opts.get("budget") is not None:
            cfg["budget"] = max(0, min(6, int(opts["budget"])))
        cfg["timeout_sec"] = 30
        return cfg

    def _endpoints(self, start, goal, scenario: str, changed) -> Tuple[int, int, World]:
        s, g = self.node_at(*start), self.node_at(*goal)
        if s == g:
            raise ValueError("Start and destination are the same junction.")
        w = self.world(scenario, g, changed)
        if w.dist[s] == INF:
            raise ValueError("No route: the destination cannot be reached from the start (blocked roads?).")
        return s, g, w

    # ---------- endpoints ----------
    def run(self, start, goal, algorithm: str, scenario: str, seed: int, changed, opts) -> Dict[str, Any]:
        if algorithm not in ALGORITHMS or scenario not in SCENARIOS:
            raise ValueError("Unknown algorithm or scenario.")
        cfg = self._options(opts)
        with self.lock:
            s, _, w = self._endpoints(start, goal, scenario, changed)
            w.clear_cache()
            ep = run_episode(w, algorithm, scenario, cfg, s, seed)
        return episode_json(ep, self.net, cfg)

    def compare(self, start, goal, seed: int, changed, opts) -> Dict[str, Any]:
        cfg = self._options(opts)
        rows = []
        with self.lock:
            for sc in SCENARIOS:
                s, _, w = self._endpoints(start, goal, sc, changed)
                for algo in ALGORITHMS:
                    w.clear_cache()
                    rows.append(run_episode(w, algo, sc, cfg, s, seed).summary())
        return {"rows": rows, "depth": cfg["depth"], "rollouts": cfg["rollouts"], "seed": seed}

    def pruning(self, start, goal, scenario: str, depths: Sequence[int], changed) -> Dict[str, Any]:
        depths = [d for d in depths if 1 <= d <= 7] or self.cfg["pruning_depths"]
        with self.lock:
            s, _, w = self._endpoints(start, goal, scenario, changed)
            rows = pruning_study(w, s, depths, self.cfg)
        return {"rows": rows, "allEqual": all(r["same_value_and_action"] for r in rows)}

    def attributes_in_bbox(self, scenario: str, bbox: Tuple[float, float, float, float], changed,
                           limit: int = 5000) -> Dict[str, Any]:
        attrs = self.attributes(scenario, changed)
        edge_ids, truncated = self.graph.edges_in_bbox(*bbox, limit=limit)
        roads = []
        for eid in edge_ids:
            r = int(eid[1:])
            roads.append([self.net.geometry[r], round(attrs.congestion[r], 2), round(attrs.waterlogging[r], 2),
                          round(attrs.safety[r], 2), attrs.blocked[r]])
        return {"roads": roads, "truncated": truncated}

    def nearest_hospital(self, lat: float, lng: float) -> Dict[str, Any]:
        node = self.node_at(lat, lng)
        name, h = min(self.net.hospitals, key=lambda nh: haversine_km(self.net.lat[node], self.net.lon[node],
                                                                       self.net.lat[nh[1]], self.net.lon[nh[1]]))
        return {"name": name, "lat": self.net.lat[h], "lng": self.net.lon[h]}


def _round(pts: List[List[float]]) -> List[List[float]]:
    return [[round(a, 6), round(b, 6)] for a, b in pts]


def episode_json(ep: Episode, net: RoadNetwork, cfg: Dict[str, Any]) -> Dict[str, Any]:
    """An episode for the browser: every step with the road it drove, the current plan and events."""
    frames = []
    for i, f in enumerate(ep.frames):
        prev = ep.frames[i - 1]["node"] if i else f["node"]
        move = _round(net.curve(prev, [ep.roads[i - 1]])) if i else []
        d = None
        if f["disruption"]:
            kind, road = f["disruption"]
            d = {"type": kind, "road": road, "roadName": net.road_name[road], "coords": _round(net.geometry[road])}
        frames.append({"step": f["step"], "node": f["node"], "lat": net.lat[f["node"]], "lng": net.lon[f["node"]],
                       "cost": round(f["cost"], 4), "budget": f["budget"], "move": move,
                       "plan": _round(net.curve(f["node"], f["plan_roads"])), "disruption": d,
                       "reroute": f["reroute"], "search": ep.searches[i - 1] if i else None})
    summary = ep.summary()
    summary["costFormula"] = (f"length_km × (1 + {cfg['alpha']}·congestion + {cfg['beta']}·waterlogging + "
                              f"{cfg['gamma']}·damage + {cfg['delta']}·(1 − safety)) "
                              f"[+ {cfg['safety_hard_penalty']}×length if safety < {cfg['safety_threshold']}]")
    return {"summary": summary, "frames": frames, "initialPlan": _round(net.curve(ep.start, ep.initial_plan_roads)),
            "settings": {"depth": cfg["depth"], "rollouts": cfg["rollouts"], "budget": cfg["budget"],
                         "disruption": cfg["disruption_mode"], "cooldown": cfg["disruption_cooldown"]}}
