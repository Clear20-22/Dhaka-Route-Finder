"""
LAB 3 EXPERIMENTS — tables, the 4 screenshots, the GIF, the HTML map and the report PDF.

Everything here uses the SAME backend code as the web app (backend/adversarial.py for the game and
the simulation, backend/algorithms.py for Minimax / Alpha-Beta / MCTS) on the SAME Lab 2 graph.
The live, interactive version is the "♟️ Adversarial (Lab 3)" mode of the web UI (python3 run.py).

    python3 scripts/lab3_experiments.py                    # demo: every algorithm x scenario, figures, report
    python3 scripts/lab3_experiments.py --mode full        # recompute every experiment (ignores cached CSVs)
    python3 scripts/lab3_experiments.py --mode scalability # only the 200 / 500 / 3,000-node experiment
    python3 scripts/lab3_experiments.py --algo alphabeta --scenario heavy_rain --depth 5
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import matplotlib                                     # noqa: E402
matplotlib.use("Agg")                                 # files only: the live view is the web UI
import pandas as pd                                   # noqa: E402
from tabulate import tabulate                         # noqa: E402

from backend.algorithms import alphabeta, mcts, minimax                                     # noqa: E402
from backend.adversarial import (CONFIG, INF, SCENARIOS, Episode, RoadNetwork, RoutingGame, World,  # noqa: E402
                                 ego_subnetwork, generate_attributes, largest_component, load_hospitals,
                                 network_from_road_graph, pruning_study, run_episode, scenario_attributes,
                                 state_on_route)
from backend.graph_data import ROAD_GRAPH                                                   # noqa: E402

RESULTS = os.path.join(ROOT, "results")
FIGURES = os.path.join(RESULTS, "figures")


# ==========================================================================================
# SET-UP: the Lab 2 graph, its attributes, one World per scenario
# ==========================================================================================
@dataclass
class Setup:
    net: RoadNetwork
    base: Any                       # EdgeAttributes of the full network
    start: int
    goal: int
    worlds: Dict[str, World]        # scenario -> World on the full network
    build_ms: Dict[str, float]      # time to build each World (mostly the Dijkstra from the goal)


def build_setup(cfg: Dict[str, Any]) -> Setup:
    t0 = time.perf_counter()
    net = network_from_road_graph(ROAD_GRAPH)
    component = largest_component(net)
    load_hospitals(net)
    base = generate_attributes(net, cfg["seed"])
    start = net.nearest_node(cfg["start"]["lat"], cfg["start"]["lon"])
    goal = net.nearest_node(cfg["goal"]["lat"], cfg["goal"]["lon"])
    worlds, build_ms = {}, {}
    for sc in SCENARIOS:
        attrs = scenario_attributes(net, base, sc, cfg["seed"])
        t1 = time.perf_counter()
        worlds[sc] = World(net, attrs, goal, cfg)
        build_ms[sc] = 1000 * (time.perf_counter() - t1)
    print(f"Network: {net.name} | {net.n_nodes:,} nodes, {net.n_roads:,} two-way roads | largest strongly "
          f"connected component: {len(component):,} nodes | {len(net.hospitals)} hospitals | "
          f"{time.perf_counter() - t0:.1f} s")
    print(f"Start: {cfg['start']['name']} (node {start})  ->  Goal: {cfg['goal']['name']} (node {goal})")
    print(f"Cost: edge_cost = length_km x (1 + {cfg['alpha']}*congestion + {cfg['beta']}*waterlogging + "
          f"{cfg['gamma']}*damage + {cfg['delta']}*(1 - safety)) [+ {cfg['safety_hard_penalty']} x length_km "
          f"if safety < {cfg['safety_threshold']}], infinity if blocked\n")
    return Setup(net, base, start, goal, worlds, build_ms)


# ==========================================================================================
# EXPERIMENT A — every algorithm x every scenario (same seed, same start/goal)
# ==========================================================================================
def run_comparison(setup: Setup, algos: Sequence[str], scenarios: Sequence[str], cfg: Dict[str, Any]) -> List[Episode]:
    episodes = []
    for sc in scenarios:
        for algo in algos:
            world = setup.worlds[sc]
            world.clear_cache()               # fair timing: nobody profits from another run's cache
            ep = run_episode(world, algo, sc, cfg, setup.start, cfg["seed"])
            episodes.append(ep)
            s = ep.summary()
            print(f"  {sc:<13} {algo:<9} cost {s['path_cost']:>7.3f}  {s['length_km']:.2f} km  "
                  f"{s['steps']:>3} steps  re-routes {s['reroutes']}  disruptions {s['disruption_types']:<28} "
                  f"search {s['search_time_s']:.2f} s  [{s['status']}]")
    return episodes


def save_episode_tables(episodes: Sequence[Episode]) -> pd.DataFrame:
    summary = pd.DataFrame([e.summary() for e in episodes])
    summary.to_csv(os.path.join(RESULTS, "episodes.csv"), index=False)
    pd.DataFrame([{"algorithm": e.algorithm, "scenario": e.scenario, **d} for e in episodes for d in e.disruptions],
                 columns=["algorithm", "scenario", "step", "type", "road", "at_node"]
                 ).to_csv(os.path.join(RESULTS, "disruptions.csv"), index=False)
    pd.DataFrame([{"algorithm": e.algorithm, "scenario": e.scenario, **r} for e in episodes for r in e.reroutes],
                 columns=["algorithm", "scenario", "step", "node", "cause"]
                 ).to_csv(os.path.join(RESULTS, "reroutes.csv"), index=False)
    return summary


# ==========================================================================================
# EXPERIMENT B — Alpha-Beta == Minimax check, and pruning vs depth
# ==========================================================================================
def verify_alphabeta(setup: Setup, depths: Sequence[int], cfg: Dict[str, Any]) -> pd.DataFrame:
    """For identical states and depths, Alpha-Beta must give EXACTLY Minimax's value and move."""
    rows = []
    for sc, world in setup.worlds.items():
        game = RoutingGame(world, cfg)
        base_plan = world.plan(setup.start, world.empty)
        for pos in (0, len(base_plan.nodes) // 2):          # the start, and a state half-way
            state = state_on_route(game, base_plan, pos)
            for d in depths:
                mm = minimax(game, state, d)
                ab = alphabeta(game, state, d)
                same = mm.value == ab.value and mm.best_action == ab.best_action
                rows.append({"scenario": sc, "position": pos, "depth": d,
                             "minimax_value": round(mm.value, 6), "alphabeta_value": round(ab.value, 6),
                             "minimax_action": str(mm.best_action), "alphabeta_action": str(ab.best_action),
                             "minimax_visited": mm.nodes_visited, "alphabeta_visited": ab.nodes_visited,
                             "pruned": ab.nodes_pruned, "equal": same})
                assert same, f"Alpha-Beta differs from Minimax: {sc} pos {pos} depth {d}: {mm} vs {ab}"
    return pd.DataFrame(rows)


def run_pruning(setup: Setup, cfg: Dict[str, Any]) -> pd.DataFrame:
    rows = pruning_study(setup.worlds["normal"], setup.start, cfg["pruning_depths"], cfg)
    for r in rows:
        assert r["same_value_and_action"], f"Alpha-Beta differs from Minimax at depth {r['depth']}"
        print(f"  depth {r['depth']}: Minimax {r['minimax_visited']:>6} nodes {r['minimax_time_s']:6.3f} s | "
              f"Alpha-Beta {r['alphabeta_visited']:>5} nodes ({r['alphabeta_pruned']} pruned) "
              f"{r['alphabeta_time_s']:6.3f} s | random order {r['random_order_visited']:>5} | "
              f"value {r['minimax_value']:.4f} both, move {r['best_action']} both")
    return pd.DataFrame(rows)


# ==========================================================================================
# EXPERIMENT C — MCTS with 50 / 100 / 200 simulations, 5 seeds
# ==========================================================================================
def run_mcts_study(setup: Setup, cfg: Dict[str, Any]) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Decision quality on fixed states along the baseline route:
      agreement = how often MCTS picks the Alpha-Beta (depth `depth`) move
      regret    = how much game value MCTS's move loses against the best move, in % of the
                  remaining cost (each root move valued by Alpha-Beta with depth - 1 below it)
    Plus one full episode per (simulations, seed) for the final TRUE path cost.
    """
    world = setup.worlds["normal"]
    game = RoutingGame(world, cfg)
    base_plan = world.plan(setup.start, world.empty)
    tests = []
    for pos in cfg["mcts_test_positions"]:
        state = state_on_route(game, base_plan, pos)
        value = {a: alphabeta(game, game.apply(state, a), cfg["depth"] - 1).value for a in game.max_actions(state)}
        best = max(value.values())
        tests.append((pos, state, alphabeta(game, state, cfg["depth"]).best_action, value, best, -best - state.g))

    rows, layers = [], []
    for n in cfg["mcts_rollout_counts"]:
        for seed in cfg["mcts_seeds"]:
            agree, regret, ms, size, depth, reward = [], [], [], [], [], []
            per_depth: Dict[int, float] = {}
            for pos, state, ref, value, best, remaining in tests:
                r = mcts(game, state, n, cfg["mcts_c"], cfg["rollout_depth"], seed * 7919 + pos)
                agree.append(float(r.best_action == ref))
                regret.append(100.0 * (best - value[r.best_action]) / remaining)
                ms.append(1000 * r.time_sec)
                size.append(r.tree_size)
                depth.append(r.max_tree_depth)
                reward.append(r.avg_rollout_reward)
                for d, c in r.nodes_per_depth.items():
                    per_depth[d] = per_depth.get(d, 0) + c / len(tests)
            world.clear_cache()
            ep = run_episode(world, "mcts", "normal", dict(cfg, rollouts=n), setup.start, seed)
            rows.append({"simulations": n, "seed": seed, "agreement_pct": 100 * sum(agree) / len(agree),
                         "regret_pct": sum(regret) / len(regret), "ms_per_decision": sum(ms) / len(ms),
                         "tree_size": sum(size) / len(size), "max_tree_depth": max(depth),
                         "avg_rollout_reward": sum(reward) / len(reward), "episode_cost": ep.true_cost,
                         "episode_reroutes": len(ep.reroutes), "episode_status": ep.status})
            layers += [{"simulations": n, "seed": seed, "depth": d, "nodes": c} for d, c in sorted(per_depth.items())]
        sub = pd.DataFrame([r for r in rows if r["simulations"] == n])
        print(f"  {n:>3} simulations: agreement with Alpha-Beta {sub.agreement_pct.mean():5.1f} ± "
              f"{sub.agreement_pct.std():4.1f} %  regret {sub.regret_pct.mean():5.2f} %  tree depth "
              f"{sub.max_tree_depth.mean():.1f}  episode cost {sub.episode_cost.mean():.3f} ± {sub.episode_cost.std():.3f}")
    return pd.DataFrame(rows), pd.DataFrame(layers)


# ==========================================================================================
# EXPERIMENT D — scalability on 200 / 500 / 3,000-node pieces of the same Dhaka network
# ==========================================================================================
def pick_pairs(net: RoadNetwork, count: int, seed: int) -> List[Tuple[int, int, int]]:
    """
    Start-goal pairs of similar RELATIVE difficulty: the goal sits at about half of the largest
    hop distance reachable from the start, so the trip covers a similar share of every graph.
    """
    rng = random.Random(seed)
    pairs = []
    while len(pairs) < count:
        start = rng.randrange(net.n_nodes)
        hops, frontier = {start: 0}, [start]
        while frontier:
            nxt = []
            for x in frontier:
                for y, _ in net.adj[x]:
                    if y not in hops:
                        hops[y] = hops[x] + 1
                        nxt.append(y)
            frontier = nxt
        far = max(hops.values())
        ring = [n for n, h in hops.items() if abs(h - far / 2) <= 1 and n != start]
        if ring:
            goal = rng.choice(ring)
            pairs.append((start, goal, hops[goal]))
    return pairs


def run_scalability(setup: Setup, cfg: Dict[str, Any]) -> pd.DataFrame:
    rows = []
    for size in cfg["scalability_sizes"]:
        if size > setup.net.n_nodes:
            raise SystemExit(f"The Lab 2 network has only {setup.net.n_nodes} nodes (< {size}). Stopping.")
        sub = ego_subnetwork(setup.net, setup.start, size)
        attrs = scenario_attributes(sub, setup.base.subset(sub.parent_road), "normal", cfg["seed"])
        for i, (start, goal, hops) in enumerate(pick_pairs(sub, cfg["scalability_pairs"], cfg["seed"] + size)):
            t0 = time.perf_counter()
            world = World(sub, attrs, goal, cfg)
            build_ms = 1000 * (time.perf_counter() - t0)
            for algo in cfg["algorithms"]:
                world.clear_cache()
                ep = run_episode(world, algo, "normal", cfg, start, cfg["seed"] + i)
                s = ep.summary()
                rows.append({"size": sub.n_nodes, "roads": sub.n_roads, "pair": i, "start": start, "goal": goal,
                             "goal_hops": hops, "algorithm": algo, "status": ep.status,
                             "path_cost": ep.true_cost if ep.status != "timeout" else float("nan"),
                             "optimal_cost": ep.optimal_cost, "steps": s["steps"], "decisions": ep.decisions,
                             "time_s": ep.search_time, "ms_per_decision": s["ms_per_decision"],
                             "nodes_per_decision": ep.nodes_visited / max(1, ep.decisions),
                             "nodes_pruned": ep.nodes_pruned, "max_depth": ep.max_depth,
                             "mcts_tree_size": s["mcts_avg_tree_size"], "mcts_tree_depth": s["mcts_max_tree_depth"],
                             "heuristic_build_ms": build_ms})
        df = pd.DataFrame([r for r in rows if r["size"] == sub.n_nodes])
        line = "  ".join(f"{a}: {df[df.algorithm == a].ms_per_decision.mean():.1f} ms/decision" for a in cfg["algorithms"])
        print(f"  {sub.n_nodes:>5} nodes ({sub.n_roads} roads): {line}  | timeouts {int((df.status == 'timeout').sum())}")
    return pd.DataFrame(rows)


# ==========================================================================================
# TABLES, CACHING, CLI
# ==========================================================================================
def cached(name: str, recompute: bool, compute):
    """Reuse results/<name>.csv unless asked to recompute (or it does not exist yet)."""
    path = os.path.join(RESULTS, f"{name}.csv")
    if not recompute and os.path.exists(path):
        print(f"  (reusing cached {os.path.relpath(path, ROOT)} - run with --mode full to recompute)")
        return pd.read_csv(path)
    df = compute()
    df.to_csv(path, index=False)
    return df


def print_table(title: str, df: pd.DataFrame, cols: Sequence[str]) -> None:
    print(f"\n{title}")
    # astype(object) keeps integer columns as integers in the printed table
    print(tabulate(df[list(cols)].astype(object).values.tolist(), headers=list(cols), tablefmt="github",
                   floatfmt=".3f"))


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AI Lab 3: adversarial emergency routing in Dhaka (experiments)")
    p.add_argument("--mode", choices=["demo", "full", "scalability"], default="demo")
    p.add_argument("--algo", choices=["minimax", "alphabeta", "mcts", "all"], default="all")
    p.add_argument("--scenario", choices=list(SCENARIOS) + ["all"], default="all")
    p.add_argument("--depth", type=int, help=f"Minimax/Alpha-Beta depth in plies (default {CONFIG['depth']})")
    p.add_argument("--rollouts", type=int, help=f"MCTS simulations per move (default {CONFIG['rollouts']})")
    p.add_argument("--seed", type=int, help=f"random seed (default {CONFIG['seed']})")
    p.add_argument("--disruption", choices=["adversarial", "random"], help="Disruption Agent mode")
    p.add_argument("--no-gui", action="store_true", help="do not open the web app afterwards (used by start.sh)")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> None:
    args = parse_args(argv)
    cfg = dict(CONFIG)
    for key in ("depth", "rollouts", "seed"):
        if getattr(args, key) is not None:
            cfg[key] = getattr(args, key)
    if args.disruption:
        cfg["disruption_mode"] = args.disruption
    os.makedirs(FIGURES, exist_ok=True)
    import lab3_figures as figures
    import lab3_report as report

    t_all = time.perf_counter()
    algos = cfg["algorithms"] if args.algo == "all" else [args.algo]
    scenarios = list(SCENARIOS) if args.scenario == "all" else [args.scenario]
    setup = build_setup(cfg)
    full = args.mode == "full"

    if args.mode == "scalability":
        print("Scalability experiment (200 / 500 / 3,000 nodes, same Dhaka network)")
        scal = cached("scalability", True, lambda: run_scalability(setup, cfg))
        mstudy = cached("mcts_rollouts", False, lambda: run_mcts_study(setup, cfg)[0])
        mlayers = cached("mcts_layers", False, lambda: run_mcts_study(setup, cfg)[1])
        figures.plot_scalability(scal, mstudy, mlayers, os.path.join(FIGURES, "04_scalability_graphs.png"))
        print(f"\nSaved results/figures/04_scalability_graphs.png ({time.perf_counter() - t_all:.0f} s)")
        return

    print(f"Simulation: {len(algos)} algorithm(s) x {len(scenarios)} scenario(s), seed {cfg['seed']}, "
          f"depth {cfg['depth']} plies, MCTS {cfg['rollouts']} simulations, disruption agent: "
          f"{cfg['disruption_mode']} (budget {cfg['budget']})")
    episodes = run_comparison(setup, algos, scenarios, cfg)
    complete = args.algo == "all" and args.scenario == "all"
    # A partial run (one algorithm or one scenario) must not overwrite the full result tables
    summary = save_episode_tables(episodes) if complete else pd.DataFrame([e.summary() for e in episodes])
    print_table("RESULTS - same seed, same start and goal (path cost = TRUE cost actually paid)", summary,
                ["algorithm", "scenario", "path_cost", "length_km", "steps", "search_time_s", "ms_per_decision",
                 "nodes_visited", "nodes_pruned", "max_depth", "reroutes", "disruptions", "status"])

    print("\nVerification: Alpha-Beta vs Minimax on identical states (asserted equal)")
    verify = verify_alphabeta(setup, [2, 3, 4], cfg)
    verify.to_csv(os.path.join(RESULTS, "alphabeta_verification.csv"), index=False)
    print_table("", verify, ["scenario", "position", "depth", "minimax_value", "alphabeta_value", "minimax_action",
                             "alphabeta_action", "minimax_visited", "alphabeta_visited", "pruned", "equal"])
    print(f"  -> all {len(verify)} checks passed: same value and same move.")

    print("\nPruning experiment (start state, normal scenario)")
    pruning = cached("pruning", full, lambda: run_pruning(setup, cfg))
    print_table("Minimax vs Alpha-Beta", pruning, ["depth", "minimax_visited", "alphabeta_visited", "alphabeta_pruned",
                                                    "nodes_saved", "random_order_visited", "minimax_time_s",
                                                    "alphabeta_time_s"])
    print("\nMCTS study (50 / 100 / 200 simulations x 5 seeds)")
    if full or not all(os.path.exists(os.path.join(RESULTS, f"{n}.csv")) for n in ("mcts_rollouts", "mcts_layers")):
        mstudy, mlayers = run_mcts_study(setup, cfg)
        mstudy.to_csv(os.path.join(RESULTS, "mcts_rollouts.csv"), index=False)
        mlayers.to_csv(os.path.join(RESULTS, "mcts_layers.csv"), index=False)
    else:
        print("  (reusing cached results/mcts_rollouts.csv - run with --mode full to recompute)")
        mstudy = pd.read_csv(os.path.join(RESULTS, "mcts_rollouts.csv"))
        mlayers = pd.read_csv(os.path.join(RESULTS, "mcts_layers.csv"))
    mcts_table = mstudy.drop(columns=["episode_status"]).groupby("simulations").agg(["mean", "std"])
    cols = ["agreement_pct", "regret_pct", "ms_per_decision", "tree_size", "max_tree_depth", "episode_cost"]
    print(tabulate([[n] + [f"{mcts_table.loc[n, (c, 'mean')]:.2f} ± {mcts_table.loc[n, (c, 'std')]:.2f}" for c in cols]
                    for n in mcts_table.index], headers=["simulations"] + cols, tablefmt="github"))

    print("\nScalability experiment (200 / 500 / 3,000 nodes)")
    scal = cached("scalability", full, lambda: run_scalability(setup, cfg))
    scal_table = scal.groupby(["size", "algorithm"]).agg(
        ms_per_decision=("ms_per_decision", "mean"), path_cost=("path_cost", "mean"),
        nodes_per_decision=("nodes_per_decision", "mean"), max_depth=("max_depth", "max"),
        timeouts=("status", lambda s: int((s == "timeout").sum()))).reset_index()
    print(tabulate(scal_table, headers="keys", tablefmt="github", showindex=False, floatfmt=".2f"))

    print("\nFigures, animation, interactive map")
    figs = figures.make_all(setup, episodes, pruning, mstudy, mlayers, scal, cfg, FIGURES, RESULTS)
    if complete:
        pdf = report.build_report(setup, cfg, summary, verify, pruning, mstudy, mlayers, scal, figs, episodes, RESULTS)
        print(f"\nReport: {os.path.relpath(pdf, ROOT)}")
    else:
        print("\n(partial run: episodes.csv and the report are only rewritten when all algorithms and "
              "all scenarios run)")
    print(f"Done in {time.perf_counter() - t_all:.0f} s. Everything is in results/. "
          f"Live version: python3 run.py -> '♟️ Adversarial (Lab 3)'.")


if __name__ == "__main__":
    main()
