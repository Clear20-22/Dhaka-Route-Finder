"""ঢাকার আসল graph এ: admissibility, consistency, optimality আর বাদ পড়া edge (docs/SPEC.md ১১)।"""
import heapq
import random

import pytest

from app.config import load_hotspots
from app.cost import CostContext, build_search_graph, edge_factors, make_heuristic
from app.graph_store import nearest_node
from app.scenario import Scenario
from app.search import ALGORITHMS
from app.search.base import INF, SearchLimits

SEED = 42
TOL = 1e-6
PROFILES = ["general", "ambulance", "meeting", "night_solo", "bus_truck"]


def scenarios(g) -> dict[str, dict]:
    """PROBLEM_STATEMENT.md এর চারটা scenario।"""
    blockade = [h for h in load_hotspots() if h["id"] in ("blockade-shahbagh", "blockade-paltan")]
    blocked = [nearest_node(g, h["lat"], h["lng"]) for h in blockade]
    base = {"time": "12:00", "day": "TUE", "month": 7}
    return {
        "normal": base,
        "peak": {**base, "time": "17:30"},
        "heavy_rain": {**base, "rain_mm": 70},
        "procession": {**base, "blocked_nodes": blocked},
    }


@pytest.fixture(scope="module")
def built(real_graph, w):
    """(scenario, profile) → (SearchGraph, CostContext); প্রতিটা একবার বানানো।"""
    out = {}
    for name, sc in scenarios(real_graph).items():
        for profile in PROFILES:
            ctx = CostContext.build(real_graph, Scenario(**sc, profile=profile), w)
            out[(name, profile)] = (build_search_graph(real_graph, ctx), ctx)
    return out


def cost_to_goal(sg, goal) -> dict[int, float]:
    """Goal থেকে উল্টো দিকে Dijkstra: প্রতিটা node থেকে goal এর আসল সর্বনিম্ন cost।"""
    dist = {goal: 0.0}
    heap = [(0.0, goal)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for x, c in sg.pred[u]:
            if d + c < dist.get(x, INF):
                dist[x] = d + c
                heapq.heappush(heap, (d + c, x))
    return dist


def test_factor_bounds_on_every_edge(real_graph, built):
    """F ≥ 1, U ∈ [0, 1], R ≥ 0: heuristic এর admissibility এর ভিত্তি।"""
    for (_, _), (sg, ctx) in built.items():
        for u, v, k, data in real_graph.edges(keys=True, data=True):
            f = edge_factors(u, v, data, ctx)
            if f["cost_min"] == INF:
                continue
            assert f["f_traffic"] >= 1 and f["f_rain"] >= 1 and f["f_work"] >= 1
            assert 0 <= f["U"] <= 1 and f["R"] >= 0


def test_heuristic_rate_at_least_free_flow(built):
    """Scenario-aware rate কখনো free-flow (L / v_max) এর চেয়ে ঢিলা না।"""
    for (name, profile), (sg, _) in built.items():
        assert sg.min_cost_per_km >= 60 / sg.v_max_kmh - TOL, (name, profile)


def test_admissibility(built):
    """h(n) ≤ আসল cost-to-goal, প্রতিটা scenario × profile এ ৫টা random goal এর জন্য সব node এ।"""
    rng = random.Random(SEED)
    pairs = 0
    for (name, profile), (sg, _) in built.items():
        nodes = sorted(sg.succ)
        for goal in rng.sample(nodes, 5):
            h = make_heuristic(sg, goal)
            for n, d in cost_to_goal(sg, goal).items():
                assert h(n) <= d + TOL, (name, profile, n, goal)
                pairs += 1
    assert pairs >= 1000


def test_consistency(built):
    """h(u) ≤ cost(u, v) + h(v), সব edge এ।"""
    rng = random.Random(SEED)
    for (name, profile), (sg, _) in built.items():
        goal = rng.choice(sorted(sg.succ))
        h = make_heuristic(sg, goal)
        for (u, v), (c, _, _) in sg.edges.items():
            assert h(u) <= c + h(v) + TOL, (name, profile, u, v)


def random_pairs(built, n):
    rng = random.Random(SEED)
    keys = sorted(built)
    for _ in range(n):
        key = rng.choice(keys)
        sg, _ = built[key]
        nodes = sorted(sg.succ)
        yield key, sg, rng.choice(nodes), rng.choice(nodes)


def test_optimal_algorithms_agree(built, w):
    """২০০টা random pair এ UCS, A* আর Bidirectional এর cost সমান।"""
    limits = SearchLimits.from_weights(w)
    for key, sg, s, t in random_pairs(built, 200):
        h = make_heuristic(sg, t)
        results = {a: ALGORITHMS[a](sg, s, t, h, limits) for a in ("ucs", "astar", "bidirectional")}
        statuses = {r.status for r in results.values()}
        assert len(statuses) == 1, (key, s, t, statuses)
        if "found" in statuses:
            ucs = results["ucs"].cost_min
            for a, r in results.items():
                assert r.cost_min == pytest.approx(ucs, abs=TOL), (key, s, t, a)


def test_bfs_has_fewest_edges(built, w):
    limits = SearchLimits.from_weights(w)
    for key, sg, s, t in random_pairs(built, 30):
        h = make_heuristic(sg, t)
        bfs = ALGORITHMS["bfs"](sg, s, t, h, limits)
        for a in ("dfs", "ucs", "greedy", "astar", "bidirectional"):
            r = ALGORITHMS[a](sg, s, t, h, limits)
            if r.status == "found":
                assert len(bfs.path) <= len(r.path), (key, a)


def test_no_path_uses_impassable_edge(real_graph, built, w):
    """অবরোধ বা ডুবে যাওয়া edge কোনো algorithm এর path এ নেই।"""
    limits = SearchLimits.from_weights(w)
    for key, sg, s, t in random_pairs(built, 20):
        if key[0] not in ("procession", "heavy_rain"):
            continue
        _, ctx = built[key]
        h = make_heuristic(sg, t)
        for a, fn in ALGORITHMS.items():
            r = fn(sg, s, t, h, limits)
            for u, v in zip(r.path, r.path[1:]):
                data = real_graph.edges[u, v, sg.edges[(u, v)][2]]
                assert edge_factors(u, v, data, ctx)["cost_min"] < INF, (key, a, u, v)
                assert u not in ctx.blocked and v not in ctx.blocked


def test_heavy_rain_closes_flood_hotspots(real_graph, built):
    sg, _ = built[("heavy_rain", "general")]
    for (u, v), (_, _, k) in sg.edges.items():
        assert not real_graph.edges[u, v, k]["flood_hotspot"]


def test_limit_on_real_graph(built):
    sg, _ = built[("normal", "general")]
    rng = random.Random(SEED)
    nodes = sorted(sg.succ)
    s, t = rng.choice(nodes), rng.choice(nodes)
    r = ALGORITHMS["ucs"](sg, s, t, make_heuristic(sg, t), SearchLimits(max_expanded=10))
    assert r.status == "limit_reached" and r.nodes_expanded == 10
