"""Cost engine: প্রতিটা factor আলাদা করে, হাতে বানানো ছোট graph এ।"""
import math

import pytest

from app.cost import edge_factors, in_band, rain_factor, risk_band, to_minutes, traffic_factor
from app.scenario import Profile, Scenario
from tests.conftest import edge_data, make_sg, tiny_osm_graph

INF = math.inf

# A=1 — B=2 — C=3 পূর্ব দিকে (~100 m করে), আর D=4 অনেক দূরে (~5 km)
COORDS = {1: (23.75, 90.400), 2: (23.75, 90.401), 3: (23.75, 90.402), 4: (23.80, 90.400)}


def factors(w, data, u=1, v=2, extra_edges=None, **scenario):
    edges = {(u, v): data, **(extra_edges or {})}
    g = tiny_osm_graph(edges, COORDS)
    _, ctx = make_sg(g, w, **scenario)
    return edge_factors(u, v, g.edges[u, v, 0], ctx)


class TestTime:
    def test_band_wraps_midnight(self):
        assert in_band(to_minutes("23:30"), "22:00", "05:00")
        assert in_band(to_minutes("04:59"), "22:00", "05:00")
        assert not in_band(to_minutes("05:00"), "22:00", "05:00")

    def test_traffic_bands_cover_every_minute_once(self, w):
        for t in range(24 * 60):
            assert sum(in_band(t, b["from"], b["to"]) for b in w["traffic_bands"]) == 1, t

    def test_risk_bands_cover_every_minute_once(self, w):
        for t in range(24 * 60):
            assert sum(in_band(t, s, e) for s, e in w["risk_bands"].values()) == 1, t

    @pytest.mark.parametrize("time,band", [("02:59", "night"), ("03:00", "predawn"),
                                           ("06:00", "day"), ("18:59", "day"), ("19:00", "night")])
    def test_risk_band_edges(self, w, time, band):
        assert risk_band(time, w) == band


class TestTraffic:
    def test_main_peak(self, w):
        assert traffic_factor("17:30", "TUE", "main", w) == 5.0

    def test_local_scaled(self, w):
        assert traffic_factor("17:30", "TUE", "local", w) == 3.0     # 1 + 4 × 0.5

    def test_weekend_scaled(self, w):
        assert traffic_factor("17:30", "FRI", "main", w) == 3.0
        assert traffic_factor("17:30", "FRI", "local", w) == 2.0     # local আর weekend দুটোই

    def test_night(self, w):
        assert traffic_factor("23:00", "TUE", "main", w) == 1.1


class TestRain:
    @pytest.mark.parametrize("mm,expected", [(0, 1.0), (10, 1.3), (25, 1.3), (25.1, 3.0),
                                             (60, 3.0), (60.1, INF)])
    def test_bands(self, w, mm, expected):
        assert rain_factor(mm, 0, True, w) == expected

    def test_only_hotspots(self, w):
        assert rain_factor(100, 0, False, w) == 1.0

    def test_recovery_window(self, w):
        assert rain_factor(40, 3, True, w) == 3.0                    # থামার ৩ ঘণ্টা পর্যন্ত
        assert rain_factor(40, 3.5, True, w) == 1.0

    def test_flooded_edge_is_impassable(self, w):
        f = factors(w, edge_data(flood_hotspot=True), rain_mm=70)
        assert f["cost_min"] == INF and f["reason"] == "flooded"


class TestEdgeCost:
    def test_base_time(self, w):
        # 1 km, 30 km/h, রাত ১১টা main road: 2 মিনিট × 1.1
        f = factors(w, edge_data(), time="23:00")
        assert f["base_min"] == pytest.approx(2.0)
        assert f["cost_min"] == pytest.approx(2.2)

    def test_blocked_node_is_impassable(self, w):
        f = factors(w, edge_data(), blocked_nodes=[2])
        assert f["cost_min"] == INF and f["reason"] == "blocked"

    def test_spillover_near_blockade(self, w):
        # 1→2 edge, বন্ধ node 3 প্রায় ১০০ m দূরে (spillover_radius এর ভেতরে)
        f = factors(w, edge_data(), blocked_nodes=[3], extra_edges={(2, 3): edge_data()}, time="23:00")
        assert f["f_traffic"] == pytest.approx(1.1 * w["blockade_spillover"])

    def test_no_spillover_far_away(self, w):
        f = factors(w, edge_data(), blocked_nodes=[4], extra_edges={(3, 4): edge_data()}, time="23:00")
        assert f["f_traffic"] == pytest.approx(1.1)

    def test_work_zone_both_directions(self, w):
        f = factors(w, edge_data(), work_zone_edges=[(2, 1)])
        assert f["f_work"] == w["work_zone_factor"]

    def test_uncertainty_and_beta(self, w):
        # meeting (β = 1), blockade-prone edge (U = 1): সময় দ্বিগুণ
        plain = factors(w, edge_data(), profile="meeting")
        prone = factors(w, edge_data(blockade_prone=True), profile="meeting")
        assert prone["U"] == 1.0
        assert prone["cost_min"] == pytest.approx(2 * plain["cost_min"])

    def test_uncertainty_monsoon_flood(self, w):
        assert factors(w, edge_data(flood_hotspot=True), month=7)["U"] == 0.5
        assert factors(w, edge_data(flood_hotspot=True), month=1)["U"] == 0.0
        assert factors(w, edge_data(flood_hotspot=True, blockade_prone=True), month=7)["U"] == 1.0

    def test_risk_term(self, w):
        # night_solo, ভোররাত, crime hotspot, ৫০০ m: λ·R·L/L_ref = 5 × 5 × 1 = 25 মিনিট
        plain = factors(w, edge_data(length_m=500), time="04:00", profile="night_solo")
        risky = factors(w, edge_data(length_m=500, crime_hotspot=True), time="04:00", profile="night_solo")
        assert risky["R"] == 5
        assert risky["cost_min"] - plain["cost_min"] == pytest.approx(25.0)

    def test_risk_independent_of_edge_split(self, w):
        whole = factors(w, edge_data(length_m=800, crime_hotspot=True, accident_hotspot=True), time="20:00")
        half = factors(w, edge_data(length_m=400, crime_hotspot=True, accident_hotspot=True), time="20:00")
        assert 2 * half["cost_min"] == pytest.approx(whole["cost_min"])


class TestProfiles:
    def test_lambda_loaded_as_lam(self, w):
        assert Profile.from_weights("night_solo", w).lam == 5.0

    def test_unknown_profile(self, w):
        with pytest.raises(ValueError):
            Profile.from_weights("rocket", w)

    @pytest.mark.parametrize("time,expected", [("12:00", 1.5), ("17:30", 5.0), ("23:00", 1.0)])
    def test_ambulance_gridlock_rule(self, w, time, expected):
        # দুপুর 3 → 1.5; peak 5 ≥ threshold, সুবিধা নেই; রাত 1.1 → 1.0 (১ এর নিচে না)
        assert factors(w, edge_data(), time=time, profile="ambulance")["f_traffic"] == expected

    def test_ambulance_avoids_flooding(self, w):
        amb = factors(w, edge_data(flood_hotspot=True), rain_mm=40, profile="ambulance")
        gen = factors(w, edge_data(flood_hotspot=True), rain_mm=40, profile="general")
        assert amb["cost_min"] == INF
        assert gen["f_rain"] == 3.0 and gen["cost_min"] < INF

    def test_ambulance_work_zone_extra(self, w):
        f = factors(w, edge_data(), work_zone_edges=[(1, 2)], profile="ambulance")
        assert f["f_work"] == w["work_zone_factor"] * w["profiles"]["ambulance"]["work_zone_extra"]

    def test_bus_truck_terminal(self, w):
        bus = factors(w, edge_data(terminal_zone=True), profile="bus_truck")
        gen = factors(w, edge_data(terminal_zone=True), profile="general")
        assert bus["f_work"] == w["profiles"]["bus_truck"]["terminal_factor"]
        assert gen["f_work"] == 1.0


class TestScenarioValidation:
    @pytest.mark.parametrize("kwargs", [{"time": "24:00"}, {"time": "7:30"}, {"day": "MONDAY"},
                                        {"month": 13}, {"rain_mm": -1}])
    def test_rejects_bad_input(self, kwargs):
        with pytest.raises(ValueError):
            Scenario(**{"time": "12:00", "day": "TUE", "month": 1, **kwargs})
