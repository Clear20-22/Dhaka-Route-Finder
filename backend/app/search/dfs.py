"""Depth-First Search: iterative stack (recursion না), visited set। প্রথম যে পথ পায় সেটাই দেয়।"""
from app.search.base import Budget, Heuristic, SearchGraph, SearchLimits, SearchResult, make_result, reconstruct

NAME = "dfs"


def search(sg: SearchGraph, start: int, goal: int, h: Heuristic, limits: SearchLimits) -> SearchResult:
    budget = Budget(limits)
    parent: dict[int, int | None] = {}
    stack: list[tuple[int, int | None]] = [(start, None)]
    max_frontier = 1
    while stack:
        u, p = stack.pop()
        if u in parent:                                     # আগেই visit হয়েছে
            continue
        parent[u] = p
        if u == goal:
            return make_result(NAME, "found", reconstruct(parent, u), sg, budget, max_frontier)
        if reason := budget.stop_reason():
            return make_result(NAME, reason, [], sg, budget, max_frontier)
        budget.expand(u)
        # উল্টো ক্রমে push, যাতে সবচেয়ে ছোট id এর neighbor আগে pop হয়
        for v, _ in reversed(sg.succ[u]):
            if v not in parent:
                stack.append((v, u))
        max_frontier = max(max_frontier, len(stack))
    return make_result(NAME, "not_found", [], sg, budget, max_frontier)
