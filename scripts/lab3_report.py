"""
LAB 3 REPORT — builds results/Report_<ROLL_NUMBER>.pdf with reportlab from the REAL experiment numbers and the
real figures of this run. Places where the student must add their own interpretation are marked
[TODO: student discussion].
"""
from __future__ import annotations

import datetime as _dt
import os
from typing import Any, Dict, List, Sequence

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

ALGO = {"minimax": "Minimax", "alphabeta": "Alpha-Beta", "mcts": "MCTS"}
TODO = '<font color="#b91c1c"><b>[TODO: student discussion]</b></font>'


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("Body", parent=ss["BodyText"], fontSize=9.5, leading=13))
    ss.add(ParagraphStyle("Small", parent=ss["BodyText"], fontSize=8, leading=10, textColor=colors.HexColor("#475569")))
    ss.add(ParagraphStyle("Formula", parent=ss["BodyText"], fontName="Courier", fontSize=8.6, leading=11.5,
                          backColor=colors.HexColor("#f1f5f9"), borderPadding=5, leftIndent=6, rightIndent=6))
    ss.add(ParagraphStyle("TitleBig", parent=ss["Title"], fontSize=18, leading=23))
    ss.add(ParagraphStyle("Center", parent=ss["BodyText"], alignment=TA_CENTER))
    return ss


def _table(rows: List[List[Any]], widths=None, header=True, font=7.6) -> Table:
    """Every cell becomes a Paragraph, so long text wraps inside its column instead of overflowing."""
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=font, leading=font + 2)
    head = ParagraphStyle("head", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)
    rows = [[Paragraph(str(v), head if header and i == 0 else cell) for v in row] for i, row in enumerate(rows)]
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("FONTSIZE", (0, 0), (-1, -1), font), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                                                     [colors.white, colors.HexColor("#f8fafc")])]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                  ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    t.setStyle(TableStyle(style))
    return t


def _img(path: str, width_cm: float) -> Image:
    from PIL import Image as PILImage
    with PILImage.open(path) as im:
        w, h = im.size
    return Image(path, width=width_cm * cm, height=width_cm * cm * h / w)


def _fmt(x: Any, nd: int = 3) -> str:
    if isinstance(x, float):
        return f"{x:,.{nd}f}"
    if isinstance(x, int):
        return f"{x:,}"
    return str(x)


def build_report(setup, cfg: Dict[str, Any], summary: pd.DataFrame, verify: pd.DataFrame, pruning: pd.DataFrame,
                 mstudy: pd.DataFrame, mlayers: pd.DataFrame, scal: pd.DataFrame, figs: Dict[str, str],
                 episodes: Sequence[Any], out_dir: str) -> str:
    ss = _styles()
    roll = cfg["roll_number"]
    path = os.path.join(out_dir, f"Report_{roll}.pdf")
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                            topMargin=1.6 * cm, bottomMargin=1.6 * cm,
                            title="AI Lab 3 - Adversarial Search & MCTS in Emergency Routing", author=str(roll))
    P = lambda text, style="Body": Paragraph(text, ss[style])          # noqa: E731
    H = lambda text: Paragraph(text, ss["Heading2"])                   # noqa: E731
    H3 = lambda text: Paragraph(text, ss["Heading3"])                  # noqa: E731
    net = setup.net
    story: List[Any] = []

    # ---------------- title ----------------
    story += [Spacer(1, 2.2 * cm),
              P("AI Lab — Assignment 03", "Center"),
              P("Adversarial Search &amp; Monte Carlo Tree Search (MCTS) in Emergency Response Routing "
                "(Dhaka City)", "TitleBig"),
              Spacer(1, 0.6 * cm),
              P(f"Roll number: <b>{roll}</b>", "Center"),
              P(f"Generated automatically on {_dt.date.today():%d %B %Y} from the experiment run "
                f"(seed {cfg['seed']}). Every number and figure in this report comes from that run.", "Center"),
              Spacer(1, 1.0 * cm),
              _img(figs["routing"], 12.5), PageBreak()]

    # ---------------- 1 ----------------
    story += [H("1. Introduction and problem statement"),
              P("An ambulance must drive from an incident at <b>" + cfg["start"]["name"] + "</b> to <b>"
                + cfg["goal"]["name"] + "</b> on the real road network of Dhaka. In Lab 2 the road conditions "
                "were fixed while the route was searched. In Lab 3 the world <i>fights back</i>: a "
                "<b>Disruption Agent</b> can jam or flood the road ahead, close it, or spread <b>false "
                "information</b> that makes a bad road look clear. Routing therefore becomes a two-player, "
                "zero-sum, alternating game: the <b>Emergency Coordinator (MAX)</b> wants the cheapest trip, "
                "the Disruption Agent (MIN) wants it as expensive as possible."),
              P("We formulate this game, solve each decision with <b>Minimax</b>, <b>Alpha-Beta pruning</b> "
                "and <b>Monte Carlo Tree Search (UCT)</b>, run a receding-horizon simulation (search, make one "
                "move, let the adversary act, observe, repeat) under four scenarios, and study pruning, MCTS "
                "rollout counts and scalability on 200 / 500 / 3,000-node pieces of the same network.")]

    # ---------------- 2 ----------------
    story += [H("2. System architecture and the Lab 2 → Lab 3 upgrade"), _img(figs["architecture"], 16.5),
              P(f"<b>One application.</b> Lab 3 is built INTO the Lab 2 application: the same FastAPI backend, the "
                f"same Leaflet web UI (a new '♟️ Adversarial (Lab 3)' mode that plays an episode live on the map), "
                f"and the same OpenStreetMap graph of Dhaka: {net.n_nodes:,} intersections and {net.n_roads:,} roads "
                f"(bbox 23.69–23.90 N, 90.33–90.48 E), stored locally in backend/data (works offline). As in Lab 2 "
                f"every road is two-way (two directed edges); the largest strongly connected component is the whole "
                f"graph ({net.n_nodes:,} nodes), so every node can reach the hospital. {len(net.hospitals)} hospitals "
                f"come from Lab 2's facility list. Roads blocked, flooded or jammed in the Lab 2 map are part of the "
                f"TRUE world in Lab 3 too."),
              _table([["", "Lab 2", "Lab 3"],
                      ["Agents", "one (the router)", "two: Coordinator (MAX) vs Disruption Agent (MIN)"],
                      ["Algorithms", "BFS, DFS, Dijkstra, Greedy, A*, Bidirectional, IDS",
                       "Minimax, Alpha-Beta, MCTS (UCT); A* is reused as the heuristic h(n)"],
                      ["Road state", "fixed while searching", "changes every step; TRUE vs PERCEIVED layers"],
                      ["Edge cost", "travel time (speed, jam, flood, crime)",
                       "length × (1 + congestion, waterlogging, damage, (1 − safety) terms)"],
                      ["Plan", "computed once", "receding horizon: re-planned after every move"],
                      ["Code", "backend/algorithms.py, cost_engine.py, frontend/",
                       "same files + backend/adversarial.py, frontend/js/adversarial.js"],
                      ["Output", "one route", "live episode in the UI, re-routes, CSV, figures, GIF, HTML map"]],
                     widths=[2.6 * cm, 6.0 * cm, 8.4 * cm])]

    # ---------------- 3 ----------------
    story += [H("3. Formulation"),
              H3("3.1 Edge attributes (seed " + str(cfg["seed"]) + ", realistic rather than uniform noise)"),
              P("<b>congestion</b>: by road class (trunk 0.70, primary 0.65, secondary 0.55 … residential 0.20) plus "
                "a Gaussian bump around busy hubs (Farmgate, Karwan Bazar, Shahbag, Motijheel, Gulistan, Mohakhali, "
                "Mirpur 10, Jatrabari) and small noise. <b>waterlogging</b>: Gaussian fall-off (σ = 450 m) around "
                "seven low-lying hotspots (Panthapath/Karwan Bazar, Hatirpool, Shantinagar, Motijheel, Mirpur 10, "
                "Kazipara, Dhanmondi 27) — neighbouring roads flood together. <b>damage</b>: 0 for most roads, "
                "about 5 % damaged (severity ~ Beta(2, 4)). <b>safety</b> (1 = very safe) = 0.95 − speed risk "
                "(clip((speed − 20)/80, 0, 0.45)) − 0.15 for single-lane roads − a road-type risk (trunk/motorway "
                "0.20, primary 0.15, ramps 0.10) − 0.45 at 1 % accident black spots, clipped to [0.05, 1]. "
                "<b>blocked</b>: false at the start; blocks come from the adversary."),
              H3("3.2 Cost function (road safety is an explicit term)"),
              P(f"edge_cost = length_km × (1 + α·congestion + β·waterlogging + γ·damage + δ·(1 − safety))<br/>"
                f"&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;+ length_km × {cfg['safety_hard_penalty']}"
                f" &nbsp;&nbsp;if safety &lt; {cfg['safety_threshold']} (hard penalty)<br/>"
                f"edge_cost = +∞ &nbsp;if blocked<br/>"
                f"α = {cfg['alpha']}, β = {cfg['beta']}, γ = {cfg['gamma']}, δ = {cfg['delta']} (CONFIG in backend/adversarial.py)",
                "Formula"),
              P("Every term is ≥ 0, so edge_cost ≥ length ≥ straight-line distance; the straight-line part of the "
                "heuristic is therefore admissible. Utility for MAX = −(cost already travelled + estimated remaining "
                "cost h(node)); MIN minimises it."),
              H3("3.3 Perceived vs true state"),
              P("Two overlays {road: changed attributes} sit on top of the shared base attributes — the graph is "
                "never copied. The Coordinator plans with the <b>PERCEIVED</b> layer; the cost it actually pays "
                "uses the <b>TRUE</b> layer. Real disruptions (congestion, waterlogging, block) change the true "
                "world and are reported, so both layers change. <b>False information changes only the perceived "
                "layer.</b> On arriving at a junction the truth about its roads is revealed (perceived := true); "
                "if that changes the best plan, a re-route is logged. Inside the search tree the hypothetical moves "
                "are priced with the perceived costs (the Coordinator cannot know more than it believes)."),
              H3("3.4 Game"),
              P(f"<b>State</b>: current node, path so far, accumulated cost, perceived overlay, true overlay, "
                f"remaining disruption budget, cooldown, step count, player to move. "
                f"<b>MAX actions</b>: move to an unvisited neighbour whose road is not blocked (perceived); only the "
                f"top-K = {cfg['top_k']} by (perceived road cost + h(neighbour)) are kept. "
                f"<b>MIN actions</b> on the first M = {cfg['candidate_m']} roads of the Coordinator's best perceived "
                f"path: no_disruption, increase_congestion (+{cfg['disrupt_congestion']}), increase_waterlogging "
                f"(+{cfg['disrupt_waterlogging']}), block (only if the hospital stays reachable), and false_info on "
                f"'bad' roads (true cost ≥ {cfg['false_info_min_badness']}× length) leaving nodes 1..M of that path. "
                f"Budget B = {cfg['budget']} per episode and a cooldown of {cfg['disruption_cooldown']} steps between "
                f"disruptions — the same rule binds the real agent and the search tree. "
                f"<b>Terminal</b>: hospital reached, dead end (penalty {cfg['dead_end_penalty']}) or "
                f"{cfg['max_steps']} steps. <b>Evaluation</b> at the depth limit: −(accumulated cost + h(node)). "
                f"One ply = one move by one player."),
              P("<b>Heuristic h(n)</b>: exact remaining cost under the perceived costs, never through visited "
                "junctions. One Dijkstra from the hospital (roads are two-way, so the reversed graph is the graph) "
                "gives dist_base for the scenario. Under an overlay, h is computed by A* with the admissible and "
                "consistent bound min(dist_base(x), min over roads that look cheaper (a→b): straight(x, a) + c'(a, b) "
                "+ dist_base(b)); if nothing looks cheaper and the old best path is untouched, that path is returned "
                "directly. Results are cached per (node, overlay, visited set).")]

    # ---------------- 4 ----------------
    story += [H("4. Algorithms (backend/algorithms.py, Lab 3 section — they only use the abstract Game interface)"),
              P("<b>Minimax</b>: depth-limited; MAX takes the child with the highest value, MIN the lowest; every "
                "node of the tree is visited and counted, as is the deepest ply."),
              P("<b>Alpha-Beta</b>: identical evaluation and identical, best-first ordered action lists. "
                "α = best value MAX is sure of, β = best value MIN is sure of; when a MAX node reaches ≥ β or a MIN "
                "node ≤ α, the remaining siblings are cut off. <b>nodes_pruned = the number of child branches that "
                "were never entered because of an α or β cut-off</b> (each skipped child counts once). nodes_saved = "
                "minimax_visited − alphabeta_visited. Ties at the root are broken by the first strictly better move "
                "in both algorithms, so they return the same move; this is asserted automatically."),
              P(f"<b>MCTS (two-player UCT)</b>: (1) <i>selection</i> by UCT = mean + C·√(ln N_parent / n_child), "
                f"C = √2; rewards are stored for MAX in [0, 1], at MIN nodes (1 − mean) is used; (2) <i>expansion</i> "
                f"of one untried action per iteration; (3) <i>rollout</i>: MAX ε-greedy toward the goal "
                f"(ε = {cfg['rollout_epsilon']}), MIN disrupts at random with p = {cfg['rollout_disrupt_p']}, at most "
                f"{cfg['rollout_depth']} plies, reward = exp(−(total − root estimate) / ({cfg['mcts_reward_scale']} × root remaining cost)) ∈ [0, 1] "
                f"(1 = as good as expected, 0.37 = a detour costing {int(cfg['mcts_reward_scale'] * 100)} % of the "
                f"remaining trip, ≈ 0 = dead end; "
                f"it never saturates, so a better move keeps a higher reward even close to the goal); "
                f"(4) <i>backpropagation</i> of the reward to the root. Final move: the most "
                f"visited child. Tree depth and the nodes created per depth (layer expansion) are recorded.")]

    # ---------------- 5 ----------------
    cols = ["algorithm", "scenario", "path_cost", "length_km", "search_time_s", "nodes_visited", "nodes_pruned",
            "max_depth", "reroutes", "disruptions", "status"]
    head = ["Algorithm", "Scenario", "Path cost", "km", "Time (s)", "Nodes visited", "Pruned", "Depth",
            "Re-routes", "Disr.", "Status"]
    rows = [head] + [[ALGO.get(r[c], r[c]) if c == "algorithm" else _fmt(r[c], 3 if c != "search_time_s" else 2)
                      for c in cols] for _, r in summary.iterrows()]
    opt = summary.groupby("scenario").optimal_cost.first()
    story += [PageBreak(), H("5. Results: Minimax vs Alpha-Beta vs MCTS in four scenarios"),
              P(f"Same seed ({cfg['seed']}), same start and goal, adversarial Disruption Agent, depth "
                f"{cfg['depth']} plies, MCTS {cfg['rollouts']} simulations per move. Path cost = TRUE cost actually "
                f"paid. Undisturbed optimum per scenario: " +
                ", ".join(f"{sc} {v:.3f}" for sc, v in opt.items()) + "."),
              _table(rows, widths=[1.7 * cm, 2.2 * cm, 1.5 * cm, 1.0 * cm, 1.4 * cm, 1.9 * cm, 1.3 * cm, 1.1 * cm,
                                   1.5 * cm, 1.0 * cm, 1.5 * cm]),
              Spacer(1, 0.3 * cm),
              P("Disruptions per episode (type @ step): " + "; ".join(
                  f"{ALGO[e.algorithm]}/{e.scenario}: " + (", ".join(f"{d['type']}@{d['step']}" for d in e.disruptions)
                                                             or "none") for e in episodes), "Small"),
              Spacer(1, 0.3 * cm),
              H3("Alpha-Beta = Minimax verification"),
              P(f"{len(verify)} automatic checks (every scenario, the start state and a state half-way along the "
                f"route, depths 2–4): <b>{'all equal' if verify.equal.all() else 'MISMATCH'}</b> — same value and same "
                f"best move every time. Example rows:"),
              _table([["Scenario", "Pos.", "Depth", "Minimax value", "Alpha-Beta value", "Move (both)",
                       "Minimax nodes", "Alpha-Beta nodes", "Pruned"]] +
                     [[r.scenario, r.position, r.depth, f"{r.minimax_value:.4f}", f"{r.alphabeta_value:.4f}",
                       r.minimax_action, r.minimax_visited, r.alphabeta_visited, r.pruned]
                      for r in verify.head(8).itertuples()],
                     widths=[2.2 * cm, 1.0 * cm, 1.1 * cm, 2.1 * cm, 2.3 * cm, 2.4 * cm, 2.0 * cm, 2.3 * cm, 1.4 * cm]),
              Spacer(1, 0.3 * cm),
              H3("Pruning vs depth (start state, normal scenario)"),
              _table([["Depth", "Minimax visited", "Alpha-Beta visited", "Pruned branches", "Nodes saved",
                       "Random-order AB visited", "Minimax ms", "Alpha-Beta ms"]] +
                     [[r.depth, f"{r.minimax_visited:,}", f"{r.alphabeta_visited:,}", f"{r.alphabeta_pruned:,}",
                       f"{r.nodes_saved:,}", f"{r.random_order_visited:,}", f"{1000 * r.minimax_time_s:.1f}",
                       f"{1000 * r.alphabeta_time_s:.1f}"] for r in pruning.itertuples()]),
              Spacer(1, 0.3 * cm),
              P("Reading the table: " + TODO + " (e.g. which algorithm paid the least TRUE cost in each scenario and "
                "why; why Minimax and Alpha-Beta always take the same route but differ in nodes and time; how many "
                "re-routes each scenario caused).")]

    # ---------------- 6 ----------------
    g = mstudy.groupby("simulations")
    mrows = [["Simulations", "Agreement with AB (%)", "Regret (%)", "ms / decision", "Tree size", "Max tree depth",
              "Avg rollout reward", "Episode cost"]]
    for n, sub in g:
        ms = lambda c: f"{sub[c].mean():.2f} ± {sub[c].std():.2f}"   # noqa: E731
        mrows.append([n, ms("agreement_pct"), ms("regret_pct"), ms("ms_per_decision"), ms("tree_size"),
                      ms("max_tree_depth"), ms("avg_rollout_reward"), ms("episode_cost")])
    layer = mlayers.groupby(["simulations", "depth"]).nodes.mean().unstack(fill_value=0).round(1)
    lrows = [["Simulations"] + [f"depth {d}" for d in layer.columns]] + \
            [[n] + [f"{v:.1f}" for v in layer.loc[n]] for n in layer.index]
    story += [H("6. MCTS analysis: 50 vs 100 vs 200 rollouts"),
              P(f"Seeds {cfg['mcts_seeds']} (mean ± std). Decision quality is measured on "
                f"{len(cfg['mcts_test_positions'])} fixed states along the baseline route: agreement with the "
                f"Alpha-Beta (depth {cfg['depth']}) move, and regret = game value lost by MCTS's move compared with the "
                f"best move (each root move valued by Alpha-Beta), in % of the remaining cost. Episode cost = TRUE "
                f"cost of a full episode in the normal scenario."),
              _table(mrows, widths=[1.9 * cm, 2.6 * cm, 2.0 * cm, 2.1 * cm, 2.2 * cm, 2.1 * cm, 2.3 * cm, 2.3 * cm]),
              Spacer(1, 0.2 * cm),
              P("Note on regret: it is measured against the Minimax (worst-case) value, while MCTS's rollouts use a "
                "<i>random</i> adversary (p = " + str(cfg["rollout_disrupt_p"]) + "). Where the robust move and the "
                "move that is best on average differ, MCTS picks the latter — e.g. at one test state the move MCTS "
                "prefers is the cheapest route when nobody interferes, but a worst-case adversary can hurt it badly."),
              Spacer(1, 0.25 * cm),
              P("Layer expansion — nodes created at each tree depth (mean over states and seeds):"),
              _table(lrows),
              Spacer(1, 0.25 * cm),
              P("Interpretation: " + TODO + " (e.g. does agreement rise with more rollouts? why does the tree get "
                "deeper but stay narrow — UCT spends its visits on the promising branches; what does the exploration "
                "constant C do?).")]

    # ---------------- 7 ----------------
    st = scal.groupby(["size", "algorithm"]).agg(roads=("roads", "first"), hops=("goal_hops", "mean"),
                                                 ms=("ms_per_decision", "mean"), ms_sd=("ms_per_decision", "std"),
                                                 cost=("path_cost", "mean"), opt=("optimal_cost", "mean"),
                                                 nodes=("nodes_per_decision", "mean"), depth=("max_depth", "max"),
                                                 build=("heuristic_build_ms", "mean"),
                                                 timeouts=("status", lambda s: int((s == "timeout").sum())))
    srows = [["Nodes", "Roads", "Algorithm", "Goal hops", "ms / decision", "Path cost", "Optimum", "Nodes / decision",
              "Max depth", "Dijkstra ms", "Timeouts"]]
    for (size, algo), r in st.iterrows():
        srows.append([f"{size:,}", f"{int(r.roads):,}", ALGO[algo], f"{r.hops:.1f}", f"{r.ms:.2f} ± {r.ms_sd:.2f}",
                      f"{r.cost:.3f}", f"{r.opt:.3f}", f"{r.nodes:.0f}", int(r.depth), f"{r.build:.1f}", int(r.timeouts)])
    story += [H("7. Scalability: 200 / 500 / 3,000 nodes"),
              P(f"Sub-graphs are breadth-first ego-graphs around the incident node of the SAME Dhaka network "
                f"(then the largest strongly connected component), with the same attributes. For each size "
                f"{cfg['scalability_pairs']} start–goal pairs of similar relative difficulty are used (the goal sits "
                f"at about half of the largest hop distance from the start). Per-run timeout "
                f"{cfg['timeout_sec']} s. Main route on the full {net.n_nodes:,}-node network for comparison: "
                + ", ".join(f"{ALGO[r.algorithm]} {r.ms_per_decision:.2f} ms/decision"
                            for r in summary[summary.scenario == "normal"].itertuples()) + "."),
              _table(srows, font=7.2),
              Spacer(1, 0.25 * cm),
              P("The size of the GAME TREE depends on the branching factor (K = " + str(cfg["top_k"]) + " moves for "
                "MAX, up to 3M + M + 1 disruptions for MIN) and on the depth — not on the number of nodes in the "
                "map. What grows with the map is the cost of evaluating one node: the Dijkstra that builds "
                "dist_base visits the whole graph (column 'Dijkstra ms'), and A* repairs get longer when routes are "
                "longer. Hence the time per decision grows only mildly with graph size. " + TODO)]

    # ---------------- 8 ----------------
    story += [PageBreak(), H("8. Annotated screenshots"),
              _img(figs["routing"], 15.5),
              P("Figure 1 — 01_normal_routing.png: roads coloured by congestion (colour bar), blue halo = "
                "waterlogged roads, green = start, red star = destination hospital, blue crosses = hospitals, thick "
                "purple = chosen path. The inset shows the whole Lab 2 network.", "Small"),
              PageBreak(), _img(figs["disruption"], 15.5),
              P(f"Figure 2 — 02_disruption_reroute.png ({figs['showcase']}): dashed blue = path planned at step 0, "
                "solid purple = path actually driven; every disruption is labelled with its type and step; blocked "
                "roads are red with an X; yellow dots are re-route events.", "Small"),
              PageBreak(), _img(figs["pruning"], 17),
              P("Figure 3 — 03_pruning_comparison.png: nodes visited by Minimax and Alpha-Beta and branches pruned "
                "(log scale) per depth, and the time of one decision. The grey bars show Alpha-Beta with a random "
                "move order: same value, more nodes — move ordering is what makes pruning strong.", "Small"),
              Spacer(1, 0.4 * cm), _img(figs["scalability"], 17),
              P("Figure 4 — 04_scalability_graphs.png: (a) time per decision vs graph size, (b) TRUE path cost vs "
                "graph size, (c) MCTS decision quality vs rollouts, (d) MCTS layer expansion and tree depth vs "
                "rollouts. Error bars = std over pairs / seeds.", "Small"),
              P("Also produced: <font face='Courier'>results/rerouting_animation.gif</font> (step-by-step live "
                "re-routing) and <font face='Courier'>results/interactive_map.html</font> (folium map with "
                "toggleable congestion, waterlogging, blocked roads, planned path, final path and hospitals). "
                "The same episodes can be played live in the web UI: python3 run.py → '♟️ Adversarial (Lab 3)'.",
                "Small")]

    # ---------------- 9 ----------------
    story += [H("9. Discussion, limitations and conclusion"),
              P("<b>Discussion.</b> " + TODO + " Points worth discussing: (1) Alpha-Beta gives exactly Minimax's "
                "decision with far fewer nodes, and the saving grows with depth; (2) a random move order prunes much "
                "less; (3) MCTS is anytime and needs no evaluation-based ordering, but its move is a statistical "
                "estimate — compare its TRUE costs and re-routes with Alpha-Beta's; (4) false information causes "
                "re-routes when the truth is revealed at a junction; (5) the safety term moves the route away from "
                "fast, accident-prone roads."),
              P("<b>Limitations.</b> Edge attributes are synthetic (seeded, spatially correlated) rather than measured "
                "traffic or flood data; the adversary is a one-ply greedy agent; roads are treated as two-way as in "
                "Lab 2; inside the search tree the Coordinator cannot anticipate lies (it trusts the perceived layer); "
                "the depth-limited search uses an estimate beyond the horizon. " + TODO),
              P("<b>Conclusion.</b> " + TODO)]

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return path


def _footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(colors.HexColor("#64748b"))
    canvas.drawString(1.8 * cm, 1.0 * cm, "AI Lab 3 — Adversarial Search & MCTS in Emergency Routing (Dhaka)")
    canvas.drawRightString(A4[0] - 1.8 * cm, 1.0 * cm, f"page {doc.page}")
    canvas.restoreState()
