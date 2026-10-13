"""Uniform Cost Search: min-heap (g), pop করার সময় goal test। Optimal।"""
import heapq

from app.search.base import INF, Budget, Heuristic, SearchGraph, SearchLimits, SearchResult, make_result, reconstruct

NAME = "ucs"


def search(sg: SearchGraph, start: int, goal: int, h: Heuristic, limits: SearchLimits) -> SearchResult:
    budget = Budget(limits)
    g = {start: 0.0}
    parent: dict[int, int | None] = {start: None}
    closed: set[int] = set()
    heap = [(0.0, start)]
    max_frontier = 1
    while heap:
        d, u = heapq.heappop(heap)
        if u in closed:                                     # পুরনো heap entry
            continue
        if u == goal:
            return make_result(NAME, "found", reconstruct(parent, u), sg, budget, max_frontier)
        if reason := budget.stop_reason():
            return make_result(NAME, reason, [], sg, budget, max_frontier)
        closed.add(u)
        budget.expand(u)
        for v, c in sg.succ[u]:
            nd = d + c
            if v not in closed and nd < g.get(v, INF):
                g[v] = nd
                parent[v] = u
                heapq.heappush(heap, (nd, v))
        max_frontier = max(max_frontier, len(heap))
    return make_result(NAME, "not_found", [], sg, budget, max_frontier)
