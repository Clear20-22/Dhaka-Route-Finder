"""
EMERGENCY DISPATCH (PYTHON BACKEND)

Fire stations, hospitals (ambulances) and police stations sit at real places in Dhaka.
When something happens (fire, medical emergency, robbery, road accident) the dispatcher decides
WHICH station sends HOW MANY units to WHICH incident, so that help arrives as fast as possible -
also when several incidents happen at the same time and the units are not enough for everyone.

It works in three steps:

1. WHAT IS NEEDED  - a rule table: incident type + severity -> units of each service.
   Example: a big fire needs 3 fire units, 2 ambulances and 2 police units.

2. HOW FAR IS EVERY STATION  - one Uniform Cost Search (Dijkstra) per incident and service,
   started AT THE INCIDENT and spreading outwards over the road graph. It stops as soon as
   it has passed enough stations. (One search from the incident replaces hundreds of searches,
   one from every station. Roads are two-way, so the travel time is the same in both directions.)
   Each service has its own vehicle (fire truck, ambulance, police car) with its own speed,
   and live road conditions (jams, floods, blocked roads) change the result.

3. WHO GOES WHERE  - an assignment problem, solved separately for each service:
     greedy  : incidents in priority order, each one takes its nearest free units.
     optimal : minimum-cost flow - the plan with the smallest total of
               (incident priority x arrival time) over all units. Never worse than greedy.
   If there are not enough units, the low-priority incidents are the ones left waiting.
"""

import heapq
import json
import os
import time
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

from backend.algorithms import SearchRecorder, trace_lines
from backend.graph_data import RoadGraph
from backend.route_geometry import START_ID, SearchGraph, build_route_coordinates

INF = float("inf")
FACILITY_FILE = os.path.join(os.path.dirname(__file__), "data", "dhaka_facilities.json")

SERVICES = ("fire", "ambulance", "police")
VEHICLE_OF = {"fire": "fire_truck", "ambulance": "ambulance", "police": "police"}
SERVICE_LABELS = {"fire": "Fire unit", "ambulance": "Ambulance", "police": "Police unit"}
DEFAULT_UNITS = {"fire": 3, "ambulance": 2, "police": 3}

# Rule table. needs[service] = units for severity (low, medium, high).
# weight = how much one minute of waiting "costs" at this kind of incident (x severity).
INCIDENT_TYPES: Dict[str, Dict[str, Any]] = {
    "fire": {"label": "Fire", "weight": 3,
             "needs": {"fire": (1, 2, 3), "ambulance": (1, 1, 2), "police": (1, 1, 2)}},
    "medical": {"label": "Medical emergency", "weight": 3,
                "needs": {"ambulance": (1, 1, 2)}},
    "accident": {"label": "Road accident", "weight": 2,
                 "needs": {"ambulance": (1, 1, 2), "police": (1, 1, 1), "fire": (0, 0, 1)}},
    "crime": {"label": "Robbery / mugging", "weight": 1,
              "needs": {"police": (1, 2, 3), "ambulance": (0, 0, 1)}},
}

# Cost of leaving one needed unit unsent, in minutes (x incident priority). Much larger than any
# real trip, so the optimal plan sends every unit it can and lets low-priority incidents wait.
UNMET_PENALTY_MIN = 10000.0
MAX_TRACE_PER_INCIDENT = 4000


def needs_of(incident_type: str, severity: int) -> Dict[str, int]:
    rule = INCIDENT_TYPES[incident_type]["needs"]
    return {svc: rule[svc][severity - 1] for svc in SERVICES if svc in rule and rule[svc][severity - 1] > 0}


def priority_of(incident_type: str, severity: int) -> int:
    return INCIDENT_TYPES[incident_type]["weight"] * severity


# ==========================================
# STATIONS
# ==========================================
class StationRegistry:
    """Emergency stations (from OpenStreetMap + the ones the user adds), each tied to a road node."""

    def __init__(self, graph: RoadGraph, path: str = FACILITY_FILE):
        self.graph = graph
        self.path = path
        self.meta: Dict[str, Any] = {}
        self.stations: Dict[str, Dict[str, Any]] = {}
        self._next_custom = 1
        self.reset()

    def reset(self):
        """Back to the stations of the data file, with their default number of units."""
        self.stations = {}
        self._next_custom = 1
        if not os.path.exists(self.path):
            return
        with open(self.path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.meta = data.get("meta", {})
        for i, s in enumerate(data.get("stations", [])):
            self._add(f"s{i}", s["service"], s["name"], s["lat"], s["lng"], s.get("units"), custom=False)

    def _add(self, station_id: str, service: str, name: str, lat: float, lng: float,
             units: Optional[int], custom: bool) -> Optional[Dict[str, Any]]:
        # A station is a building beside a road: it uses the nearer end of the nearest road
        snap = self.graph.snap(lat, lng, max_km=1.5)
        if snap is None or service not in SERVICES:
            return None
        edge = self.graph.edges[snap["edgeId"]]
        station = {
            "id": station_id,
            "service": service,
            "name": name,
            "lat": lat,
            "lng": lng,
            "units": DEFAULT_UNITS[service] if units is None else max(0, int(units)),
            "node": edge["u"] if snap["fraction"] < 0.5 else edge["v"],
            "custom": custom,
        }
        self.stations[station_id] = station
        return station

    def add_custom(self, service: str, name: str, lat: float, lng: float, units: Optional[int]):
        station_id = f"c{self._next_custom}"
        self._next_custom += 1
        return self._add(station_id, service, name or f"My {SERVICE_LABELS[service].lower()} station",
                         lat, lng, units, custom=True)

    def public(self, station: Dict[str, Any]) -> Dict[str, Any]:
        return {k: station[k] for k in ("id", "service", "name", "lat", "lng", "units", "custom")}

    def public_list(self) -> List[Dict[str, Any]]:
        return [self.public(s) for s in self.stations.values()]


# ==========================================
# STEP 2: UNIFORM COST SEARCH FROM THE INCIDENT TO THE STATIONS
# ==========================================
def search_stations(g: SearchGraph, cost_of, source, stations_at: Dict[Any, List[Dict[str, Any]]],
                    units_wanted: int, rec: Optional[SearchRecorder] = None):
    """
    Dijkstra / UCS from `source` (the incident). stations_at: road node -> stations standing there.
    Stops once the stations it has passed hold at least `units_wanted` units: a farther station
    can never be part of the best plan, because nearer units are enough for every incident.

    Returns (eta: station id -> minutes, parent links, number of expanded nodes).
    """
    pq: List[Tuple[float, int, Any]] = [(0.0, 0, source)]
    counter = 0
    dist = {source: 0.0}
    parent: Dict[Any, Optional[Tuple[Any, str]]] = {source: None}
    done = set()
    eta: Dict[str, float] = {}
    units_found = 0

    while pq:
        d, _, current = heapq.heappop(pq)
        if current in done:
            continue
        done.add(current)
        if rec is not None:
            rec.visit(current, parent[current], value=d)

        for station in stations_at.get(current, ()):
            eta[station["id"]] = d
            units_found += station["units"]
        if units_found >= units_wanted:
            break

        for nxt, edge_id in g.neighbors(current):
            if nxt in done:
                continue
            c = cost_of(edge_id)
            if c == INF:
                continue
            nd = d + c
            if nd < dist.get(nxt, INF):
                dist[nxt] = nd
                parent[nxt] = (current, edge_id)
                counter += 1
                heapq.heappush(pq, (nd, counter, nxt))

    return eta, parent, len(done)


# ==========================================
# STEP 3: WHO GOES WHERE
# ==========================================
def assign_greedy(caps: List[int], demands: List[int], weights: List[float],
                  cost: List[Dict[int, float]]) -> List[Dict[int, int]]:
    """
    Incidents in priority order (highest first); each takes its nearest units that are still free.
    caps[s] = units at station s, demands[i] = units incident i needs,
    cost[i] = {station index: minutes} for the stations that can reach incident i.
    Returns flow[i] = {station index: units sent}.
    """
    free = list(caps)
    flow: List[Dict[int, int]] = [{} for _ in demands]
    for i in sorted(range(len(demands)), key=lambda k: (-weights[k], k)):
        need = demands[i]
        for s in sorted(cost[i], key=lambda k: (cost[i][k], k)):
            if need == 0:
                break
            take = min(need, free[s])
            if take > 0:
                flow[i][s] = take
                free[s] -= take
                need -= take
    return flow


def assign_optimal(caps: List[int], demands: List[int], weights: List[float],
                   cost: List[Dict[int, float]]) -> List[Dict[int, int]]:
    """
    Minimum-cost flow (successive shortest augmenting paths).

        SOURCE --(units at the station)--> station --(priority x minutes)--> incident --(need)--> SINK

    plus one "nobody comes" station that can serve every incident at a huge cost, so the flow
    always exists and an unserved need costs priority x UNMET_PENALTY_MIN.
    Each round sends units along the cheapest path in the residual graph (Bellman-Ford / SPFA,
    because undoing an earlier choice is an edge with a negative cost). When every need is
    covered, the total of priority x minutes is the smallest possible.
    """
    n_st, n_inc = len(caps), len(demands)
    dummy = n_st                      # the "nobody comes" station
    source, sink = n_st + 1 + n_inc, n_st + 2 + n_inc
    n_nodes = sink + 1
    inc_node = lambda i: n_st + 1 + i

    # Edge list; edge k and its reverse edge k^1 are stored next to each other
    to: List[int] = []
    cap: List[int] = []
    cst: List[float] = []
    adj: List[List[int]] = [[] for _ in range(n_nodes)]

    def add_edge(u: int, v: int, capacity: int, c: float):
        adj[u].append(len(to)); to.append(v); cap.append(capacity); cst.append(c)
        adj[v].append(len(to)); to.append(u); cap.append(0); cst.append(-c)

    total_demand = sum(demands)
    for s in range(n_st):
        if caps[s] > 0:
            add_edge(source, s, caps[s], 0.0)
    add_edge(source, dummy, total_demand, 0.0)
    pair_edge: Dict[Tuple[int, int], int] = {}
    for i in range(n_inc):
        if demands[i] <= 0:
            continue
        add_edge(inc_node(i), sink, demands[i], 0.0)
        for s, minutes in cost[i].items():
            if caps[s] > 0:
                pair_edge[(i, s)] = len(to)
                add_edge(s, inc_node(i), demands[i], weights[i] * minutes)
        add_edge(dummy, inc_node(i), demands[i], weights[i] * UNMET_PENALTY_MIN)

    sent = 0
    while sent < total_demand:
        dist = [INF] * n_nodes
        via = [-1] * n_nodes          # edge used to reach each node
        in_queue = [False] * n_nodes
        dist[source] = 0.0
        queue = deque([source])
        while queue:
            u = queue.popleft()
            in_queue[u] = False
            for k in adj[u]:
                if cap[k] > 0 and dist[u] + cst[k] < dist[to[k]] - 1e-9:
                    dist[to[k]] = dist[u] + cst[k]
                    via[to[k]] = k
                    if not in_queue[to[k]]:
                        in_queue[to[k]] = True
                        queue.append(to[k])
        if dist[sink] == INF:
            break
        # Units that fit along the whole path
        push, v = total_demand - sent, sink
        while v != source:
            push = min(push, cap[via[v]])
            v = to[via[v] ^ 1]
        v = sink
        while v != source:
            cap[via[v]] -= push
            cap[via[v] ^ 1] += push
            v = to[via[v] ^ 1]
        sent += push

    flow: List[Dict[int, int]] = [{} for _ in demands]
    for (i, s), k in pair_edge.items():
        units = cap[k ^ 1]            # what flowed station -> incident
        if units > 0:
            flow[i][s] = units
    return flow


ASSIGNERS = {"greedy": assign_greedy, "optimal": assign_optimal}


def _totals(flows: Dict[str, List[Dict[int, int]]], problems: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    weighted, plain, worst, sent, unmet, unmet_weighted = 0.0, 0.0, 0.0, 0, 0, 0.0
    for svc, flow in flows.items():
        pr = problems[svc]
        for i, row in enumerate(flow):
            got = 0
            for s, units in row.items():
                minutes = pr["cost"][i][s]
                weighted += pr["weights"][i] * minutes * units
                plain += minutes * units
                worst = max(worst, minutes)
                got += units
            sent += got
            unmet += pr["demands"][i] - got
            unmet_weighted += pr["weights"][i] * (pr["demands"][i] - got)
    return {
        "weightedMin": round(weighted, 2),         # sum of priority x arrival minutes (the objective)
        "averageEtaMin": round(plain / sent, 2) if sent else 0.0,
        "worstEtaMin": round(worst, 2),
        "unitsSent": sent,
        "unitsMissing": unmet,
        "missingPriority": unmet_weighted,          # priority of the needs nobody could cover
    }


def better_plan(a: Dict[str, Any], b: Dict[str, Any]) -> int:
    """-1 if totals a are better than b, 1 if worse, 0 if equal. Covering needs comes first."""
    ka = (a["missingPriority"], a["weightedMin"])
    kb = (b["missingPriority"], b["weightedMin"])
    if abs(ka[0] - kb[0]) > 1e-9:
        return -1 if ka[0] < kb[0] else 1
    if abs(ka[1] - kb[1]) > 0.005:
        return -1 if ka[1] < kb[1] else 1
    return 0


# ==========================================
# THE DISPATCHER
# ==========================================
def plan_dispatch(graph: RoadGraph, cost_engine, registry: StationRegistry,
                  incidents: List[Dict[str, Any]], strategy: str = "optimal",
                  with_trace: bool = True) -> Dict[str, Any]:
    """
    incidents: [{id, lat, lng, type, severity(1..3)}]  - all incidents that are active right now.
    Returns the chosen plan (who goes where, with routes and arrival times) and the totals of
    BOTH strategies, so they can be compared.
    """
    t0 = time.perf_counter()
    strategy = strategy if strategy in ASSIGNERS else "optimal"

    # ---- Step 1: what each incident needs ----
    prepared: List[Dict[str, Any]] = []
    for inc in incidents:
        snap = graph.snap(inc["lat"], inc["lng"])
        needs = needs_of(inc["type"], inc["severity"])
        item = {
            "id": inc["id"], "type": inc["type"], "severity": inc["severity"],
            "label": INCIDENT_TYPES[inc["type"]]["label"],
            "priority": priority_of(inc["type"], inc["severity"]),
            "needs": needs, "snap": snap,
        }
        if snap is not None:
            g = SearchGraph(graph)
            item["g"] = g
            item["source"] = g.attach(snap, START_ID, "Incident")
            item["lat"], item["lng"] = snap["lat"], snap["lng"]
            item["roadName"] = graph.edges[snap["edgeId"]]["roadName"]
        else:
            item["lat"], item["lng"], item["roadName"] = inc["lat"], inc["lng"], "No road nearby"
        prepared.append(item)

    saved_mode, saved_vehicle = cost_engine.cost_mode, cost_engine.vehicle_type
    problems: Dict[str, Dict[str, Any]] = {}
    expanded_total = 0
    try:
        cost_engine.set_mode("fastest")
        for svc in SERVICES:
            stations = [s for s in registry.stations.values() if s["service"] == svc and s["units"] > 0]
            index_of = {s["id"]: k for k, s in enumerate(stations)}
            stations_at: Dict[Any, List[Dict[str, Any]]] = {}
            for s in stations:
                stations_at.setdefault(s["node"], []).append(s)
            demands = [item["needs"].get(svc, 0) if item["snap"] is not None else 0 for item in prepared]
            units_wanted = sum(demands)
            cost: List[Dict[int, float]] = [{} for _ in prepared]
            parents: List[Optional[Dict[Any, Any]]] = [None] * len(prepared)

            # ---- Step 2: one search per incident, with this service's vehicle ----
            cost_engine.set_vehicle_type(VEHICLE_OF[svc])
            edge_cost: Dict[str, float] = {}   # real roads cost the same for every incident

            for i, item in enumerate(prepared):
                if demands[i] == 0:
                    continue
                g = item["g"]

                def cost_of(edge_id: str, g=g) -> float:
                    c = edge_cost.get(edge_id)
                    if c is None:
                        edge = g.edge(edge_id)
                        c = cost_engine.calculate_edge_cost(edge)
                        if not edge.get("isVirtual"):
                            edge_cost[edge_id] = c
                    return c

                rec = SearchRecorder(max_trace=MAX_TRACE_PER_INCIDENT) if with_trace else None
                eta, parent, expanded = search_stations(g, cost_of, item["source"], stations_at, units_wanted, rec)
                expanded_total += expanded
                cost[i] = {index_of[sid]: minutes for sid, minutes in eta.items()}
                parents[i] = parent
                # Animation: keep the widest of this incident's searches
                if rec is not None and expanded > item.get("traceSize", 0):
                    item["traceSize"] = expanded
                    item["trace"] = trace_lines(g, rec)
                    item["traceService"] = svc

            problems[svc] = {
                "stations": stations, "caps": [s["units"] for s in stations], "demands": demands,
                "weights": [float(item["priority"]) for item in prepared], "cost": cost, "parents": parents,
            }
    finally:
        cost_engine.cost_mode, cost_engine.vehicle_type = saved_mode, saved_vehicle

    # ---- Step 3: who goes where (both strategies, so they can be compared) ----
    flows = {name: {svc: fn(pr["caps"], pr["demands"], pr["weights"], pr["cost"])
                    for svc, pr in problems.items()}
             for name, fn in ASSIGNERS.items()}
    totals = {name: _totals(flows[name], problems) for name in ASSIGNERS}
    # The optimal plan minimises priority x minutes for the needs it covers. Greedy can only tie.
    if better_plan(totals["greedy"], totals["optimal"]) < 0:
        flows["optimal"], totals["optimal"] = flows["greedy"], totals["greedy"]

    # ---- Build the answer for the chosen strategy ----
    chosen = flows[strategy]
    station_use: Dict[str, int] = {}
    out_incidents: List[Dict[str, Any]] = []
    for i, item in enumerate(prepared):
        assignments: List[Dict[str, Any]] = []
        missing: Dict[str, int] = {}
        for svc in SERVICES:
            need = item["needs"].get(svc, 0)
            if need == 0:
                continue
            pr = problems[svc]
            got = 0
            for s, units in chosen[svc][i].items():
                station = pr["stations"][s]
                # Parent links lead from the station back to the incident = the driving direction reversed
                nodes, edges = [station["node"]], []
                link = pr["parents"][i].get(station["node"])
                while link is not None:
                    nodes.append(link[0])
                    edges.append(link[1])
                    link = pr["parents"][i].get(link[0])
                g = item["g"]
                assignments.append({
                    "service": svc,
                    "stationId": station["id"],
                    "stationName": station["name"],
                    "units": units,
                    "etaMin": round(pr["cost"][i][s], 2),
                    "distanceKm": round(sum(g.edge(e)["baseDistance"] for e in edges), 2),
                    "route": [[round(c[0], 6), round(c[1], 6)] for c in build_route_coordinates(g, nodes, edges)],
                })
                station_use[station["id"]] = station_use.get(station["id"], 0) + units
                got += units
            if got < need:
                missing[svc] = need - got
        assignments.sort(key=lambda a: a["etaMin"])
        out = {
            "id": item["id"], "type": item["type"], "label": item["label"], "severity": item["severity"],
            "priority": item["priority"], "lat": item["lat"], "lng": item["lng"], "roadName": item["roadName"],
            "needs": item["needs"], "assignments": assignments, "missing": missing,
            "firstArrivalMin": assignments[0]["etaMin"] if assignments else None,
            "allArrivedMin": assignments[-1]["etaMin"] if assignments else None,
        }
        if with_trace and item.get("trace"):
            out["trace"] = item["trace"]
            out["traceService"] = item["traceService"]
        out_incidents.append(out)

    return {
        "strategy": strategy,
        "incidents": out_incidents,
        "totals": totals[strategy],
        "comparison": totals,
        "stationUse": station_use,
        "nodesExpanded": expanded_total,
        "computeMs": round((time.perf_counter() - t0) * 1000.0, 1),
    }
