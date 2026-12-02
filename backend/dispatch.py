"""
EMERGENCY DISPATCH (PYTHON BACKEND)

Fire stations, hospitals (ambulances) and police stations sit at real places in Dhaka.
When something happens (fire, medical emergency, robbery, road accident) the dispatcher decides
WHICH station sends HOW MANY units to WHICH incident, so that help arrives as fast as possible -
also when several incidents happen at the same time and the units are not enough for everyone.

It works in three steps:

1. WHAT IS NEEDED  - a rule table: incident type + severity -> units of each service.
   Example: a big fire needs 3 fire units, 2 ambulances and 2 police units.
   The table is only the default: the user can choose which services to send, and how many.

2. HOW FAR IS EVERY STATION  - one Uniform Cost Search (Dijkstra) per incident and service,
   started AT THE INCIDENT and spreading outwards over the road graph. It stops as soon as
   it has passed enough stations. (One search from the incident replaces hundreds of searches,
   one from every station. Roads are two-way, so the travel time is the same in both directions.)
   Each service has its own vehicle (fire truck, ambulance, police car) with its own speed,
   and live road conditions (jams, floods, blocked roads) change the result.
   When there are FEWER free units than open needs, every incident needs its distance to every
   free station; if there are fewer free stations than incidents, the same UCS then runs from
   each station instead (until it has reached every incident): same answer, fewer searches.

3. WHO GOES WHERE  - an assignment problem, solved separately for each service:
     greedy  : incidents in priority order, each one takes its nearest free units.
     optimal : minimum-cost flow - the plan with the smallest total of
               (incident priority x arrival time) over all units. Never worse than greedy.
     CSP     : the same problem as a constraint satisfaction problem, with four solvers:
               csp_plain     - plain backtracking (the baseline)
               csp           - backtracking + MRV + degree + LCV + forward checking + branch & bound
               csp_mac       - the same with MAC (AC-3 after every assignment) instead of FC
               min_conflicts - local search
               The backtracking ones find the same optimum on normal cases; their search is
               exponential, so it has a node/time limit. Min-conflicts is fast but proves nothing.
   If there are not enough units, the low-priority incidents are the ones left waiting.

Units that were already SENT are locked: they stay with their incident until it is resolved.
Every plan only decides about the needs that are still open (new incidents, and incidents that
are waiting for units), using the units that are still free. So a new incident never takes a
unit away from an older one; a waiting incident gets a unit as soon as one becomes free.
"""

import heapq
import json
import os
import random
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


MAX_UNITS_PER_NEED = 10    # the most units of one service a single incident can ask for


def needs_of(incident_type: str, severity: int) -> Dict[str, int]:
    rule = INCIDENT_TYPES[incident_type]["needs"]
    return {svc: rule[svc][severity - 1] for svc in SERVICES if svc in rule and rule[svc][severity - 1] > 0}


def needs_for(inc: Dict[str, Any]) -> Dict[str, int]:
    """The services the user chose for this incident (e.g. only an ambulance), else the rule table."""
    chosen = inc.get("needs")
    if chosen is None:
        return needs_of(inc["type"], inc["severity"])
    return {svc: int(chosen[svc]) for svc in SERVICES if int(chosen.get(svc) or 0) > 0}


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
def search_stations(g: SearchGraph, cost_of, source, stations_at: Dict[Any, List[Tuple[str, int]]],
                    units_wanted: int, rec: Optional[SearchRecorder] = None):
    """
    Dijkstra / UCS from `source` (the incident).
    stations_at: road node -> [(station id, free units)] for the stations standing there.
    Stops once the stations it has passed hold at least `units_wanted` free units: a farther
    station can never be part of the best plan, because nearer free units are enough.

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

        for station_id, free in stations_at.get(current, ()):
            eta[station_id] = d
            units_found += free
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


# ==========================================
# STEP 3 (CSP): THE SAME ASSIGNMENT AS A CONSTRAINT SATISFACTION PROBLEM
# ==========================================
#
# The assignment as a CSP - with an objective, so really a Constraint OPTIMISATION Problem.
#
#     Variables   : one per needed unit: X(i, k) = "unit k of incident i"
#     Domains     : the stations of this service that the UCS reached from incident i,
#                   plus NONE = nobody comes, the incident waits (costs priority x UNMET_PENALTY_MIN)
#     Constraints : capacity - station s is the value of at most caps[s] variables
#                              (one n-ary constraint per station)
#                   symmetry - the units of one incident are interchangeable, so rank(unit k+1)
#                              >= rank(unit k), rank = NONE first, then the station number
#                              (one order per plan, not k!; a binary constraint between every two
#                              units of one incident). NONE first means: once a unit of an incident
#                              takes a station, its later units must take stations too - which
#                              gives forward checking and AC-3 real dead ends to find.
#     Objective   : the smallest sum of priority x arrival minutes - the same as min-cost flow
#
# Four solvers, from the simplest to the strongest, so they can be compared:
#
#   csp_plain     : plain (chronological) backtracking - fixed variable order, values in station
#                   order, every value only checked against the variables assigned so far,
#                   no inference, no bound. Every complete plan is visited: the baseline.
#   csp           : backtracking + MRV + degree heuristic + LCV + forward checking + branch & bound
#   csp_mac       : the same, but MAC (Maintaining Arc Consistency): after every assignment AC-3
#                   runs over all the constraints, not only the ones of the variable just assigned
#   min_conflicts : local search - start from a complete (conflicting) plan and keep moving one
#                   conflicted unit to the value with the fewest conflicts. Fast, but no proof.
#
# Every backtracking solver keeps the best plan found; branch & bound starts from the greedy plan,
# so those solvers are never worse than greedy. The backtracking search space grows exponentially,
# so it stops after CSP_NODE_LIMIT values or CSP_TIME_LIMIT_S; then complete = False and the best
# plan so far is used (min-cost flow solves the same problem in polynomial time).

CSP_NODE_LIMIT = 50000       # values tried (per service) before the search stops proving
CSP_TIME_LIMIT_S = 0.3       # and the same as a time limit
MINCONF_MAX_STEPS = 20000    # min-conflicts: moves before it stops
MINCONF_MAX_RESTARTS = 1000   # min-conflicts: random restarts after a conflict-free plan is found
MINCONF_WALK_P = 0.1         # min-conflicts: chance of a random move instead of the best one
MINCONF_SEED = 0             # min-conflicts is random; a fixed seed gives the same plan every time


class AssignmentCsp:
    """The variables, domains and constraints of one service's assignment problem."""

    def __init__(self, caps: List[int], demands: List[int], weights: List[float],
                 cost: List[Dict[int, float]]):
        self.caps, self.demands, self.weights, self.cost = caps, demands, weights, cost
        self.NONE = len(caps)                 # the value "nobody comes" (largest station number)
        self.var_inc: List[int] = []          # variable -> its incident
        self.var_slot: List[int] = []         # variable -> its unit number k inside the incident
        self.inc_vars: List[List[int]] = [[] for _ in demands]
        for i, d in enumerate(demands):
            for k in range(max(0, d)):
                self.inc_vars[i].append(len(self.var_inc))
                self.var_inc.append(i)
                self.var_slot.append(k)
        self.n = len(self.var_inc)
        # Every incident's values, cheapest first (NONE last: no real trip takes 10000 minutes)
        self.order: List[List[int]] = []
        for i in range(len(demands)):
            vals = sorted((s for s in cost[i] if caps[s] > 0), key=lambda s: (cost[i][s], s))
            self.order.append(vals + [self.NONE])
        # station -> the variables that may take it (the scope of its capacity constraint)
        self.station_vars: List[List[int]] = [[] for _ in range(len(caps))]
        for v in range(self.n):
            for s in self.order[self.var_inc[v]][:-1]:
                self.station_vars[s].append(v)

    def rank(self, s: int) -> int:
        """Order used by the symmetry constraint: NONE first, then the stations by number."""
        return -1 if s == self.NONE else s

    def value_cost(self, v: int, s: int) -> float:
        i = self.var_inc[v]
        return self.weights[i] * (UNMET_PENALTY_MIN if s == self.NONE else self.cost[i][s])

    def plan_cost(self, assign: List[int]) -> float:
        return sum(self.value_cost(v, s) for v, s in enumerate(assign))

    def flow_cost(self, flow: List[Dict[int, int]]) -> float:
        w, total = self.weights, 0.0
        for i, row in enumerate(flow):
            total += sum(w[i] * self.cost[i][s] * u for s, u in row.items())
            total += w[i] * UNMET_PENALTY_MIN * (self.demands[i] - sum(row.values()))
        return total

    def to_flow(self, assign: List[int]) -> List[Dict[int, int]]:
        flow: List[Dict[int, int]] = [{} for _ in self.demands]
        for v, s in enumerate(assign):
            if s != self.NONE:
                i = self.var_inc[v]
                flow[i][s] = flow[i].get(s, 0) + 1
        return flow


def _backtracking_csp(caps: List[int], demands: List[int], weights: List[float],
                      cost: List[Dict[int, float]], stats: Optional[Dict[str, Any]], method: str,
                      heuristics: bool, inference: str, bound: bool) -> List[Dict[int, int]]:
    """
    Backtracking search for the assignment CSP, with every technique switchable:
        heuristics : False = variables in fixed order, values in station order
                     True  = MRV, ties by the degree heuristic (then priority); values cheapest
                             first, ties by LCV
        inference  : "none" (only check the assigned variables), "fc" (forward checking)
                     or "mac" (AC-3 after every assignment)
        bound      : branch & bound on the objective
    stats (optional) is filled with the search counters.
    """
    t0 = time.perf_counter()
    m = AssignmentCsp(caps, demands, weights, cost)
    n, NONE = m.n, m.NONE
    var_inc, var_slot, inc_vars, station_vars = m.var_inc, m.var_slot, m.inc_vars, m.station_vars
    value_cost, rank = m.value_cost, m.rank
    domains = [set(m.order[var_inc[v]]) for v in range(n)]

    st: Dict[str, Any] = {"method": method, "variables": n, "nodes": 0, "backtracks": 0,
                          "rejected": 0, "boundPrunes": 0, "removals": 0, "arcRevisions": 0,
                          "wipeouts": 0, "degreeTieBreaks": 0, "solutions": 0, "complete": True}
    rem = list(caps)                  # units still free at each station
    assigned = [-1] * n

    def cheapest(v: int) -> float:
        for s in m.order[var_inc[v]]:
            if s in domains[v]:
                return value_cost(v, s)
        return INF                    # empty domain

    minc = [cheapest(v) for v in range(n)]
    lb_rest = sum(minc)               # lower bound for the unassigned variables
    # The best plan so far starts as the greedy plan (branch & bound: the plan to beat)
    greedy_flow = assign_greedy(caps, demands, weights, cost)
    best_cost = m.flow_cost(greedy_flow)
    best_assign: Optional[List[int]] = None   # stays None if nothing beats the greedy plan
    deadline = t0 + CSP_TIME_LIMIT_S

    # ---------- constraint checks ----------
    def consistent(v: int, s: int) -> bool:
        """Plain backtracking: does X(v) = s break a constraint with an ASSIGNED variable?"""
        if s != NONE and rem[s] == 0:
            return False
        k = var_slot[v]
        for u in inc_vars[var_inc[v]]:
            a = assigned[u]
            if a >= 0 and u != v and ((var_slot[u] < k and rank(a) > rank(s)) or
                                      (var_slot[u] > k and rank(a) < rank(s))):
                return False
        return True

    # ---------- inference ----------
    def forward_check(v: int, s: int, trail: List[Tuple[int, int]]) -> Tuple[set, bool]:
        """
        Forward checking: removes the values of the unassigned NEIGHBOURS of v that X(v) = s
        rules out. Returns (variables whose domain shrank, False if a domain became empty).
        """
        changed = set()
        # capacity: the station is now full -> no other variable can take it
        if s != NONE and rem[s] == 0:
            for u in station_vars[s]:
                if assigned[u] < 0 and s in domains[u]:
                    domains[u].discard(s)
                    trail.append((u, s))
                    changed.add(u)
        # symmetry: later units of this incident take a rank >= rank(s), earlier ones <= rank(s)
        k, r = var_slot[v], rank(s)
        for u in inc_vars[var_inc[v]]:
            if assigned[u] >= 0 or u == v:
                continue
            bad = [x for x in domains[u] if (rank(x) < r if var_slot[u] > k else rank(x) > r)]
            for x in bad:
                domains[u].discard(x)
                trail.append((u, x))
            if bad:
                changed.add(u)
        return changed, all(domains[u] for u in changed)

    def dom(u: int):
        return (assigned[u],) if assigned[u] >= 0 else domains[u]

    def forced_at(s: int, skip: int) -> int:
        """Units that MUST take station s: the assigned ones, and the unassigned ones whose
        domain is only {s} (skip = the variable being revised)."""
        forced = caps[s] - rem[s]
        for w in station_vars[s]:
            if w != skip and assigned[w] < 0 and len(domains[w]) == 1 and s in domains[w]:
                forced += 1
        return forced

    def ac3(v: int, trail: List[Tuple[int, int]]) -> Tuple[set, bool]:
        """
        AC-3 after X(v) = s (MAC). The queue holds arcs (u, constraint); REVISE(u, constraint)
        removes the values of u that have no support in that constraint:
            symmetry with x : u before x -> values > max D(x) have no support; u after x -> < min D(x)
            capacity of s   : u = s has no support if caps[s] units are already forced to s
                              (generalised arc consistency for this n-ary constraint)
        When D(u) shrinks, every arc INTO u's neighbours goes back on the queue, so a removal can
        set off more removals far from v - that is what forward checking cannot do.
        """
        changed = set()
        queue: deque = deque()
        queued = set()

        def push(arc):
            if arc not in queued:
                queued.add(arc)
                queue.append(arc)

        def neighbours_of(x: int):
            for w in inc_vars[var_inc[x]]:
                if w != x and assigned[w] < 0:
                    push(("sym", w, x))
            d = dom(x)
            if len(d) == 1:
                t = next(iter(d))
                if t != NONE:         # x now surely uses station t: re-check t's capacity
                    for w in station_vars[t]:
                        if w != x and assigned[w] < 0 and t in domains[w]:
                            push(("cap", w, t))

        neighbours_of(v)
        while queue:
            arc = queue.popleft()
            queued.discard(arc)
            kind, u, x = arc
            if assigned[u] >= 0:
                continue
            st["arcRevisions"] += 1
            if kind == "sym":
                dx = dom(x)
                if var_slot[u] < var_slot[x]:
                    hi = max(rank(y) for y in dx)
                    bad = [y for y in domains[u] if rank(y) > hi]
                else:
                    lo = min(rank(y) for y in dx)
                    bad = [y for y in domains[u] if rank(y) < lo]
            else:
                bad = [x] if x in domains[u] and forced_at(x, u) >= caps[x] else []
            if bad:
                for y in bad:
                    domains[u].discard(y)
                    trail.append((u, y))
                changed.add(u)
                if not domains[u]:
                    return changed, False   # wipe-out: this branch has no solution
                neighbours_of(u)
        return changed, True

    # ---------- ordering heuristics ----------
    def select_variable() -> int:
        free = [u for u in range(n) if assigned[u] < 0]
        if not heuristics:
            return free[0]                    # fixed order
        # MRV: the variable with the fewest values left
        fewest = min(len(domains[u]) for u in free)
        tied = [u for u in free if len(domains[u]) == fewest]
        if len(tied) == 1:
            return tied[0]
        # Degree heuristic: of the tied ones, the variable in the most constraints with other
        # unassigned variables = capacity constraints of stations another unassigned variable can
        # still take + symmetry constraints with the unassigned units of its incident
        wanted = [0] * NONE                   # unassigned variables that can still take each station
        left = [0] * len(demands)             # unassigned variables of each incident
        for u in free:
            left[var_inc[u]] += 1
            for s in domains[u]:
                if s != NONE:
                    wanted[s] += 1
        degree = {u: sum(1 for s in domains[u] if s != NONE and wanted[s] >= 2) + left[var_inc[u]] - 1
                  for u in tied}
        if len(set(degree.values())) > 1:
            st["degreeTieBreaks"] += 1        # the degree heuristic decided this choice
        # still tied: the higher-priority incident first
        return min(tied, key=lambda u: (-degree[u], -weights[var_inc[u]], u))

    def lcv_ruled_out(v: int, s: int) -> int:
        """LCV: how many values of the other unassigned variables X(v) = s would remove."""
        if s == NONE or rem[s] > 1:
            return 0
        return sum(1 for u in station_vars[s] if u != v and assigned[u] < 0 and s in domains[u])

    # ---------- the search ----------
    def search(depth: int, g: float):
        nonlocal best_cost, best_assign, lb_rest
        if depth == n:                                    # every variable has a value
            st["solutions"] += 1
            if g < best_cost - 1e-6:
                best_cost, best_assign = g, list(assigned)
            return
        if st["nodes"] >= CSP_NODE_LIMIT or time.perf_counter() > deadline:
            st["complete"] = False
            return
        v = select_variable()
        rest_without_v = lb_rest - minc[v]
        if heuristics:
            values = sorted(domains[v], key=lambda s: (value_cost(v, s), lcv_ruled_out(v, s), s))
        else:
            values = sorted(domains[v])                   # station order, NONE last
        for s in values:
            c = value_cost(v, s)
            if bound and g + c + rest_without_v >= best_cost - 1e-6:
                st["boundPrunes"] += 1
                if heuristics:
                    break             # values are sorted by cost: every later one is worse too
                continue
            if inference == "none" and not consistent(v, s):
                st["rejected"] += 1   # breaks a constraint with an assigned variable
                continue
            st["nodes"] += 1
            assigned[v] = s
            if s != NONE:
                rem[s] -= 1
            saved_lb = lb_rest
            lb_rest = rest_without_v
            trail: List[Tuple[int, int]] = []
            if inference == "fc":
                changed, ok = forward_check(v, s, trail)
            elif inference == "mac":
                changed, ok = ac3(v, trail)
            else:
                changed, ok = set(), True
            st["removals"] += len(trail)
            old_min = [(u, minc[u]) for u in changed]
            if ok:
                for u in changed:
                    new = cheapest(u)
                    lb_rest += new - minc[u]
                    minc[u] = new
            if not ok:
                st["wipeouts"] += 1   # inference found a dead end before going deeper
            elif bound and g + c + lb_rest >= best_cost - 1e-6:
                st["boundPrunes"] += 1
            else:
                search(depth + 1, g + c)
            # undo this assignment
            for u, x in trail:
                domains[u].add(x)
            for u, old in old_min:
                minc[u] = old
            lb_rest = saved_lb
            if s != NONE:
                rem[s] += 1
            assigned[v] = -1
            if not st["complete"]:
                return
        st["backtracks"] += 1

    search(0, 0.0)                    # with no variables this returns the empty plan at once

    st["improvedOnGreedy"] = best_assign is not None
    # Nothing beat the greedy plan (if the search finished, the greedy plan IS the best one)
    flow = greedy_flow if best_assign is None else m.to_flow(best_assign)
    st["ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
    if stats is not None:
        stats.update(st)
    return flow


def assign_csp_plain(caps: List[int], demands: List[int], weights: List[float],
                     cost: List[Dict[int, float]], stats: Optional[Dict[str, Any]] = None) -> List[Dict[int, int]]:
    """
    Plain backtracking (the baseline): variables in fixed order, values in station order, each
    value only checked against the variables already assigned (a broken constraint is found only
    when the variable itself is reached), no inference, no bound - so every complete plan is
    visited to find the cheapest one.
    """
    return _backtracking_csp(caps, demands, weights, cost, stats, "csp_plain",
                             heuristics=False, inference="none", bound=False)


def assign_csp(caps: List[int], demands: List[int], weights: List[float],
               cost: List[Dict[int, float]], stats: Optional[Dict[str, Any]] = None) -> List[Dict[int, int]]:
    """
    Backtracking search with:
        MRV               : next variable = the one with the fewest values left
        degree heuristic  : MRV ties -> the variable in the most constraints with other unassigned
                            variables (still tied: the higher-priority incident first)
        value ordering    : cheapest value first, ties broken by LCV (least constraining value:
                            the one that removes the fewest values from the other variables)
        forward checking  : after each assignment, remove the values that broke a constraint from
                            the domains of the unassigned neighbours; an empty domain = dead end
        branch & bound    : cost so far + the cheapest value left for every unassigned variable is a
                            lower bound; a branch that cannot beat the best plan found is cut off.
                            The greedy plan is the first "best plan", so the CSP is never worse.
    """
    return _backtracking_csp(caps, demands, weights, cost, stats, "csp",
                             heuristics=True, inference="fc", bound=True)


def assign_csp_mac(caps: List[int], demands: List[int], weights: List[float],
                   cost: List[Dict[int, float]], stats: Optional[Dict[str, Any]] = None) -> List[Dict[int, int]]:
    """
    Like assign_csp, but forward checking is replaced by MAC (Maintaining Arc Consistency):
    after each assignment AC-3 makes EVERY constraint arc consistent again, so removals spread
    (a domain that shrinks to one station uses up that station's capacity for the others, ...).
    More work per node, fewer dead ends reached.
    """
    return _backtracking_csp(caps, demands, weights, cost, stats, "csp_mac",
                             heuristics=True, inference="mac", bound=True)


def assign_min_conflicts(caps: List[int], demands: List[int], weights: List[float],
                         cost: List[Dict[int, float]], stats: Optional[Dict[str, Any]] = None) -> List[Dict[int, int]]:
    """
    Min-conflicts local search. A state is a COMPLETE plan: every unit has a station, even if
    a station is then over its capacity (= a conflict).
        1. start: every unit takes its nearest station (later restarts: one of its 3 nearest)
        2. repeat: pick a random conflicted unit (its station has too many units) and move it to
           the value with the fewest conflicts, ties broken by cost (NONE never conflicts);
           with probability MINCONF_WALK_P a random value instead (random walk: escapes cycles)
        3. no conflicts left = a valid plan: keep it if it is the cheapest so far, random restart
    Stops after MINCONF_MAX_STEPS moves, MINCONF_MAX_RESTARTS restarts or CSP_TIME_LIMIT_S.
    The symmetry constraint is not needed here (it only stops tree search from visiting the same
    plan k! times). Local search is fast but proves nothing: the plan can be worse than optimal.
    """
    t0 = time.perf_counter()
    m = AssignmentCsp(caps, demands, weights, cost)
    n, NONE = m.n, m.NONE
    values = [m.order[m.var_inc[v]] for v in range(n)]
    rng = random.Random(MINCONF_SEED)
    st: Dict[str, Any] = {"method": "min_conflicts", "variables": n, "steps": 0, "restarts": 0,
                          "walkMoves": 0, "solutions": 0, "complete": n == 0}
    deadline = t0 + CSP_TIME_LIMIT_S

    best_assign = [NONE] * n          # nobody comes is always a valid plan
    best_cost = m.plan_cost(best_assign)
    assign = [NONE] * n
    load = [0] * (NONE + 1)

    def start(first: bool):
        for v in range(n):
            assign[v] = values[v][0] if first else rng.choice(values[v][:3])
        for s in range(NONE + 1):
            load[s] = 0
        for s in assign:
            load[s] += 1

    def conflicts(v: int, s: int) -> int:
        """Units too many at station s if v moves there."""
        if s == NONE:
            return 0
        return max(0, load[s] - (1 if assign[v] == s else 0) + 1 - caps[s])

    start(True)
    while n and st["steps"] < MINCONF_MAX_STEPS and time.perf_counter() < deadline:
        conflicted = [v for v in range(n) if assign[v] != NONE and load[assign[v]] > caps[assign[v]]]
        if not conflicted:                # a valid plan
            st["solutions"] += 1
            c = m.plan_cost(assign)
            if c < best_cost - 1e-6:
                best_cost, best_assign = c, list(assign)
            if st["restarts"] >= MINCONF_MAX_RESTARTS:
                break
            st["restarts"] += 1
            start(False)
            continue
        st["steps"] += 1
        v = rng.choice(conflicted)
        if rng.random() < MINCONF_WALK_P:
            s = rng.choice(values[v])
            st["walkMoves"] += 1
        else:
            s = min(values[v], key=lambda x: (conflicts(v, x), m.value_cost(v, x), x))
        load[assign[v]] -= 1
        load[s] += 1
        assign[v] = s

    st["bestCost"] = round(best_cost, 2)
    st["ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
    if stats is not None:
        stats.update(st)
    return m.to_flow(best_assign)


# The CSP solvers that are compared in every plan (they all solve the same problem)
CSP_SOLVERS = {
    "csp_plain": assign_csp_plain,
    "csp": assign_csp,
    "csp_mac": assign_csp_mac,
    "min_conflicts": assign_min_conflicts,
}


ASSIGNERS = {"greedy": assign_greedy, "optimal": assign_optimal, **CSP_SOLVERS}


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


def _route_of(pr: Dict[str, Any], item: Dict[str, Any], i: int, station: Dict[str, Any]):
    """(graph, road nodes, edges) from the station to incident i, in driving order."""
    fs = pr["fromStations"]
    if fs is None:   # searched from the incident: parent links lead from the station back to it
        g, parent, node = item["g"], pr["parents"][i], station["node"]
    else:            # searched from the station: parent links lead from the incident back to it
        g, parent, node = fs["graph"], fs["parents"][station["node"]], fs["targets"][i]
    nodes, edges = [node], []
    link = parent.get(node)
    while link is not None:
        nodes.append(link[0])
        edges.append(link[1])
        link = parent.get(link[0])
    if fs is not None:
        nodes.reverse()
        edges.reverse()
    return g, nodes, edges


def _csp_summary(by_service: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """One CSP solver's counters of all services added up (complete = every search proved its plan)."""
    total: Dict[str, Any] = {"ms": 0.0, "complete": True}
    for st in by_service.values():
        for k, val in st.items():
            if k == "complete":
                total[k] = total[k] and val
            elif k == "ms":
                total[k] = round(total[k] + val, 1)
            elif isinstance(val, bool):
                total[k] = total.get(k, False) or val
            elif isinstance(val, (int, float)):
                total[k] = total.get(k, 0) + val
            else:
                total[k] = val
    total["byService"] = by_service
    return total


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
    incidents: [{id, lat, lng, type, severity(1..3), locked: [{stationId, units}]}] - every active
        incident. `locked` = units already sent to it; they stay with it, and only the needs that
        are still open are planned, with the units that are still free.
    Returns the new assignments (with routes and arrival times), the locked units that were kept,
    and the totals of EVERY strategy for the new assignments, so they can be compared.
    """
    t0 = time.perf_counter()
    strategy = strategy if strategy in ASSIGNERS else "optimal"

    # ---- Step 1: what each incident needs, and what it already has ----
    busy: Dict[str, int] = {}          # station id -> its units that are out at incidents
    prepared: List[Dict[str, Any]] = []
    for inc in incidents:
        snap = graph.snap(inc["lat"], inc["lng"])
        needs = needs_for(inc)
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

        # Units already sent stay locked. Keep only what still fits: the station may have been
        # removed or given fewer units meanwhile; whatever does not fit is planned again.
        kept: List[Dict[str, Any]] = []
        have: Dict[str, int] = {}
        for lock in (inc.get("locked") or []) if snap is not None else []:
            station = registry.stations.get(lock.get("stationId"))
            if station is None:
                continue
            svc = station["service"]
            take = min(int(lock.get("units", 0)), needs.get(svc, 0) - have.get(svc, 0),
                       station["units"] - busy.get(station["id"], 0))
            if take > 0:
                kept.append({"service": svc, "stationId": station["id"], "units": take})
                have[svc] = have.get(svc, 0) + take
                busy[station["id"]] = busy.get(station["id"], 0) + take
        item["kept"] = kept
        item["open"] = {svc: n - have.get(svc, 0) for svc, n in needs.items() if n > have.get(svc, 0)}
        prepared.append(item)

    saved_mode, saved_vehicle = cost_engine.cost_mode, cost_engine.vehicle_type
    problems: Dict[str, Dict[str, Any]] = {}
    searched_from: Dict[str, str] = {}
    station_traces: List[Dict[str, Any]] = []
    expanded_total = 0
    try:
        cost_engine.set_mode("fastest")
        for svc in SERVICES:
            # Only free units can be planned
            stations = [s for s in registry.stations.values()
                        if s["service"] == svc and s["units"] - busy.get(s["id"], 0) > 0]
            free = [s["units"] - busy.get(s["id"], 0) for s in stations]
            index_of = {s["id"]: k for k, s in enumerate(stations)}
            stations_at: Dict[Any, List[Tuple[str, int]]] = {}
            for s, units in zip(stations, free):
                stations_at.setdefault(s["node"], []).append((s["id"], units))
            demands = [item["open"].get(svc, 0) if item["snap"] is not None else 0 for item in prepared]
            # Enough free units for every open need - or, if the city has fewer, all of them.
            # (Searching for more units than exist would comb the whole city for nothing.)
            units_wanted = min(sum(demands), sum(free))
            needing = [i for i, n in enumerate(demands) if n > 0]
            cost: List[Dict[int, float]] = [{} for _ in prepared]
            parents: List[Optional[Dict[Any, Any]]] = [None] * len(prepared)
            from_stations: Optional[Dict[str, Any]] = None

            # ---- Step 2: the searches, with this service's vehicle ----
            cost_engine.set_vehicle_type(VEHICLE_OF[svc])
            edge_cost: Dict[str, float] = {}   # real roads cost the same for every search

            def make_cost_of(g):
                def cost_of(edge_id: str) -> float:
                    c = edge_cost.get(edge_id)
                    if c is None:
                        edge = g.edge(edge_id)
                        c = cost_engine.calculate_edge_cost(edge)
                        if not edge.get("isVirtual"):
                            edge_cost[edge_id] = c
                    return c
                return cost_of

            if units_wanted == 0:
                searched_from[svc] = "none"       # nothing open, or no free unit anywhere
            elif units_wanted < sum(demands) and len(stations_at) < len(needing):
                # FEWER FREE UNITS THAN OPEN NEEDS: every free unit will be sent somewhere, so every
                # incident needs its distance to EVERY free station. Then fewer searches do the same
                # job: one from each free station, until it has reached every incident.
                # (The same UCS, with the incidents as its targets, one "unit" each.)
                searched_from[svc] = "stations"
                shared = SearchGraph(graph)
                incidents_at: Dict[Any, List[Tuple[int, int]]] = {}
                targets: Dict[int, Any] = {}
                for i in needing:
                    targets[i] = shared.attach(prepared[i]["snap"], f"inc{i}", "Incident")
                    incidents_at.setdefault(targets[i], []).append((i, 1))
                cost_of = make_cost_of(shared)
                parent_by_node: Dict[Any, Dict[Any, Any]] = {}
                for node, here in stations_at.items():
                    rec = SearchRecorder(max_trace=MAX_TRACE_PER_INCIDENT) if with_trace else None
                    eta, parent, expanded = search_stations(shared, cost_of, node, incidents_at, len(needing), rec)
                    expanded_total += expanded
                    parent_by_node[node] = parent
                    for i, minutes in eta.items():
                        for station_id, _ in here:
                            cost[i][index_of[station_id]] = minutes
                    if rec is not None:
                        station_traces.append({"service": svc, "trace": trace_lines(shared, rec)})
                from_stations = {"graph": shared, "parents": parent_by_node, "targets": targets}
            else:
                # Normal case: one search per incident, until it has passed enough free units
                searched_from[svc] = "incidents"
                for i in needing:
                    item = prepared[i]
                    g = item["g"]
                    rec = SearchRecorder(max_trace=MAX_TRACE_PER_INCIDENT) if with_trace else None
                    eta, parent, expanded = search_stations(g, make_cost_of(g), item["source"], stations_at,
                                                            units_wanted, rec)
                    expanded_total += expanded
                    cost[i] = {index_of[sid]: minutes for sid, minutes in eta.items()}
                    parents[i] = parent
                    # Animation: keep the widest of this incident's searches
                    if rec is not None and expanded > item.get("traceSize", 0):
                        item["traceSize"] = expanded
                        item["trace"] = trace_lines(g, rec)
                        item["traceService"] = svc

            problems[svc] = {
                "stations": stations, "caps": free, "demands": demands,
                "weights": [float(item["priority"]) for item in prepared], "cost": cost,
                "parents": parents, "fromStations": from_stations,
            }
    finally:
        cost_engine.cost_mode, cost_engine.vehicle_type = saved_mode, saved_vehicle

    # ---- Step 3: who goes where (every strategy, so they can be compared) ----
    csp_stats: Dict[str, Dict[str, Dict[str, Any]]] = {name: {} for name in CSP_SOLVERS}
    flows: Dict[str, Dict[str, List[Dict[int, int]]]] = {name: {} for name in ASSIGNERS}
    for svc, pr in problems.items():
        args = (pr["caps"], pr["demands"], pr["weights"], pr["cost"])
        flows["greedy"][svc] = assign_greedy(*args)
        flows["optimal"][svc] = assign_optimal(*args)
        for name, solver in CSP_SOLVERS.items():
            csp_stats[name][svc] = {}
            flows[name][svc] = solver(*args, stats=csp_stats[name][svc])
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
            need = item["open"].get(svc, 0)
            if need == 0:
                continue
            pr = problems[svc]
            got = 0
            for s, units in chosen[svc][i].items():
                station = pr["stations"][s]
                g, nodes, edges = _route_of(pr, item, i, station)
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
            "needs": item["needs"],
            "locked": item["kept"],          # units sent earlier that stay with this incident
            "assignments": assignments,      # new units this plan sends
            "missing": missing,              # open needs that no free unit can cover now
        }
        if with_trace and item.get("trace"):
            out["trace"] = item["trace"]
            out["traceService"] = item["traceService"]
        out_incidents.append(out)

    answer = {
        "strategy": strategy,
        "incidents": out_incidents,
        "totals": totals[strategy],
        "comparison": totals,
        "stationUse": station_use,           # units each station sends in this plan
        "searchedFrom": searched_from,       # per service: "incidents", "stations" or "none"
        "nodesExpanded": expanded_total,
        "csp": {name: _csp_summary(st) for name, st in csp_stats.items()},   # how hard each CSP solver worked
        "computeMs": round((time.perf_counter() - t0) * 1000.0, 1),
    }
    if with_trace and station_traces:
        answer["stationTraces"] = station_traces
    return answer
