"""সব algorithm এর একই interface: SearchGraph, SearchLimits, SearchResult আর path reconstruct।"""
import time
from dataclasses import dataclass, field
from typing import Callable, Literal

INF = float("inf")

Status = Literal["found", "not_found", "limit_reached", "timeout"]
Heuristic = Callable[[int], float]


@dataclass
class SearchGraph:
    """একটা scenario র জন্য আগে থেকে হিসাব করা cost সহ graph।

    cost ∞ এমন edge এখানে নেই, তাই BFS আর DFS সহ সব algorithm সেগুলো এড়ায়।
    একই দুই node এর মধ্যে একাধিক edge থাকলে সবচেয়ে কম cost এর টা রাখা হয়।
    """
    succ: dict[int, list[tuple[int, float]]]      # u → [(v, cost)], v এর id অনুযায়ী সাজানো
    pred: dict[int, list[tuple[int, float]]]      # v → [(u, cost)], bidirectional এর backward এর জন্য
    edges: dict[tuple[int, int], tuple[float, float, int]]  # (u, v) → (cost_min, length_m, OSM key)
    coords: dict[int, tuple[float, float]]        # node → (lat, lng)
    v_max_kmh: float                              # graph এর সর্বোচ্চ v_free
    min_cost_per_km: float = field(init=False)    # এই scenario তে যেকোনো edge এর সর্বনিম্ন cost / km

    def __post_init__(self):
        # প্রতিটা edge এর cost ≥ min_cost_per_km × length, তাই heuristic এর জন্য নিরাপদ নিচের সীমা।
        # Edge না থাকলে free-flow v_max থেকে।
        rates = [c / (length / 1000) for c, length, _ in self.edges.values() if length > 0]
        self.min_cost_per_km = min(rates) if rates else 60 / self.v_max_kmh

    def path_cost(self, path: list[int]) -> float:
        return sum(self.edges[(u, v)][0] for u, v in zip(path, path[1:]))

    def path_length(self, path: list[int]) -> float:
        return sum(self.edges[(u, v)][1] for u, v in zip(path, path[1:]))


@dataclass
class SearchLimits:
    max_expanded: int = 300_000
    timeout_ms: int = 10_000
    ids_max_depth: int = 400
    trace_cap: int = 50_000

    @classmethod
    def from_weights(cls, w: dict) -> "SearchLimits":
        lim = w["limits"]
        return cls(max_expanded=lim["max_expanded_nodes"], timeout_ms=lim["timeout_ms"],
                   ids_max_depth=lim["ids_max_depth"], trace_cap=lim["explored_trace_cap"])


@dataclass
class SearchResult:
    algorithm: str
    status: Status
    path: list[int]            # OSM node id, start থেকে goal
    cost_min: float            # path এর edge_cost যোগফল; path না থাকলে ∞
    distance_m: float
    nodes_expanded: int
    max_frontier: int
    runtime_ms: float
    explored: list[int] = field(default_factory=list)  # expand হওয়ার ক্রমে, trace_cap পর্যন্ত


class Budget:
    """Expansion গোনা, explored trace রাখা, আর limit বা timeout হলে থামতে বলা।"""
    _TIME_CHECK_EVERY = 256

    def __init__(self, limits: SearchLimits):
        self.limits = limits
        self.expanded = 0
        self.explored: list[int] = []
        self.t0 = time.perf_counter()

    def stop_reason(self) -> Status | None:
        """পরের node expand করার আগে ডাকতে হবে।"""
        if self.expanded >= self.limits.max_expanded:
            return "limit_reached"
        if (self.expanded % self._TIME_CHECK_EVERY == 0
                and self.elapsed_ms() > self.limits.timeout_ms):
            return "timeout"
        return None

    def expand(self, node: int) -> None:
        self.expanded += 1
        if len(self.explored) < self.limits.trace_cap:
            self.explored.append(node)

    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self.t0) * 1000


def reconstruct(parent: dict[int, int | None], node: int) -> list[int]:
    path = []
    while node is not None:
        path.append(node)
        node = parent[node]
    return path[::-1]


def make_result(algorithm: str, status: Status, path: list[int], sg: SearchGraph,
                budget: Budget, max_frontier: int) -> SearchResult:
    found = status == "found"
    return SearchResult(
        algorithm=algorithm,
        status=status,
        path=path if found else [],
        cost_min=sg.path_cost(path) if found else INF,
        distance_m=sg.path_length(path) if found else 0.0,
        nodes_expanded=budget.expanded,
        max_frontier=max_frontier,
        runtime_ms=budget.elapsed_ms(),
        explored=budget.explored,
    )
