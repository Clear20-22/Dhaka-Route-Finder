"""Greedy Best-First Search: min-heap (h), শুধু goal কত কাছে দেখে। দ্রুত, কিন্তু optimal না।"""
import heapq

from app.search.base import Budget, Heuristic, SearchGraph, SearchLimits, SearchResult, make_result, reconstruct

NAME = "greedy"


def search(sg: SearchGraph, start: int, goal: int, h: Heuristic, limits: SearchLimits) -> SearchResult:
    budget = Budget(limits)
    parent: dict[int, int | None] = {start: None}           # একবার দেখা node আর frontier এ ঢোকে না
    closed: set[int] = set()
    heap = [(h(start), start)]
    max_frontier = 1
    while heap:
        _, u = heapq.heappop(heap)
        if u in closed:
            continue
        if u == goal:
            return make_result(NAME, "found", reconstruct(parent, u), sg, budget, max_frontier)
        if reason := budget.stop_reason():
            return make_result(NAME, reason, [], sg, budget, max_frontier)
        closed.add(u)
        budget.expand(u)
        for v, _ in sg.succ[u]:
            if v not in parent:
                parent[v] = u
                heapq.heappush(heap, (h(v), v))
        max_frontier = max(max_frontier, len(heap))
    return make_result(NAME, "not_found", [], sg, budget, max_frontier)
