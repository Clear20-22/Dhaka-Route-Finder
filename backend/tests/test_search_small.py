"""সাতটা algorithm, হাতে বানানো graph এ যেখানে সঠিক উত্তর জানা।"""
import pytest

from app.cost import make_heuristic
from app.geo import haversine_m
from app.search import ALGORITHMS, OPTIMAL
from app.search.base import INF, SearchGraph, SearchLimits

ALL = sorted(ALGORITHMS)


def sg_from(edges: dict[tuple[int, int], float], coords: dict[int, tuple[float, float]]) -> SearchGraph:
    """সরাসরি cost দেওয়া graph; edge এর length = দুই node এর সরলরেখা দূরত্ব।"""
    succ = {n: [] for n in coords}
    pred = {n: [] for n in coords}
    for (u, v), c in edges.items():
        succ[u].append((v, c))
        pred[v].append((u, c))
    for adj in (succ, pred):
        for lst in adj.values():
            lst.sort()
    lengths = {(u, v): float(haversine_m(*coords[u], *coords[v])) for u, v in edges}
    return SearchGraph(succ=succ, pred=pred, edges={k: (c, lengths[k], 0) for k, c in edges.items()},
                       coords=coords, v_max_kmh=60.0)


#   S=1 ──(10)── G=4            সরাসরি পথ: ১টা edge, cost 10
#    │                           ঘুরপথ:     ৩টা edge, cost 3
#   (1)── 2 ──(1)── 3 ──(1)── 4
#   5 হলো একটা dead end, শুধু ঢোকা যায়
COORDS = {1: (23.70, 90.40), 2: (23.70, 90.41), 3: (23.70, 90.42), 4: (23.70, 90.43),
          5: (23.71, 90.40), 6: (23.60, 90.40)}
EDGES = {(1, 4): 10.0, (1, 2): 1.0, (2, 3): 1.0, (3, 4): 1.0, (2, 5): 1.0, (4, 1): 1.0}


@pytest.fixture
def sg():
    return sg_from(EDGES, COORDS)


def run(name, sg, start, goal, limits=None):
    return ALGORITHMS[name](sg, start, goal, make_heuristic(sg, goal), limits or SearchLimits())


@pytest.mark.parametrize("name", sorted(OPTIMAL))
def test_optimal_algorithms_find_cheapest(sg, name):
    r = run(name, sg, 1, 4)
    assert r.status == "found"
    assert r.path == [1, 2, 3, 4]
    assert r.cost_min == pytest.approx(3.0)


@pytest.mark.parametrize("name", ["bfs", "ids"])
def test_bfs_ids_find_fewest_edges(sg, name):
    r = run(name, sg, 1, 4)
    assert r.path == [1, 4]
    assert r.cost_min == pytest.approx(10.0)                  # cost একই edge_cost দিয়ে


@pytest.mark.parametrize("name", ALL)
def test_path_is_valid(sg, name):
    r = run(name, sg, 1, 4)
    assert r.path[0] == 1 and r.path[-1] == 4
    assert all((u, v) in sg.edges for u, v in zip(r.path, r.path[1:]))
    assert r.cost_min == pytest.approx(sg.path_cost(r.path))


@pytest.mark.parametrize("name", ALL)
def test_start_equals_goal(sg, name):
    r = run(name, sg, 2, 2)
    assert r.status == "found" and r.path == [2] and r.cost_min == 0


@pytest.mark.parametrize("name", ALL)
def test_unreachable(sg, name):
    r = run(name, sg, 1, 6)                                    # 6 এ কোনো edge নেই
    assert r.status == "not_found"
    assert r.path == [] and r.cost_min == INF


@pytest.mark.parametrize("name", ALL)
def test_respects_one_way(sg, name):
    # 5 এ ঢোকা যায়, বের হওয়া যায় না
    assert run(name, sg, 5, 1).status == "not_found"


@pytest.mark.parametrize("name", ALL)
def test_expansion_limit(name):
    chain = {(i, i + 1): 1.0 for i in range(50)}
    coords = {i: (23.7, 90.40 + i * 0.001) for i in range(51)}
    r = run(name, sg_from(chain, coords), 0, 50, SearchLimits(max_expanded=5))
    assert r.status == "limit_reached"
    assert r.nodes_expanded == 5


@pytest.mark.parametrize("name", ALL)
def test_timeout(sg, name):
    assert run(name, sg, 1, 4, SearchLimits(timeout_ms=-1)).status == "timeout"


def test_ids_depth_limit():
    chain = {(i, i + 1): 1.0 for i in range(10)}
    coords = {i: (23.7, 90.40 + i * 0.001) for i in range(11)}
    assert run("ids", sg_from(chain, coords), 0, 10, SearchLimits(ids_max_depth=5)).status == "limit_reached"
    assert run("ids", sg_from(chain, coords), 0, 10, SearchLimits(ids_max_depth=10)).status == "found"


def test_explored_trace_capped_but_count_real():
    chain = {(i, i + 1): 1.0 for i in range(50)}
    coords = {i: (23.7, 90.40 + i * 0.001) for i in range(51)}
    r = run("ucs", sg_from(chain, coords), 0, 50, SearchLimits(trace_cap=10))
    assert len(r.explored) == 10 and r.nodes_expanded == 50


def test_dfs_deterministic(sg):
    assert run("dfs", sg, 1, 4).path == run("dfs", sg, 1, 4).path


def test_astar_expands_fewer_than_ucs():
    # সমান cost এর grid, goal একই সারিতে: সরলরেখা = আসল পথ, তাই A* সোজা goal এর দিকে যায়।
    # (কোণাকুণি goal এ সিঁড়ির মত পথ সরলরেখার চেয়ে অনেক লম্বা, তখন A* প্রায় সব ঘাঁটে।)
    n = 15
    coords, edges = {}, {}
    for i in range(n):
        for j in range(n):
            coords[i * n + j] = (23.70 + i * 0.001, 90.40 + j * 0.001)
    for i in range(n):
        for j in range(n):
            for di, dj in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                a, b = i + di, j + dj
                if 0 <= a < n and 0 <= b < n:
                    edges[(i * n + j, a * n + b)] = 1.0       # ~১০০ m, ১ মিনিট
    sg = sg_from(edges, coords)
    goal = n - 1
    ucs, astar = run("ucs", sg, 0, goal), run("astar", sg, 0, goal)
    assert astar.cost_min == pytest.approx(ucs.cost_min)
    assert astar.nodes_expanded < ucs.nodes_expanded
