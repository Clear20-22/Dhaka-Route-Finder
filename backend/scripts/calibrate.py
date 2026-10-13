"""Calibration টেবিল (docs/SPEC.md ১১): model এর travel time বনাম Google Maps।

experiments.yaml এর calibration.routes এ google_min বসিয়ে চালাও:
backend/ থেকে `.venv/bin/python -m scripts.calibrate`
Model এর সময় = সাধারণ যাত্রীর A* route এর T এর যোগফল (risk আর uncertainty penalty ছাড়া, কারণ
Google Maps শুধু সময় দেখায়)। ফল: results/calibration.csv
"""
from app.config import load_weights
from app.cost import CostContext, build_search_graph, edge_breakdown, make_heuristic
from app.graph_store import load_graph, nearest_node
from app.scenario import Scenario
from app.search import ALGORITHMS
from app.search.base import SearchLimits
from scripts.run_experiments import RESULTS_DIR, load_experiments, write_csv


def travel_minutes(breakdown: list[dict]) -> float:
    return sum(e["base_min"] * e["f_traffic"] * e["f_rain"] * e["f_work"] for e in breakdown)


def main() -> None:
    w, cfg, g = load_weights(), load_experiments(), load_graph()
    cal = cfg["calibration"]
    coords = {r["name"]: r for r in cfg["fixed_routes"]}
    limits = SearchLimits.from_weights(w)
    rows = []
    for item in cal["routes"]:
        r = coords[item["route"]]
        s, t = nearest_node(g, *r["start"]), nearest_node(g, *r["goal"])
        ctx = CostContext.build(g, Scenario(time=item["time"], day=item["day"], month=cal["month"]), w)
        sg = build_search_graph(g, ctx)
        res = ALGORITHMS["astar"](sg, s, t, make_heuristic(sg, t), limits)
        model = travel_minutes(edge_breakdown(g, sg, res.path, ctx))
        google = item.get("google_min")
        rows.append({
            "route": item["route"], "day": item["day"], "time": item["time"],
            "distance_km": round(res.distance_m / 1000, 2),
            "google_min": google if google is not None else "",
            "model_min": round(model, 1),
            "diff_pct": round((model - google) / google * 100, 1) if google else "",
        })

    write_csv(RESULTS_DIR / "calibration.csv", rows)
    print(f"{'route':<36}{'day':<5}{'time':<7}{'km':>6}{'google':>8}{'model':>8}{'diff %':>8}")
    for r in rows:
        print(f"{r['route']:<36}{r['day']:<5}{r['time']:<7}{r['distance_km']:>6}{str(r['google_min']):>8}"
              f"{r['model_min']:>8}{str(r['diff_pct']):>8}")
    diffs = [abs(r["diff_pct"]) for r in rows if r["diff_pct"] != ""]
    if not diffs:
        print("\nexperiments.yaml এ google_min এখনও খালি; Google Maps এ ওই দিন ও সময়ের সময় বসিয়ে আবার চালাও।")
        return
    mean = sum(diffs) / len(diffs)
    verdict = "ঠিক আছে" if mean <= cal["max_mean_error_pct"] else "weights.yaml এর traffic_bands ঠিক করে আবার চালাও"
    print(f"\nগড় পার্থক্য {mean:.1f}% (সীমা {cal['max_mean_error_pct']}%): {verdict}")


if __name__ == "__main__":
    main()
