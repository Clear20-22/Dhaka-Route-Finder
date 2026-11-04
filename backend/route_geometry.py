"""
EXACT-POINT ROUTING & ROUTE GEOMETRY (PYTHON BACKEND)

1. Snapping: a clicked map point is projected onto the nearest road (graph_data.RoadGraph.snap).
2. Virtual ("phantom") nodes: the snapped point becomes a temporary node "__start__" / "__target__"
   that splits its road into two partial roads. The search can leave the start point in either
   direction and arrive exactly at the destination point.
   The real 40k-node graph is never copied or changed: SearchGraph lays the few virtual
   nodes/edges on top of it for one request only.
3. Route polyline: the final edge path is turned into the exact road coordinates.
"""

from typing import Any, Dict, List, Optional, Tuple

from backend.graph_data import RoadGraph

START_ID = "__start__"
TARGET_ID = "__target__"

# A point this close to an intersection (along the road) just uses that intersection.
ENDPOINT_TOLERANCE_KM = 0.005  # 5 m


class SearchGraph:
    """The road graph + the virtual start/target nodes of one routing request."""

    def __init__(self, base: RoadGraph):
        self.base = base
        self.extra_edges: Dict[str, Dict[str, Any]] = {}
        self.extra_coords: Dict[str, List[List[float]]] = {}
        self.extra_adj: Dict[Any, List[Tuple[Any, str]]] = {}
        self.extra_nodes: Dict[str, Dict[str, Any]] = {}

    # --- what the search algorithms use ---
    def neighbors(self, node) -> List[Tuple[Any, str]]:
        base = self.base.adjacency[node] if isinstance(node, int) else []
        extra = self.extra_adj.get(node)
        return base + extra if extra else base

    def edge(self, edge_id: str) -> Dict[str, Any]:
        return self.extra_edges.get(edge_id) or self.base.edges[edge_id]

    def coord(self, node) -> List[float]:
        if isinstance(node, int):
            return self.base.node_coord(node)
        n = self.extra_nodes[node]
        return [n["lat"], n["lng"]]

    def name(self, node) -> str:
        if isinstance(node, int):
            return self.base.node_name(node)
        return self.extra_nodes[node]["name"]

    def edge_coords(self, edge_id: str) -> List[List[float]]:
        return self.extra_coords.get(edge_id) or self.base.coords[edge_id]

    # --- building the virtual part ---
    def _add_edge(self, edge: Dict[str, Any], coords: List[List[float]]):
        self.extra_edges[edge["id"]] = edge
        self.extra_coords[edge["id"]] = coords
        self.extra_adj.setdefault(edge["u"], []).append((edge["v"], edge["id"]))
        self.extra_adj.setdefault(edge["v"], []).append((edge["u"], edge["id"]))

    def attach(self, snap: Dict[str, Any], vid: str, label: str):
        """Adds a virtual node at the snapped point; returns the node id the search should use."""
        parent = self.base.edges[snap["edgeId"]]
        if snap["offsetKm"] <= ENDPOINT_TOLERANCE_KM:
            return parent["u"]
        if snap["lengthKm"] - snap["offsetKm"] <= ENDPOINT_TOLERANCE_KM:
            return parent["v"]

        line = self.base.coords[parent["id"]]
        point = [snap["lat"], snap["lng"]]
        i = snap["segIdx"]
        self.extra_nodes[vid] = {
            "id": vid, "name": f"{label} ({parent['roadName']})",
            "lat": point[0], "lng": point[1], "parentEdgeId": parent["id"],
        }
        f = snap["fraction"]
        self._add_edge(_virtual_edge(f"v_{vid}_u", vid, parent["u"], parent, f),
                       [point] + [list(c) for c in reversed(line[: i + 1])])
        self._add_edge(_virtual_edge(f"v_{vid}_v", vid, parent["v"], parent, 1.0 - f),
                       [point] + [list(c) for c in line[i + 1:]])
        return vid

    def connect_same_road(self, a: Dict[str, Any], b: Dict[str, Any]):
        """Start and destination on the same road piece: allow driving straight between them."""
        parent = self.base.edges[a["edgeId"]]
        line = self.base.coords[parent["id"]]
        pa, pb = [a["lat"], a["lng"]], [b["lat"], b["lng"]]
        if a["offsetKm"] <= b["offsetKm"]:
            middle = [list(c) for c in line[a["segIdx"] + 1: b["segIdx"] + 1]]
        else:
            middle = [list(c) for c in reversed(line[b["segIdx"] + 1: a["segIdx"] + 1])]
        frac = abs(a["fraction"] - b["fraction"])
        self._add_edge(_virtual_edge(f"v_{START_ID}_{TARGET_ID}", START_ID, TARGET_ID, parent, frac),
                       [pa] + middle + [pb])


def _virtual_edge(edge_id: str, a, b, parent: Dict[str, Any], fraction: float) -> Dict[str, Any]:
    """Part of a real road. Its cost is `fraction` x the real road's live cost (see CostEngine)."""
    return {
        "id": edge_id,
        "u": a,
        "v": b,
        "name": parent["name"],
        "roadName": parent["roadName"],
        "roadClass": parent["roadClass"],
        "baseDistance": parent["baseDistance"] * fraction,
        "lanes": parent["lanes"],
        "baseSpeed": parent["baseSpeed"],
        "isVirtual": True,
        "parentEdgeId": parent["id"],
        "fraction": fraction,
    }


def build_search_graph(base: RoadGraph, start_snap: Dict[str, Any], target_snap: Dict[str, Any]):
    """Returns (search_graph, start_node, target_node)."""
    g = SearchGraph(base)
    start = g.attach(start_snap, START_ID, "Start point")
    target = g.attach(target_snap, TARGET_ID, "Destination point")
    if start == START_ID and target == TARGET_ID and start_snap["edgeId"] == target_snap["edgeId"]:
        g.connect_same_road(start_snap, target_snap)
    return g, start, target


def build_route_coordinates(g: SearchGraph, path: List[Any], edge_path: List[str]) -> List[List[float]]:
    """Exact road polyline for a path (node ids + the edge ids used between them)."""
    route: List[List[float]] = []
    for i, edge_id in enumerate(edge_path):
        coords = g.edge_coords(edge_id)
        if g.edge(edge_id)["u"] != path[i]:
            coords = list(reversed(coords))
        for c in coords:
            if route and abs(route[-1][0] - c[0]) < 1e-9 and abs(route[-1][1] - c[1]) < 1e-9:
                continue
            route.append([c[0], c[1]])
    return route


def turn_by_turn(g: SearchGraph, path: List[Any], edge_path: List[str]) -> List[Dict[str, Any]]:
    """
    Joins consecutive road pieces with the same road name into one instruction,
    e.g. "Mirpur Road - 2.4 km", so a 300-intersection route stays readable.
    """
    steps: List[Dict[str, Any]] = []
    for i, edge_id in enumerate(edge_path):
        e = g.edge(edge_id)
        if steps and steps[-1]["road"] == e["roadName"]:
            steps[-1]["distanceKm"] += e["baseDistance"]
            steps[-1]["segments"] += 1
        else:
            steps.append({"road": e["roadName"], "named": bool(e["name"]), "distanceKm": e["baseDistance"],
                          "segments": 1, "fromName": g.name(path[i])})
    for s in steps:
        s["distanceKm"] = round(s["distanceKm"], 2)
    return steps


def endpoint_blocked(cost_engine, g: SearchGraph, node) -> bool:
    """True if every road touching this node is impassable (e.g. the clicked road is flooded)."""
    neighbors = g.neighbors(node)
    if not neighbors:
        return False
    return all(cost_engine.calculate_edge_cost(g.edge(eid)) == float("inf") for _, eid in neighbors)
