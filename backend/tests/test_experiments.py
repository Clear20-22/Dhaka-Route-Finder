"""Experiment runner আর calibration এর helper।"""
import pytest

from scripts.calibrate import travel_minutes
from scripts.run_experiments import load_experiments, summarize


def row(algorithm, status, ratio, expanded=10, scenario="normal"):
    return {"algorithm": algorithm, "scenario": scenario, "status": status,
            "cost_ratio": ratio, "nodes_expanded": expanded, "max_frontier": 5, "runtime_ms": 1.0}


def test_summary_success_rate_and_medians():
    rows = [row("bfs", "found", 1.2, 10), row("bfs", "found", 1.4, 30), row("bfs", "not_found", "", 50)]
    (s,) = summarize(rows)
    assert s["runs"] == 3
    assert s["success_rate"] == pytest.approx(2 / 3, abs=1e-4)
    assert s["median_cost_ratio"] == pytest.approx(1.3)
    assert s["max_cost_ratio"] == pytest.approx(1.4)
    assert s["median_nodes_expanded"] == 30                    # expansion সব run থেকে, না পাওয়াগুলোও


def test_summary_when_nothing_found():
    (s,) = summarize([row("ids", "limit_reached", "", 300000)])
    assert s["success_rate"] == 0 and s["median_cost_ratio"] == "" and s["max_cost_ratio"] == ""


def test_summary_groups_by_algorithm_and_scenario():
    rows = [row("ucs", "found", 1.0, scenario="peak"), row("ucs", "found", 1.0, scenario="normal"),
            row("astar", "found", 1.0, scenario="peak")]
    assert {(s["algorithm"], s["scenario"]) for s in summarize(rows)} == {("ucs", "peak"), ("ucs", "normal"), ("astar", "peak")}


def test_travel_minutes_excludes_penalties():
    e = {"base_min": 2.0, "f_traffic": 3.0, "f_rain": 1.5, "f_work": 1.0, "U": 1.0, "R": 5.0, "cost_min": 99.0}
    assert travel_minutes([e, e]) == pytest.approx(18.0)


def test_experiment_config_is_consistent(w):
    cfg = load_experiments()
    assert "ucs" in cfg["algorithms"]                          # cost ratio এর ভিত্তি
    assert set(cfg["profiles"]) <= set(w["profiles"])
    names = {r["name"] for r in cfg["fixed_routes"]}
    assert all(c["route"] in names for c in cfg["calibration"]["routes"])
