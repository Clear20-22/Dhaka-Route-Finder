"""
GREEDY vs OPTIMAL DISPATCH - the experiment quoted in the README (no internet needed)

Makes random cases of 4 fires close together (all within about 2 km), so they compete for
the same fire stations, and plans each case with both strategies:
    greedy  : incidents in priority order, each takes its nearest free units
    optimal : minimum-cost flow (smallest total of priority x arrival minutes)
and counts how often the optimal plan is better, and by how much.

Usage (from the project root folder):
    python3 scripts/dispatch_experiment.py               # 40 cases, seed 1
    python3 scripts/dispatch_experiment.py --cases 100 --seed 7
"""

import argparse
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.cost_engine import CostEngine          # noqa: E402
from backend.dispatch import StationRegistry, plan_dispatch   # noqa: E402
from backend.graph_data import ROAD_GRAPH           # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Compare greedy and optimal emergency dispatch")
    parser.add_argument("--cases", type=int, default=40)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    engine = CostEngine(ROAD_GRAPH.edges)
    stations = StationRegistry(ROAD_GRAPH)

    better, gains = 0, []
    for _ in range(args.cases):
        # A centre inside the city, then 4 fires up to ~1 km from it (so at most ~2 km apart)
        lat, lng = rng.uniform(23.72, 23.86), rng.uniform(90.36, 90.45)
        fires = []
        for k in range(4):
            r, a = rng.uniform(0, 0.009), rng.uniform(0, 2 * math.pi)
            fires.append({"id": str(k), "lat": lat + r * math.cos(a), "lng": lng + r * math.sin(a),
                          "type": "fire", "severity": rng.randint(1, 3)})
        plan = plan_dispatch(ROAD_GRAPH, engine, stations, fires, "optimal", with_trace=False)
        greedy, optimal = plan["comparison"]["greedy"], plan["comparison"]["optimal"]
        if (optimal["missingPriority"] < greedy["missingPriority"]
                or optimal["weightedMin"] < greedy["weightedMin"] - 0.005):
            better += 1
            if greedy["weightedMin"] > 0:
                gains.append((greedy["weightedMin"] - optimal["weightedMin"]) / greedy["weightedMin"] * 100.0)

    print(f"{args.cases} cases of 4 fires within ~2 km (seed {args.seed}):")
    print(f"  optimal plan better than greedy in {better} cases, equal in {args.cases - better}")
    if gains:
        print(f"  when better: on average {sum(gains) / len(gains):.1f}% lower total "
              f"(priority x minutes), at most {max(gains):.1f}%")


if __name__ == "__main__":
    main()
