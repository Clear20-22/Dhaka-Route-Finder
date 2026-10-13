"""Bidirectional UCS: start থেকে forward আর goal থেকে backward (incoming edge ধরে, one-way এর জন্য)।

যেদিকের heap এর top ছোট, সেদিকে এক ধাপ। থামে যখন দুই top এর যোগফল ≥ এ পর্যন্ত পাওয়া
সেরা মিলন cost (μ); তখন μ optimal।
"""
import heapq

from app.search.base import INF, Budget, Heuristic, SearchGraph, SearchLimits, SearchResult, make_result, reconstruct

NAME = "bidirectional"


def search(sg: SearchGraph, start: int, goal: int, h: Heuristic, limits: SearchLimits) -> SearchResult:
    budget = Budget(limits)
    if start == goal:
        return make_result(NAME, "found", [start], sg, budget, 1)

    # প্রতিটা দিকের জন্য: g, parent, closed, heap, adjacency
    fwd = ({start: 0.0}, {start: None}, set(), [(0.0, start)], sg.succ)
    bwd = ({goal: 0.0}, {goal: None}, set(), [(0.0, goal)], sg.pred)
    mu, meet = INF, None
    max_frontier = 2

    while fwd[3] and bwd[3]:
        if fwd[3][0][0] + bwd[3][0][0] >= mu:
            break
        this, other = (fwd, bwd) if fwd[3][0][0] <= bwd[3][0][0] else (bwd, fwd)
        g, parent, closed, heap, adj = this
        d, u = heapq.heappop(heap)
        if u in closed:
            continue
        if reason := budget.stop_reason():
            return make_result(NAME, reason, [], sg, budget, max_frontier)
        closed.add(u)
        budget.expand(u)
        other_g = other[0]
        for v, c in adj[u]:
            nd = d + c
            if v not in closed and nd < g.get(v, INF):
                g[v] = nd
                parent[v] = u
                heapq.heappush(heap, (nd, v))
            if v in other_g and g.get(v, INF) + other_g[v] < mu:
                mu, meet = g[v] + other_g[v], v
        max_frontier = max(max_frontier, len(fwd[3]) + len(bwd[3]))

    if meet is None:
        return make_result(NAME, "not_found", [], sg, budget, max_frontier)
    # start → meet (forward parent), তারপর meet → goal (backward parent মানে goal এর দিকে পরের node)
    path = reconstruct(fwd[1], meet)
    node = bwd[1][meet]
    while node is not None:
        path.append(node)
        node = bwd[1][node]
    return make_result(NAME, "found", path, sg, budget, max_frontier)
