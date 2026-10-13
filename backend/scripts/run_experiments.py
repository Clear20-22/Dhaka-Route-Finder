"""সব algorithm × scenario × profile × route চালিয়ে CSV (docs/SPEC.md ১১, docs/PROBLEM_STATEMENT.md ৯)।

চালানো: backend/ থেকে `.venv/bin/python -m scripts.run_experiments`
ফল: results/runs.csv (প্রতিটা run এক row), results/summary.csv (algorithm × scenario)
"""
import csv
import random
import statistics
import time
from collections import defaultdict, deque
from pathlib import Path

import yaml

from app.config import BACKEND_DIR, DATA_DIR, load_hotspots, load_weights
from app.cost import CostContext, build_search_graph, make_heuristic
from app.graph_store import load_graph, nearest_node
from app.scenario import Scenario
from app.search import ALGORITHMS
from app.search.base import INF, SearchGraph, SearchLimits

RESULTS_DIR = BACKEND_DIR / "results"
EXPERIMENTS_PATH = DATA_DIR / "experiments.yaml"


def load_experiments(path: Path = EXPERIMENTS_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def scenario_kwargs(g, cfg: dict, name: str) -> dict:
    """experiments.yaml এর scenario থেকে Scenario এর argument; blocked_hotspots → node id।"""
    sc = {**cfg["base_scenario"], **cfg["scenarios"][name]}
    hotspot_ids = sc.pop("blocked_hotspots", [])
    if hotspot_ids:
        by_id = {h["id"]: h for h in load_hotspots()}
        sc["blocked_nodes"] = [nearest_node(g, by_id[i]["lat"], by_id[i]["lng"]) for i in hotspot_ids]
    return sc


def reachable(sg: SearchGraph, s: int, t: int) -> bool:
    """শুধু pair বাছাইয়ের জন্য সাধারণ reachability check, তুলনার অংশ না।"""
    seen, q = {s}, deque([s])
    while q:
        u = q.popleft()
        if u == t:
            return True
        for v, _ in sg.succ[u]:
            if v not in seen:
                seen.add(v)
                q.append(v)
    return False


def pick_routes(g, cfg: dict, graphs: dict) -> tuple[list[dict], int]:
    """নির্দিষ্ট route + seed করা random pair। Random pair সব scenario × profile এ reachable হতে হবে,
    যাতে প্রতিটা তুলনা একই route এ হয়। বাদ পড়া pair এর সংখ্যাও ফেরত দেয়।"""
    routes = [{"route": r["name"], "kind": "fixed",
               "start": nearest_node(g, *r["start"]), "goal": nearest_node(g, *r["goal"])}
              for r in cfg["fixed_routes"]]
    blocked = set().union(*(ctx.blocked for _, ctx in graphs.values()))
    rng = random.Random(cfg["seed"])
    nodes = sorted(g.nodes)
    skipped = 0
    while len(routes) < len(cfg["fixed_routes"]) + cfg["random_pairs"]:
        s, t = rng.choice(nodes), rng.choice(nodes)
        if s == t or s in blocked or t in blocked or not all(reachable(sg, s, t) for sg, _ in graphs.values()):
            skipped += 1
            continue
        routes.append({"route": f"random-{len(routes) - len(cfg['fixed_routes']) + 1:02d}", "kind": "random",
                       "start": s, "goal": t})
    return routes, skipped


def run(g, w: dict, cfg: dict) -> tuple[list[dict], int]:
    graphs = {}
    for sc_name in cfg["scenarios"]:
        kwargs = scenario_kwargs(g, cfg, sc_name)
        for profile in cfg["profiles"]:
            ctx = CostContext.build(g, Scenario(**kwargs, profile=profile), w)
            graphs[(sc_name, profile)] = (build_search_graph(g, ctx), ctx)

    routes, skipped = pick_routes(g, cfg, graphs)
    limits = SearchLimits.from_weights(w)
    total = len(graphs) * len(routes) * len(cfg["algorithms"])
    rows, done, t0 = [], 0, time.perf_counter()
    for (sc_name, profile), (sg, _) in graphs.items():
        for route in routes:
            h = make_heuristic(sg, route["goal"])
            results = {a: ALGORITHMS[a](sg, route["start"], route["goal"], h, limits) for a in cfg["algorithms"]}
            ucs_cost = results["ucs"].cost_min if "ucs" in results else INF
            for a, r in results.items():
                found = r.status == "found"
                rows.append({
                    "scenario": sc_name, "profile": profile, "route": route["route"], "route_kind": route["kind"],
                    "start": route["start"], "goal": route["goal"], "algorithm": a, "status": r.status,
                    "cost_min": round(r.cost_min, 4) if found else "",
                    "cost_ratio": round(r.cost_min / ucs_cost, 6) if found and ucs_cost not in (0, INF) else "",
                    "distance_km": round(r.distance_m / 1000, 4) if found else "",
                    "path_edges": len(r.path) - 1 if found else "",
                    "nodes_expanded": r.nodes_expanded, "max_frontier": r.max_frontier,
                    "runtime_ms": round(r.runtime_ms, 3),
                })
            done += len(results)
        print(f"  {sc_name:<11} {profile:<11} {done:>6}/{total} runs, {time.perf_counter() - t0:5.0f}s", flush=True)
    return rows, skipped


def summarize(rows: list[dict]) -> list[dict]:
    """Algorithm × scenario: success rate আর পাওয়া run গুলোর median।"""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["algorithm"], r["scenario"])].append(r)
    out = []
    for (algo, sc), rs in sorted(groups.items()):
        found = [r for r in rs if r["status"] == "found"]
        med = lambda key, src=found: round(statistics.median(float(r[key]) for r in src), 3) if src else ""  # noqa: E731
        out.append({
            "algorithm": algo, "scenario": sc, "runs": len(rs),
            "success_rate": round(len(found) / len(rs), 4),
            "median_cost_ratio": med("cost_ratio", [r for r in found if r["cost_ratio"] != ""]),
            "max_cost_ratio": round(max(float(r["cost_ratio"]) for r in found if r["cost_ratio"] != ""), 3) if found else "",
            "median_nodes_expanded": med("nodes_expanded", rs),
            "median_max_frontier": med("max_frontier", rs),
            "median_runtime_ms": med("runtime_ms", rs),
        })
    return out


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    w, cfg, g = load_weights(), load_experiments(), load_graph()
    print(f"{len(cfg['scenarios'])} scenario × {len(cfg['profiles'])} profile × "
          f"{len(cfg['fixed_routes']) + cfg['random_pairs']} route × {len(cfg['algorithms'])} algorithm")
    rows, skipped = run(g, w, cfg)
    summary = summarize(rows)
    write_csv(RESULTS_DIR / "runs.csv", rows)
    write_csv(RESULTS_DIR / "summary.csv", summary)
    print(f"Random pair বাদ (কোনো scenario তে পথ নেই বা বন্ধ node): {skipped}")
    print(f"{'algorithm':<14}{'scenario':<12}{'success':>8}{'med ratio':>10}{'med expanded':>14}{'med frontier':>14}{'med ms':>9}")
    for s in summary:
        print(f"{s['algorithm']:<14}{s['scenario']:<12}{s['success_rate']:>8.2f}{str(s['median_cost_ratio']):>10}"
              f"{str(s['median_nodes_expanded']):>14}{str(s['median_max_frontier']):>14}{str(s['median_runtime_ms']):>9}")
    print(f"Saved {RESULTS_DIR / 'runs.csv'} and {RESULTS_DIR / 'summary.csv'}")


if __name__ == "__main__":
    main()
