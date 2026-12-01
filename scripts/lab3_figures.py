"""
LAB 3 FIGURES — the four required screenshots, the re-routing GIF, the folium HTML map and the
architecture diagram for the report. The LIVE view of the same episodes is the web UI
("♟️ Adversarial (Lab 3)" mode). Maps are drawn in (longitude, latitude) with the aspect ratio
corrected for Dhaka's latitude.
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import animation, patheffects
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle

ALGO_LABEL = {"minimax": "Minimax", "alphabeta": "Alpha-Beta", "mcts": "MCTS"}
ALGO_COLOR = {"minimax": "#2563eb", "alphabeta": "#16a34a", "mcts": "#d97706"}
DISRUPTION_STYLE = {   # colour, marker, label
    "block": ("#dc2626", "X", "blocked road"),
    "congestion": ("#ea580c", "^", "congestion increased"),
    "waterlogging": ("#0284c7", "v", "waterlogging increased"),
    "false_info": ("#c026d3", "D", "false information"),
}
ASPECT = 1 / math.cos(math.radians(23.75))
PATH_COLOR = "#4c1d95"
DPI = 170
WATER_LEVEL = 0.5            # waterlogging above this gets the blue overlay


# ------------------------------------------------------------------------------------------
# small map helpers
# ------------------------------------------------------------------------------------------
def _lines(net, roads: Sequence[int]) -> List[np.ndarray]:
    return [np.array([(lon, lat) for lat, lon in net.geometry[r]]) for r in roads]


def _path_xy(net, nodes: Sequence[int]) -> np.ndarray:
    """Polyline of a node path following the real road curves."""
    pts: List[Tuple[float, float]] = []
    for a, b in zip(nodes, nodes[1:]):
        road = next(r for y, r in net.adj[a] if y == b)
        curve = net.geometry[road] if net.road_u[road] == a else list(reversed(net.geometry[road]))
        pts.extend((lon, lat) for lat, lon in (curve if not pts else curve[1:]))
    if not pts and nodes:
        pts = [(net.lon[nodes[0]], net.lat[nodes[0]])]
    return np.array(pts)


def _box(net, nodes: Sequence[int], margin_km: float = 0.45, aspect: float = 1.15) -> Tuple[float, float, float, float]:
    """Bounding box of `nodes` plus a margin, widened to `aspect` (width/height in km) so maps fill the figure."""
    km_lon, km_lat = 111.32 * math.cos(math.radians(23.75)), 110.57
    lons = [net.lon[n] for n in nodes]
    lats = [net.lat[n] for n in nodes]
    cx, cy = (min(lons) + max(lons)) / 2, (min(lats) + max(lats)) / 2
    w = (max(lons) - min(lons)) * km_lon + 2 * margin_km
    h = (max(lats) - min(lats)) * km_lat + 2 * margin_km
    w, h = max(w, h * aspect), max(h, w / aspect)
    return cx - w / 2 / km_lon, cx + w / 2 / km_lon, cy - h / 2 / km_lat, cy + h / 2 / km_lat


def _roads_in(net, box) -> List[int]:
    lon0, lon1, lat0, lat1 = box
    mid_lon = (np.asarray(net.lon)[net.road_u] + np.asarray(net.lon)[net.road_v]) / 2
    mid_lat = (np.asarray(net.lat)[net.road_u] + np.asarray(net.lat)[net.road_v]) / 2
    inside = (mid_lon >= lon0) & (mid_lon <= lon1) & (mid_lat >= lat0) & (mid_lat <= lat1)
    return np.nonzero(inside)[0].tolist()


def _setup_map_axes(ax, box) -> None:
    ax.set_xlim(box[0], box[1])
    ax.set_ylim(box[2], box[3])
    ax.set_aspect(ASPECT)
    ax.set_xlabel("longitude (°E)")
    ax.set_ylabel("latitude (°N)")
    ax.tick_params(labelsize=7)
    ax.set_facecolor("#fbfbfb")


def _draw_base(ax, net, roads, color="#d4d4d8", lw=0.6, z=1) -> None:
    ax.add_collection(LineCollection(_lines(net, roads), colors=color, linewidths=lw, zorder=z))


def _draw_path(ax, net, nodes, color=PATH_COLOR, lw=4.0, z=6, dashed=False, label=None) -> None:
    xy = _path_xy(net, nodes)
    style = dict(color=color, lw=lw, zorder=z, solid_capstyle="round", label=label)
    if dashed:
        style.update(ls=(0, (4, 2.5)), dash_capstyle="round")
    line, = ax.plot(xy[:, 0], xy[:, 1], **style)
    line.set_path_effects([patheffects.Stroke(linewidth=lw + 2.5, foreground="white"), patheffects.Normal()])


def _draw_endpoints(ax, net, start, goal, hospitals, box) -> None:
    lon0, lon1, lat0, lat1 = box
    hx = [net.lon[n] for _, n in hospitals if lon0 <= net.lon[n] <= lon1 and lat0 <= net.lat[n] <= lat1]
    hy = [net.lat[n] for _, n in hospitals if lon0 <= net.lon[n] <= lon1 and lat0 <= net.lat[n] <= lat1]
    ax.scatter(hx, hy, marker="P", s=95, c="#1d4ed8", edgecolors="white", linewidths=0.8, zorder=8, label="hospital")
    ax.scatter([net.lon[start]], [net.lat[start]], s=190, c="#16a34a", edgecolors="white", linewidths=1.5,
               zorder=9, label="start (incident)")
    ax.scatter([net.lon[goal]], [net.lat[goal]], marker="*", s=480, c="#dc2626", edgecolors="white",
               linewidths=1.2, zorder=9, label="destination (hospital)")


def _water_overlay(ax, net, world, roads) -> None:
    wet = [r for r in roads if world.base_attr[r][1] >= WATER_LEVEL]
    if wet:
        alphas = [min(0.4, 0.4 * world.base_attr[r][1]) for r in wet]
        colors = [(0.1, 0.45, 0.95, a) for a in alphas]
        ax.add_collection(LineCollection(_lines(net, wet), colors=colors, linewidths=6, zorder=2,
                                         capstyle="round"))


# ------------------------------------------------------------------------------------------
# 01 - normal routing
# ------------------------------------------------------------------------------------------
def plot_normal_routing(setup, ep, path_out: str, depth: int, rollouts: int) -> str:
    net, world = setup.net, setup.worlds[ep.scenario]
    box = _box(net, ep.path + list(ep.initial_plan))
    roads = _roads_in(net, box)
    fig, ax = plt.subplots(figsize=(10.5, 9))
    _setup_map_axes(ax, box)
    _draw_base(ax, net, roads)
    _water_overlay(ax, net, world, roads)
    cong = np.array([world.base_attr[r][0] for r in roads])
    widths = [2.4 if net.highway[r].split("_")[0] in ("trunk", "primary", "secondary", "motorway") else 1.1 for r in roads]
    lc = LineCollection(_lines(net, roads), cmap="RdYlGn_r", norm=matplotlib.colors.Normalize(0, 1),
                        linewidths=widths, zorder=3, alpha=0.9)
    lc.set_array(cong)
    ax.add_collection(lc)
    cb = fig.colorbar(lc, ax=ax, fraction=0.035, pad=0.02)
    cb.set_label("congestion (0 = free, 1 = gridlock)")
    _draw_path(ax, net, ep.path, label="chosen path")
    _draw_endpoints(ax, net, ep.start, ep.goal, net.hospitals, box)
    algo = ALGO_LABEL[ep.algorithm] + (f" (depth {depth})" if ep.algorithm != "mcts" else f" ({rollouts} simulations)")
    ax.set_title(f"Normal routing — {algo} · scenario: {ep.scenario}\n"
                 f"total TRUE cost {ep.true_cost:.2f} · {ep.length_km:.2f} km · {len(ep.roads)} road segments · "
                 f"undisturbed optimum {ep.optimal_cost:.2f}", fontsize=12, fontweight="bold")
    handles, labels = ax.get_legend_handles_labels()
    handles.append(Line2D([], [], color=(0.1, 0.45, 0.95, 0.4), lw=6))
    labels.append(f"waterlogged (≥ {WATER_LEVEL})")
    ax.legend(handles, labels, loc="upper left", fontsize=8.5, framealpha=0.92)
    _inset_overview(fig, ax, net, box)
    fig.tight_layout()
    fig.savefig(path_out, dpi=DPI)
    plt.close(fig)
    return path_out


def _inset_overview(fig, ax, net, box) -> None:
    """Small map of the whole Lab 2 network (light gray) with the zoomed area in red."""
    ins = ax.inset_axes([0.775, 0.015, 0.22, 0.30])
    major = [r for r in range(net.n_roads) if net.highway[r] not in ("residential", "living_street", "unclassified")]
    ins.add_collection(LineCollection(_lines(net, major), colors="#a1a1aa", linewidths=0.25))
    ins.add_patch(Rectangle((box[0], box[2]), box[1] - box[0], box[3] - box[2], fill=False, ec="#dc2626", lw=1.4))
    ins.set_xlim(min(net.lon), max(net.lon))
    ins.set_ylim(min(net.lat), max(net.lat))
    ins.set_aspect(ASPECT)
    ins.set_xticks([])
    ins.set_yticks([])
    ins.set_facecolor("white")
    ins.set_title(f"Lab 2 network ({net.n_nodes:,} nodes)", fontsize=7)


# ------------------------------------------------------------------------------------------
# 02 - disruption and re-routing
# ------------------------------------------------------------------------------------------
def pick_disruption_episode(episodes) -> Any:
    """
    The most telling episode for figure 2 and the GIF: a block, false information and a re-route
    caused by revealing the truth; Alpha-Beta preferred, then more kinds of disruption.
    """
    def score(e):
        kinds = {d["type"] for d in e.disruptions}
        revealed = any(r["cause"] == "revealed true state" for r in e.reroutes)
        return ("block" in kinds) + ("false_info" in kinds) + revealed, e.algorithm == "alphabeta", len(kinds)
    return max(episodes, key=score)


def _draw_episode_layers(ax, net, ep, box, annotate: bool) -> None:
    """Planned vs travelled path, disruptions and re-route points (used by the map and its zoom)."""
    _draw_base(ax, net, _roads_in(net, box), color="#cbd5e1", lw=0.7)
    # travelled path first (wide), the original plan dashed ON TOP: where both agree you see the
    # dashes on the purple line, where they split the dashed line runs alone
    _draw_path(ax, net, ep.path, color=PATH_COLOR, lw=5.0, z=5, label="actually travelled path")
    _draw_path(ax, net, ep.initial_plan, color="#f97316", lw=2.2, z=6, dashed=True,
               label="originally planned path (step 0)")
    offsets = [(-150, 25), (-150, -35), (50, -45), (55, 40), (70, 5), (-90, 0)]
    for i, d in enumerate(ep.disruptions):
        color, marker, _ = DISRUPTION_STYLE[d["type"]]
        xy = _lines(net, [d["road"]])[0]
        ax.plot(xy[:, 0], xy[:, 1], color=color, lw=5.5, zorder=7, solid_capstyle="round")
        mx, my = xy[len(xy) // 2]
        ax.scatter([mx], [my], marker=marker, s=170, c=color, edgecolors="white", linewidths=1.2, zorder=10)
        if annotate:
            label = {"false_info": "false info"}.get(d["type"], d["type"])
            ax.annotate(f"step {d['step']}: {label}", (mx, my), xytext=offsets[i % len(offsets)],
                        textcoords="offset points", fontsize=9, fontweight="bold", color=color, zorder=11,
                        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec=color, lw=1.2),
                        arrowprops=dict(arrowstyle="-|>", color=color, lw=1.3))
    if ep.reroutes:
        ax.scatter([net.lon[r["node"]] for r in ep.reroutes], [net.lat[r["node"]] for r in ep.reroutes],
                   marker="o", s=55, facecolors="#fde047", edgecolors="#713f12", linewidths=1.1,
                   zorder=9, label="re-route event")


def plot_disruption_reroute(setup, ep, path_out: str) -> str:
    net = setup.net
    box = _box(net, ep.path + list(ep.initial_plan), 0.35)
    fig, ax = plt.subplots(figsize=(10.5, 9))
    _setup_map_axes(ax, box)
    _draw_episode_layers(ax, net, ep, box, annotate=False)
    _draw_endpoints(ax, net, ep.start, ep.goal, net.hospitals, box)
    handles, labels = ax.get_legend_handles_labels()
    for kind in sorted({d["type"] for d in ep.disruptions}):
        color, marker, text = DISRUPTION_STYLE[kind]
        handles.append(Line2D([], [], color=color, lw=4, marker=marker, markersize=9, markeredgecolor="white"))
        labels.append(text)
    ax.legend(handles, labels, loc="upper right", fontsize=8.5, framealpha=0.93)

    # Zoom on where the action is: the disrupted roads and the junctions where it re-routed
    if ep.disruptions:
        focus = [net.road_u[d["road"]] for d in ep.disruptions] + [net.road_v[d["road"]] for d in ep.disruptions]
        focus += [r["node"] for r in ep.reroutes if r["step"] <= max(d["step"] for d in ep.disruptions) + 3]
        zoom = _box(net, focus, 0.12, aspect=1.0)
        ins = ax.inset_axes([0.015, 0.015, 0.47, 0.47])
        _setup_map_axes(ins, zoom)
        ins.set_xticks([])
        ins.set_yticks([])
        ins.set_xlabel("")
        ins.set_ylabel("")
        _draw_episode_layers(ins, net, ep, zoom, annotate=True)
        _draw_endpoints(ins, net, ep.start, ep.goal, [], zoom)
        ins.set_title("zoom: where the disruptions happened", fontsize=8.5, pad=3)
        for spine in ins.spines.values():
            spine.set_edgecolor("#7c3aed")
            spine.set_linewidth(1.6)
        ax.indicate_inset_zoom(ins, edgecolor="#7c3aed", lw=1.2)
    ax.set_title(f"Disruption & re-routing — {ALGO_LABEL[ep.algorithm]} · scenario: {ep.scenario}\n"
                 f"{len(ep.disruptions)} disruptions, {len(ep.reroutes)} re-routes · TRUE cost {ep.true_cost:.2f} "
                 f"(undisturbed optimum {ep.optimal_cost:.2f}) · {ep.length_km:.2f} km",
                 fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path_out, dpi=DPI)
    plt.close(fig)
    return path_out


# ------------------------------------------------------------------------------------------
# 03 - pruning comparison
# ------------------------------------------------------------------------------------------
def plot_pruning(df: pd.DataFrame, path_out: str) -> str:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4), gridspec_kw={"width_ratios": [1.5, 1]})
    x = np.arange(len(df))
    bars = [("minimax_visited", "Minimax: nodes visited", "#2563eb", None),
            ("alphabeta_visited", "Alpha-Beta: nodes visited", "#16a34a", None),
            ("alphabeta_pruned", "Alpha-Beta: branches pruned", "#86efac", "//"),
            ("random_order_visited", "Alpha-Beta, random move order: visited", "#a3a3a3", "..")]
    w = 0.2
    for i, (col, label, color, hatch) in enumerate(bars):
        vals = df[col].clip(lower=1)
        b = ax1.bar(x + (i - 1.5) * w, vals, w, label=label, color=color, hatch=hatch, edgecolor="white")
        for rect, v in zip(b, df[col]):
            ax1.text(rect.get_x() + rect.get_width() / 2, rect.get_height() * 1.08, f"{int(v):,}",
                     ha="center", va="bottom", fontsize=7, rotation=90)
    ax1.set_yscale("log")
    ax1.set_xticks(x, [f"depth {d}" for d in df.depth])
    ax1.set_ylabel("count (log scale)")
    ax1.set_ylim(1, df.minimax_visited.max() * 12)
    ax1.set_title("Nodes visited and pruned (start state, normal scenario)", fontweight="bold")
    ax1.legend(fontsize=8, loc="upper left")
    ax1.grid(axis="y", alpha=0.3, which="both")
    saved = (1 - df.alphabeta_visited / df.minimax_visited) * 100
    for xi, s in zip(x, saved):
        ax1.text(xi, 1.4, f"−{s:.0f}%", ha="center", fontsize=8.5, fontweight="bold", color="#166534")

    ax2.plot(df.depth, df.minimax_time_s * 1000, "o-", color="#2563eb", label="Minimax", lw=2)
    ax2.plot(df.depth, df.alphabeta_time_s * 1000, "s-", color="#16a34a", label="Alpha-Beta (ordered moves)", lw=2)
    ax2.plot(df.depth, df.random_order_time_s * 1000, "^--", color="#737373", label="Alpha-Beta (random order)", lw=1.5)
    ax2.set_yscale("log")
    ax2.set_xlabel("search depth (plies)")
    ax2.set_xticks(df.depth)
    ax2.set_ylabel("execution time (ms, log scale)")
    ax2.set_title("Execution time of one decision", fontweight="bold")
    ax2.grid(alpha=0.3, which="both")
    ax2.legend(fontsize=8.5)
    ok = bool(df.same_value_and_action.all())
    fig.suptitle("Minimax vs Alpha-Beta — " + ("same value and same move at every depth ✓" if ok else "MISMATCH"),
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path_out, dpi=DPI)
    plt.close(fig)
    return path_out


# ------------------------------------------------------------------------------------------
# 04 - scalability and MCTS analysis
# ------------------------------------------------------------------------------------------
def plot_scalability(scal: pd.DataFrame, mstudy: pd.DataFrame, mlayers: pd.DataFrame, path_out: str,
                     full_point: Optional[pd.DataFrame] = None) -> str:
    fig, axes = plt.subplots(2, 2, figsize=(14, 10.5))
    (a, b), (c, d) = axes
    sizes = sorted(scal["size"].unique())
    for algo in ALGO_LABEL:
        sub = scal[scal.algorithm == algo]
        if sub.empty:
            continue
        g = sub.groupby("size")
        a.errorbar(sizes, g.ms_per_decision.mean().reindex(sizes), yerr=g.ms_per_decision.std().reindex(sizes),
                   fmt="o-", capsize=4, lw=2, color=ALGO_COLOR[algo], label=ALGO_LABEL[algo])
        ratio = (sub.path_cost / sub.optimal_cost).groupby(sub["size"])
        same = algo == "minimax" and "alphabeta" in set(scal.algorithm)
        b.errorbar(np.array(sizes) * (0.96 if same else 1.0), ratio.mean().reindex(sizes),
                   yerr=ratio.std().reindex(sizes), fmt="o-", capsize=4, lw=2, color=ALGO_COLOR[algo],
                   label=ALGO_LABEL[algo] + (" (same routes as Alpha-Beta)" if same else ""))
        timeouts = int((sub.status == "timeout").sum())
        if timeouts:
            a.annotate(f"{timeouts} timeout(s)", (sizes[-1], g.ms_per_decision.mean().iloc[-1]), fontsize=8)
    # What DOES grow with the map: building the heuristic (one Dijkstra over the whole graph)
    build = scal.groupby("size").heuristic_build_ms.mean().reindex(sizes)
    bx, by = list(sizes), list(build)
    if full_point is not None and not full_point.empty:
        for _, row in full_point.iterrows():
            a.scatter([row["size"]], [row["ms_per_decision"]], marker="D", s=60, facecolors="none",
                      edgecolors=ALGO_COLOR[row["algorithm"]], linewidths=1.6, zorder=5)
        a.annotate("full Lab 2 network\n(main route, ◇)", (full_point["size"].iloc[0], full_point.ms_per_decision.max()),
                   textcoords="offset points", xytext=(-95, 10), fontsize=8)
        bx.append(int(full_point["size"].iloc[0]))
        by.append(float(full_point["heuristic_build_ms"].iloc[0]))
    a.plot(bx, by, "s--", color="#525252", lw=1.4, label="heuristic set-up: one Dijkstra (ms, once per goal)")
    b.axhline(1.0, color="k", ls="--", lw=1.2, label="undisturbed optimum (= 1)")
    extra = [] if full_point is None or full_point.empty else [int(full_point["size"].iloc[0])]
    for ax, title, ylabel, ticks in (
            (a, "(a) Execution time vs graph size", "time per decision (ms, log)", sizes + extra),
            (b, "(b) Path cost vs graph size", "TRUE path cost ÷ undisturbed optimum (mean ± std, 5 pairs)", sizes)):
        ax.set_xscale("log")
        ax.set_xticks(ticks)
        ax.get_xaxis().set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{int(v):,}"))
        ax.set_xlabel("graph size (nodes, log scale)")
        ax.set_ylabel(ylabel)
        ax.set_title(title, fontweight="bold")
        ax.grid(alpha=0.3, which="both")
        ax.legend(fontsize=8.5, loc="upper left")
    a.set_yscale("log")

    g = mstudy.groupby("simulations")
    sims = list(g.groups)
    xs = np.arange(len(sims))
    c.bar(xs, g.agreement_pct.mean(), yerr=g.agreement_pct.std(), capsize=5, color="#fcd34d", edgecolor="#b45309",
          label="agrees with Alpha-Beta move (%)")
    c.set_ylim(0, 110)
    c.set_ylabel("agreement with Alpha-Beta (%), mean ± std over 5 seeds")
    c.set_xticks(xs, [f"{sim} simulations\n(regret {reg:.2f} %)" for sim, reg in zip(sims, g.regret_pct.mean())])
    c2 = c.twinx()
    c2.errorbar(xs, g.episode_cost.mean(), yerr=g.episode_cost.std(), fmt="o-", color="#7c2d12", capsize=4, lw=2,
                label="TRUE cost of a full episode (normal scenario)")
    c2.set_ylabel("episode path cost (mean ± std)")
    h1, l1 = c.get_legend_handles_labels()
    h2, l2 = c2.get_legend_handles_labels()
    c.legend(h1 + h2, l1 + l2, fontsize=8, loc="upper left")
    c.set_title("(c) MCTS decision quality vs number of rollouts", fontweight="bold")
    c.grid(axis="y", alpha=0.3)

    layer = mlayers.groupby(["simulations", "depth"]).nodes.mean().unstack(fill_value=0)
    depths = [dd for dd in layer.columns if dd > 0]
    width = 0.8 / len(layer.index)
    colors = ["#fde68a", "#f59e0b", "#b45309"]
    for i, n in enumerate(layer.index):
        max_d = int(mstudy[mstudy.simulations == n].max_tree_depth.mean())
        d.bar(np.arange(len(depths)) + (i - (len(layer.index) - 1) / 2) * width, [layer.loc[n, dd] for dd in depths],
              width, color=colors[i % len(colors)], edgecolor="#78350f",
              label=f"{n} simulations (max tree depth ≈ {max_d})")
    d.set_xticks(np.arange(len(depths)), [str(dd) for dd in depths])
    d.set_xlabel("tree depth (plies below the root)")
    d.set_ylabel("nodes created at this depth (mean)")
    d.set_title("(d) MCTS layer expansion and tree depth vs rollouts", fontweight="bold")
    d.legend(fontsize=8.5)
    d.grid(axis="y", alpha=0.3)
    fig.suptitle("Scalability on 200 / 500 / 3,000-node pieces of the Dhaka network, and MCTS analysis",
                 fontsize=14, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path_out, dpi=DPI)
    plt.close(fig)
    return path_out


# ------------------------------------------------------------------------------------------
# 5.2 - animation of live re-routing
# ------------------------------------------------------------------------------------------
def _build_animation(setup, ep):
    net, world = setup.net, setup.worlds[ep.scenario]
    all_nodes = set(ep.path) | set(ep.initial_plan)
    for f in ep.frames:
        all_nodes |= set(f["plan"])
    box = _box(net, list(all_nodes), 0.3)
    roads = _roads_in(net, box)
    fig, ax = plt.subplots(figsize=(8.2, 7.6))
    _setup_map_axes(ax, box)
    _draw_base(ax, net, roads, color="#d4d4d8", lw=0.6)
    _water_overlay(ax, net, world, roads)
    _draw_endpoints(ax, net, ep.start, ep.goal, net.hospitals, box)
    plan_line, = ax.plot([], [], color="#f97316", lw=2.6, ls=(0, (4, 2.5)), zorder=7, label="current plan")
    path_line, = ax.plot([], [], color=PATH_COLOR, lw=3.6, zorder=6, solid_capstyle="round", label="travelled")
    car = ax.scatter([], [], s=230, c="#facc15", edgecolors="#111827", linewidths=1.5, zorder=12, label="ambulance")
    info = ax.text(0.01, 0.99, "", transform=ax.transAxes, va="top", fontsize=9.5, zorder=13,
                   bbox=dict(boxstyle="round", fc="white", ec="#a1a1aa", alpha=0.95))
    ax.legend(loc="lower left", fontsize=8)
    ax.set_title(f"Live re-routing — {ALGO_LABEL[ep.algorithm]} · {ep.scenario}", fontweight="bold")
    drawn: List[Any] = []

    def update(i: int):
        f = ep.frames[i]
        p = _path_xy(net, f["path"])
        path_line.set_data(p[:, 0], p[:, 1])
        q = _path_xy(net, f["plan"])
        plan_line.set_data(q[:, 0], q[:, 1])
        car.set_offsets([[net.lon[f["node"]], net.lat[f["node"]]]])
        if f["disruption"]:
            kind, road = f["disruption"]
            color, marker, _ = DISRUPTION_STYLE[kind]
            xy = _lines(net, [road])[0]
            drawn.append(ax.plot(xy[:, 0], xy[:, 1], color=color, lw=5, zorder=7)[0])
            drawn.append(ax.scatter([xy[len(xy) // 2][0]], [xy[len(xy) // 2][1]], marker=marker, s=150, c=color,
                                    edgecolors="white", zorder=10))
        event = ""
        if f["disruption"]:
            event += f"\n⚠ disruption: {f['disruption'][0]}"
        if f["reroute"]:
            event += f"\n↻ RE-ROUTE ({f['reroute']['cause']})"
        info.set_text(f"step {f['step']} · cost so far {f['cost']:.2f}{event}")
        return [path_line, plan_line, car, info] + drawn

    return fig, animation.FuncAnimation(fig, update, frames=len(ep.frames), interval=350, blit=False, repeat=False)


def animate_episode(setup, ep, gif_path: str) -> str:
    fig, anim = _build_animation(setup, ep)
    anim.save(gif_path, writer=animation.PillowWriter(fps=3), dpi=95)
    plt.close(fig)
    return gif_path


# ------------------------------------------------------------------------------------------
# 5.3 - interactive folium map
# ------------------------------------------------------------------------------------------
def folium_map(setup, ep, html_path: str) -> str:
    import folium
    net, world = setup.net, setup.worlds[ep.scenario]
    box = _box(net, ep.path + list(ep.initial_plan), 0.6)
    roads = _roads_in(net, box)
    m = folium.Map(location=[(box[2] + box[3]) / 2, (box[0] + box[1]) / 2], zoom_start=15, tiles="cartodbpositron")
    cmap = matplotlib.colormaps["RdYlGn_r"]
    layers = {name: folium.FeatureGroup(name=name, show=show) for name, show in
              (("Congestion", True), ("Waterlogging", True), ("Blocked roads", True), ("Disruptions", True),
               ("Planned path (step 0)", True), ("Final path", True), ("Hospitals", True))}
    for r in roads:
        c, wl = world.base_attr[r][0], world.base_attr[r][1]
        pts = [list(p) for p in net.geometry[r]]
        folium.PolyLine(pts, color=matplotlib.colors.to_hex(cmap(c)), weight=3, opacity=0.8,
                        tooltip=f"{net.road_name[r] or net.highway[r]} · congestion {c:.2f}").add_to(layers["Congestion"])
        if wl >= WATER_LEVEL:
            folium.PolyLine(pts, color="#1d6fe8", weight=9, opacity=0.35,
                            tooltip=f"waterlogging {wl:.2f}").add_to(layers["Waterlogging"])
    for r, attr in ep.final_true.data.items():
        if attr[4]:
            folium.PolyLine([list(p) for p in net.geometry[r]], color="#dc2626", weight=8,
                            tooltip="blocked").add_to(layers["Blocked roads"])
    for d in ep.disruptions:
        lat, lon = net.geometry[d["road"]][len(net.geometry[d["road"]]) // 2]
        folium.CircleMarker([lat, lon], radius=8, color=DISRUPTION_STYLE[d["type"]][0], fill=True,
                            popup=f"step {d['step']}: {d['type']}").add_to(layers["Disruptions"])
    folium.PolyLine([[net.lat[n], net.lon[n]] for n in ep.initial_plan], color="#2563eb", weight=4, dash_array="8 6",
                    tooltip="planned at step 0").add_to(layers["Planned path (step 0)"])
    folium.PolyLine([[y, x] for x, y in _path_xy(net, ep.path)], color=PATH_COLOR, weight=6,
                    tooltip=f"travelled · TRUE cost {ep.true_cost:.2f}").add_to(layers["Final path"])
    for name, n in net.hospitals:
        if box[0] <= net.lon[n] <= box[1] and box[2] <= net.lat[n] <= box[3]:
            folium.Marker([net.lat[n], net.lon[n]], tooltip=name,
                          icon=folium.Icon(color="blue", icon="plus")).add_to(layers["Hospitals"])
    folium.Marker([net.lat[ep.start], net.lon[ep.start]], tooltip="start (incident)",
                  icon=folium.Icon(color="green", icon="flag")).add_to(m)
    folium.Marker([net.lat[ep.goal], net.lon[ep.goal]], tooltip="destination hospital",
                  icon=folium.Icon(color="red", icon="star")).add_to(m)
    for layer in layers.values():
        layer.add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)
    m.save(html_path)
    return html_path


# ------------------------------------------------------------------------------------------
# architecture diagram (for the report)
# ------------------------------------------------------------------------------------------
def architecture_diagram(path_out: str) -> str:
    fig, ax = plt.subplots(figsize=(11, 5.2))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 5.7)
    ax.axis("off")
    boxes = {
        "lab2": (0.2, 3.6, 2.4, 1.2, "Lab 2 road graph\nbackend/graph_data.py\nOSM Dhaka, 40,831 nodes", "#e0e7ff"),
        "env": (3.0, 3.1, 3.0, 1.9, "backend/adversarial.py\nCONFIG · attributes · scenarios\ncost function (with safety)\n"
                "TRUE / PERCEIVED overlays\nWorld (Dijkstra + A* h) · RoutingGame\nsimulation · Disruption Agent", "#dcfce7"),
        "alg": (6.5, 3.4, 2.4, 1.4, "backend/algorithms.py\nLab 2: 7 searches\nLab 3: Game interface,\nMinimax · Alpha-Beta · MCTS", "#fef3c7"),
        "main": (3.0, 0.4, 3.0, 2.1, "backend/main.py (FastAPI)\n/api/adversarial/*\n\nfrontend: Leaflet UI\n"
                 "'♟️ Adversarial (Lab 3)' mode\n(live episode on the map)", "#fce7f3"),
        "out": (6.5, 0.4, 4.3, 2.1, "scripts/lab3_experiments.py\nexperiments · CSV logs\n4 screenshots · GIF · HTML map\n"
                "Report PDF (real numbers)", "#e0f2fe"),
    }
    for x, y, w, h, text, color in boxes.values():
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.05", fc=color, ec="#334155", lw=1.3))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=9)
    arrows = [((2.6, 4.2), (3.0, 4.2)), ((6.0, 4.1), (6.5, 4.1)), ((4.5, 3.1), (4.5, 2.5)),
              ((7.7, 3.4), (5.6, 2.5)), ((6.0, 1.45), (6.5, 1.45))]
    for start, end in arrows:
        ax.add_patch(FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=16, lw=1.5, color="#334155"))
    ax.text(5.5, 5.45, "System architecture — Lab 3 adversarial emergency routing", ha="center",
            fontsize=12, fontweight="bold")
    fig.savefig(path_out, dpi=DPI, bbox_inches="tight")
    plt.close(fig)
    return path_out


# ------------------------------------------------------------------------------------------
def full_network_point(setup, episodes) -> Optional[pd.DataFrame]:
    """The main-route episodes on the full Lab 2 network, as extra points for figure 4(a)."""
    normal = [e for e in episodes if e.scenario == "normal"]
    if not normal or "normal" not in setup.build_ms:
        return None
    return pd.DataFrame([{"size": setup.net.n_nodes, "algorithm": e.algorithm,
                          "ms_per_decision": 1000 * e.search_time / max(1, e.decisions),
                          "heuristic_build_ms": setup.build_ms["normal"]} for e in normal])


def make_all(setup, episodes, pruning, mstudy, mlayers, scal, cfg, fig_dir, res_dir) -> Dict[str, str]:
    """Draw everything; returns {name: file path}."""
    normal = [e for e in episodes if e.scenario == "normal"] or list(episodes)
    first = next((e for e in normal if e.algorithm == "alphabeta"), normal[0])
    showcase = pick_disruption_episode(episodes)
    full_point = full_network_point(setup, episodes)
    out = {
        "routing": plot_normal_routing(setup, first, os.path.join(fig_dir, "01_normal_routing.png"),
                                       cfg["depth"], cfg["rollouts"]),
        "disruption": plot_disruption_reroute(setup, showcase, os.path.join(fig_dir, "02_disruption_reroute.png")),
        "pruning": plot_pruning(pruning, os.path.join(fig_dir, "03_pruning_comparison.png")),
        "scalability": plot_scalability(scal, mstudy, mlayers, os.path.join(fig_dir, "04_scalability_graphs.png"),
                                        full_point),
        "architecture": architecture_diagram(os.path.join(fig_dir, "architecture.png")),
    }
    for name in ("routing", "disruption", "pruning", "scalability"):
        print(f"  saved {os.path.relpath(out[name], os.path.dirname(res_dir))}")
    out["gif"] = animate_episode(setup, showcase, os.path.join(res_dir, "rerouting_animation.gif"))
    out["html"] = folium_map(setup, showcase, os.path.join(res_dir, "interactive_map.html"))
    out["showcase"] = f"{ALGO_LABEL[showcase.algorithm]} · {showcase.scenario}"
    print(f"  saved {os.path.relpath(out['gif'], os.path.dirname(res_dir))} (animation of {out['showcase']})")
    print(f"  saved {os.path.relpath(out['html'], os.path.dirname(res_dir))} (toggle the layers top-right)")
    return out
