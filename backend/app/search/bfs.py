"""Breadth-First Search: FIFO queue, generate করার সময় goal test। কম মোড়ের পথ দেয়, cost দেখে না।"""
from collections import deque

from app.search.base import Budget, Heuristic, SearchGraph, SearchLimits, SearchResult, make_result, reconstruct

NAME = "bfs"


def search(sg: SearchGraph, start: int, goal: int, h: Heuristic, limits: SearchLimits) -> SearchResult:
    budget = Budget(limits)
    if start == goal:
        return make_result(NAME, "found", [start], sg, budget, 1)
    parent: dict[int, int | None] = {start: None}           # visited set ও এটাই
    frontier = deque([start])
    max_frontier = 1
    while frontier:
        if reason := budget.stop_reason():
            return make_result(NAME, reason, [], sg, budget, max_frontier)
        u = frontier.popleft()
        budget.expand(u)
        for v, _ in sg.succ[u]:
            if v in parent:
                continue
            parent[v] = u
            if v == goal:
                return make_result(NAME, "found", reconstruct(parent, v), sg, budget, max_frontier)
            frontier.append(v)
        max_frontier = max(max_frontier, len(frontier))
    return make_result(NAME, "not_found", [], sg, budget, max_frontier)
