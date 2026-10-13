"""API: request/response schema, validation আর replanning (docs/SPEC.md ৮, ১০, ১১)।"""
import networkx as nx
import pytest
from fastapi.testclient import TestClient

from app.geo import haversine_m
from app.main import create_app
from scripts.prepare_graph import annotate

#   4 (residential ঘুরপথ)
#  / \
# 1 — 2 — 3 (primary)       5 আলাদা, কোনো রাস্তা নেই
# 2 → 3 একটা জলাবদ্ধতা hotspot
COORDS = {1: (23.750, 90.400), 2: (23.750, 90.405), 3: (23.750, 90.410),
          4: (23.755, 90.405), 5: (23.700, 90.300)}
ROADS = [(1, 2, "primary"), (2, 3, "primary"), (1, 4, "residential"), (4, 3, "residential")]
SCENARIO = {"time": "12:00", "day": "TUE", "month": 1}


def latlng(n):
    return {"lat": COORDS[n][0], "lng": COORDS[n][1]}


@pytest.fixture(scope="module")
def client(w):
    g = nx.MultiDiGraph(crs="epsg:4326")
    for n, (lat, lng) in COORDS.items():
        g.add_node(n, y=lat, x=lng)
    for u, v, hw in ROADS:
        length = float(haversine_m(*COORDS[u], *COORDS[v])) * 1.05
        g.add_edge(u, v, length=length, highway=hw)
        g.add_edge(v, u, length=length, highway=hw, name="Test Road")
    annotate(g, w)
    g.edges[2, 3, 0]["flood_hotspot"] = True
    with TestClient(create_app(g=g, w=w, hotspots=[{"id": "x"}])) as c:
        yield c


def search(client, start=1, goal=3, algorithms=("ucs", "astar", "bfs"), **scenario):
    return client.post("/api/search", json={
        "start": latlng(start), "goal": latlng(goal), "algorithms": list(algorithms),
        "scenario": {**SCENARIO, **scenario}})


def replan(client, remaining, goal=3, **scenario):
    return client.post("/api/replan", json={
        "current_node": remaining[0], "goal": latlng(goal), "remaining_path": remaining,
        "scenario": {**SCENARIO, **scenario}})


class TestGetEndpoints:
    def test_health(self, client):
        assert client.get("/api/health").json()["status"] == "ok"

    def test_meta(self, client, w):
        m = client.get("/api/graph/meta").json()
        assert m["nodes"] == 5 and m["edges"] == 8
        assert m["v_max_kmh"] == w["road_speeds_kmh"]["primary"]
        assert m["bounds"]["south"] == 23.700 and m["bounds"]["east"] == 90.410

    def test_hotspots(self, client):
        assert client.get("/api/hotspots").json() == {"hotspots": [{"id": "x"}]}

    def test_nearest_node(self, client):
        r = client.get("/api/nearest-node", params={"lat": 23.7501, "lng": 90.4049}).json()
        assert r["node"] == 2 and r["distance_m"] < 20

    def test_nearest_edge(self, client):
        # 1 আর 4 এর মাঝামাঝি, ঘুরপথের রাস্তার উপর
        r = client.get("/api/nearest-edge", params={"lat": 23.7524, "lng": 90.4026}).json()
        assert {r["u"], r["v"]} == {1, 4}
        assert len(r["coords"]) >= 2

    def test_nearest_node_validates(self, client):
        assert client.get("/api/nearest-node", params={"lat": 123, "lng": 90}).status_code == 422

    def test_weights_json_safe(self, client):
        w = client.get("/api/config/weights").json()
        assert w["rain_bands"][-1]["max_mm"] is None          # .inf → null


class TestSearch:
    def test_response_shape(self, client):
        body = search(client).json()
        assert body["start"]["node"] == 1 and body["goal"]["node"] == 3
        assert [r["algorithm"] for r in body["results"]] == ["ucs", "astar", "bfs"]
        r = body["results"][0]
        assert r["status"] == "found" and r["path_nodes"] == [1, 2, 3]
        assert r["path"][0] == list(COORDS[1])
        assert {"from", "to", "f_traffic", "f_rain", "f_work", "U", "R", "cost_min", "highway"} <= set(r["path_edges"][0])
        assert sum(e["cost_min"] for e in r["path_edges"]) == pytest.approx(r["cost_min"])
        assert len(r["explored"]) == r["nodes_expanded"]
        assert body["warnings"] == []

    def test_explored_can_be_skipped(self, client):
        body = client.post("/api/search", json={
            "start": latlng(1), "goal": latlng(3), "algorithms": ["ucs"], "scenario": SCENARIO,
            "include_explored": False}).json()
        assert body["results"][0]["explored"] == []

    def test_blocked_node_reroutes(self, client):
        r = search(client, blocked_nodes=[2]).json()["results"][0]
        assert r["path_nodes"] == [1, 4, 3]

    def test_not_found_is_null_cost_with_warning(self, client):
        body = search(client, goal=5, algorithms=["astar"]).json()
        r = body["results"][0]
        assert r["status"] == "not_found" and r["cost_min"] is None and r["path"] == []
        assert any("astar" in msg for msg in body["warnings"])

    def test_far_click_warns(self, client):
        body = client.post("/api/search", json={
            "start": {"lat": 23.80, "lng": 90.40}, "goal": latlng(3), "algorithms": ["ucs"],
            "scenario": SCENARIO}).json()
        assert any("দূরে" in msg for msg in body["warnings"])

    def test_duplicate_algorithms_run_once(self, client):
        assert len(search(client, algorithms=["ucs", "ucs"]).json()["results"]) == 1

    @pytest.mark.parametrize("bad", [{"time": "25:00"}, {"day": "MONDAY"}, {"month": 0},
                                     {"rain_mm": -5}, {"profile": "rocket"}, {"blocked_nodes": [999]},
                                     {"work_zone_edges": [[1, 3]]}])
    def test_rejects_bad_scenario(self, client, bad):
        assert search(client, **bad).status_code == 422

    def test_rejects_unknown_algorithm(self, client):
        assert search(client, algorithms=["dijkstra"]).status_code == 422

    def test_rejects_empty_algorithms(self, client):
        assert search(client, algorithms=[]).status_code == 422


class TestReplan:
    def test_blocked_node_on_path(self, client):
        body = replan(client, [1, 2, 3], blocked_nodes=[2]).json()
        assert body["changed"] is True and body["reason"] == "blocked_node_on_path"
        assert body["old_remaining_cost_min"] is None
        assert body["result"]["path_nodes"] == [1, 4, 3]

    def test_flooded_edge_on_path(self, client):
        # কোনো node বন্ধ না, কিন্তু ৭০ mm বৃষ্টিতে 2 → 3 ডুবে গেছে
        body = replan(client, [1, 2, 3], rain_mm=70).json()
        assert body["changed"] is True and body["reason"] == "impassable_edge_on_path"
        assert body["result"]["path_nodes"] == [1, 4, 3]

    def test_work_zone_keeps_route_if_still_best(self, client):
        # খোঁড়াখুঁড়িতে 1 → 2 ধীর, তবু ঘুরপথের চেয়ে ভালো
        body = replan(client, [1, 2, 3], work_zone_edges=[[1, 2]]).json()
        assert body["changed"] is False and body["reason"] == "no_change"
        assert body["old_remaining_cost_min"] > replan(client, [1, 2, 3]).json()["old_remaining_cost_min"]

    def test_better_route_found(self, client):
        body = replan(client, [1, 4, 3]).json()
        assert body["changed"] is True and body["reason"] == "better_route_found"
        assert body["new_cost_min"] < body["old_remaining_cost_min"]
        assert body["result"]["path_nodes"] == [1, 2, 3]

    def test_no_change(self, client):
        body = replan(client, [1, 2, 3]).json()
        assert body["changed"] is False and body["reason"] == "no_change"
        assert body["new_cost_min"] == pytest.approx(body["old_remaining_cost_min"])

    def test_no_route(self, client):
        body = replan(client, [1, 2, 3], blocked_nodes=[3]).json()
        assert body["changed"] is False and body["reason"] == "no_route"
        assert body["warnings"]

    def test_path_must_start_at_current_node(self, client):
        r = client.post("/api/replan", json={
            "current_node": 1, "goal": latlng(3), "remaining_path": [2, 3], "scenario": SCENARIO})
        assert r.status_code == 422

    def test_path_edges_must_exist(self, client):
        assert replan(client, [1, 3]).status_code == 422


@pytest.fixture(scope="module")
def real_client(real_graph, w):
    from app.config import load_hotspots
    with TestClient(create_app(g=real_graph, w=w, hotspots=load_hotspots())) as c:
        yield c


class TestRealGraph:
    """SPEC ৮ এর উদাহরণ request, আসল ঢাকার graph এ।"""

    def test_spec_example(self, real_client):
        body = real_client.post("/api/search", json={
            "start": {"lat": 23.8069, "lng": 90.3687}, "goal": {"lat": 23.7259, "lng": 90.3976},
            "algorithms": ["astar", "ucs", "greedy", "bfs"],
            "scenario": {"time": "17:30", "day": "SUN", "month": 7, "rain_mm": 40, "hours_since_rain": 0,
                         "profile": "ambulance", "blocked_nodes": [], "work_zone_edges": []},
            "include_explored": True}).json()
        res = {r["algorithm"]: r for r in body["results"]}
        assert all(r["status"] == "found" for r in res.values())
        assert res["astar"]["cost_min"] == pytest.approx(res["ucs"]["cost_min"])
        assert res["greedy"]["cost_min"] >= res["astar"]["cost_min"]
        assert res["astar"]["nodes_expanded"] < res["ucs"]["nodes_expanded"]
        for r in res.values():
            assert sum(e["cost_min"] for e in r["path_edges"]) == pytest.approx(r["cost_min"])

    def test_replan_after_blockade_midway(self, real_client):
        scenario = {"time": "17:30", "day": "SUN", "month": 7, "profile": "general"}
        first = real_client.post("/api/search", json={
            "start": {"lat": 23.8069, "lng": 90.3687}, "goal": {"lat": 23.7259, "lng": 90.3976},
            "algorithms": ["astar"], "scenario": scenario, "include_explored": False}).json()
        path = first["results"][0]["path_nodes"]
        here, ahead = len(path) // 3, path[len(path) // 2]          # এক-তৃতীয়াংশ পথ পার, সামনে অবরোধ
        body = real_client.post("/api/replan", json={
            "current_node": path[here], "goal": {"lat": 23.7259, "lng": 90.3976},
            "remaining_path": path[here:], "scenario": {**scenario, "time": "17:52", "blocked_nodes": [ahead]}
        }).json()
        assert body["changed"] is True and body["reason"] == "blocked_node_on_path"
        assert ahead not in body["result"]["path_nodes"]
        assert body["result"]["path_nodes"][0] == path[here]
