"""Iterative Deepening: depth 0 থেকে ids_max_depth পর্যন্ত depth-limited DFS।

প্রতি iteration এ শুধু বর্তমান path এর ভেতরে cycle check হয় (global visited set নেই), তাই memory
কম লাগে কিন্তু একই node বারবার expand হয়। nodes_expanded সব iteration এর যোগফল।
"""
from app.search.base import Budget, Heuristic, SearchGraph, SearchLimits, SearchResult, make_result

NAME = "ids"


def search(sg: SearchGraph, start: int, goal: int, h: Heuristic, limits: SearchLimits) -> SearchResult:
    budget = Budget(limits)
    max_frontier = 1
    if start == goal:
        return make_result(NAME, "found", [start], sg, budget, max_frontier)

    for limit in range(1, limits.ids_max_depth + 1):
        if reason := budget.stop_reason():
            return make_result(NAME, reason, [], sg, budget, max_frontier)
        budget.expand(start)
        path = [start]
        on_path = {start}
        stack = [iter(sg.succ[start])]                      # প্রতিটা depth এ বাকি থাকা neighbor
        cutoff = False
        while stack:
            nxt = next(stack[-1], None)
            if nxt is None:                                 # এই node এর সব neighbor শেষ, পিছিয়ে যাও
                stack.pop()
                on_path.discard(path.pop())
                continue
            v = nxt[0]
            if v in on_path:                                # path এর ভেতরে cycle
                continue
            if v == goal:
                return make_result(NAME, "found", path + [v], sg, budget, max_frontier)
            if len(path) == limit:                          # v এর depth = limit, আর নামা যাবে না
                cutoff = True
                continue
            if reason := budget.stop_reason():
                return make_result(NAME, reason, [], sg, budget, max_frontier)
            budget.expand(v)
            path.append(v)
            on_path.add(v)
            stack.append(iter(sg.succ[v]))
            max_frontier = max(max_frontier, len(stack))
        if not cutoff:                                      # depth এর কারণে কিছু বাদ পড়েনি, তবু goal নেই
            return make_result(NAME, "not_found", [], sg, budget, max_frontier)
    return make_result(NAME, "limit_reached", [], sg, budget, max_frontier)
