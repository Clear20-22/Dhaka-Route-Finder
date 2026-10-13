"""Live replanning (docs/SPEC.md ১০): চলার মাঝে scenario বদলালে বাকি path রাখবো না নতুন নেবো।"""
from app.cost import CostContext
from app.search.base import INF, SearchGraph, SearchResult


def remaining_cost(sg: SearchGraph, path: list[int]) -> float:
    """নতুন scenario তে বাকি path এর cost; কোনো edge বন্ধ হলে ∞।"""
    total = 0.0
    for u, v in zip(path, path[1:]):
        if (u, v) not in sg.edges:
            return INF
        total += sg.edges[(u, v)][0]
    return total


def decide(path: list[int], old_cost: float, new: SearchResult, ctx: CostContext,
           min_gain_min: float) -> tuple[bool, str]:
    """(changed, reason)। পুরনো path বন্ধ হলে বা নতুনটা min_gain_min এর বেশি ভালো হলে বদলায়।"""
    if old_cost == INF:
        if new.status != "found":
            return False, "no_route"
        if any(n in ctx.blocked for n in path):
            return True, "blocked_node_on_path"
        return True, "impassable_edge_on_path"
    if new.status == "found" and new.cost_min < old_cost - min_gain_min:
        return True, "better_route_found"
    return False, "no_change"
