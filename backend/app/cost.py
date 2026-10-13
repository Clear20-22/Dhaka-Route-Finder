"""Edge cost function আর A* heuristic (docs/SPEC.md ৬ নম্বর অংশ)।

cost(u,v) = T × (1 + β·U) + λ · R · (L / L_ref)
T         = L / v_free × F_traffic × F_rain × F_work

F গুলো সবসময় ≥ 1 আর U, R ≥ 0, তাই cost কখনো negative না আর free-flow সময়ের কম না।
"""
from dataclasses import dataclass

import networkx as nx
import numpy as np

from app.geo import haversine_km, haversine_m
from app.scenario import Profile, Scenario
from app.search.base import INF, Heuristic, SearchGraph


# ---------- সময় ----------

def to_minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_band(t: int, start: str, end: str) -> bool:
    """[start, end) এর মধ্যে কিনা; 22:00 → 05:00 এর মত মধ্যরাত পার হওয়া band ও ঠিকভাবে।"""
    s, e = to_minutes(start), to_minutes(end)
    return s <= t < e if s < e else (t >= s or t < e)


# ---------- factor গুলো ----------

def traffic_factor(time: str, day: str, road_class: str, w: dict) -> float:
    t = to_minutes(time)
    f = next(b["factor"] for b in w["traffic_bands"] if in_band(t, b["from"], b["to"]))
    if road_class != "main":
        f = 1 + (f - 1) * w["local_road_scale"]
    if day in w["weekend_days"]:
        f = 1 + (f - 1) * w["weekend_scale"]
    return float(f)


def rain_factor(rain_mm: float, hours_since_rain: float, flood_hotspot: bool, w: dict) -> float:
    """শুধু flood hotspot এ; বৃষ্টি চলাকালে আর থামার পর flood_recovery_hours পর্যন্ত।"""
    if not flood_hotspot or rain_mm <= 0 or hours_since_rain > w["flood_recovery_hours"]:
        return 1.0
    for band in w["rain_bands"]:
        if rain_mm <= band["max_mm"]:
            return float(band["factor"])
    return INF


def risk_band(time: str, w: dict) -> str:
    t = to_minutes(time)
    return next(name for name, (s, e) in w["risk_bands"].items() if in_band(t, s, e))


def risk(data: dict, band: str, w: dict) -> float:
    r = 0.0
    if data["crime_hotspot"]:
        r += w["risk"]["crime"][band]
    if data["accident_hotspot"]:
        r += w["risk"]["accident"][band]
    return r


def uncertainty(data: dict, month: int, w: dict) -> float:
    """0 থেকে 1; একাধিক কারণ থাকলে সবচেয়ে বড়টা।"""
    u = 0.0
    if data["blockade_prone"]:
        u = max(u, w["uncertainty"]["blockade_prone"])
    if data["flood_hotspot"] and month in w["monsoon_months"]:
        u = max(u, w["uncertainty"]["flood_hotspot_monsoon"])
    return u


# ---------- একটা scenario র জন্য cost ----------

@dataclass
class CostContext:
    """Scenario থেকে একবার হিসাব করা জিনিস, যাতে প্রতিটা edge এ আবার করতে না হয়।"""
    s: Scenario
    p: Profile
    w: dict
    blocked: set[int]
    spillover_nodes: set[int]
    work_zones: set[tuple[int, int]]
    f_traffic_by_class: dict[str, float]
    f_rain_hotspot: float
    risk_band: str

    @classmethod
    def build(cls, g: nx.MultiDiGraph, s: Scenario, w: dict) -> "CostContext":
        blocked = set(s.blocked_nodes)
        # খোঁড়াখুঁড়ি রাস্তার দুই দিকেই প্রভাব ফেলে
        work_zones = {(u, v) for u, v in s.work_zone_edges} | {(v, u) for u, v in s.work_zone_edges}
        return cls(
            s=s, p=Profile.from_weights(s.profile, w), w=w,
            blocked=blocked,
            spillover_nodes=spillover_nodes(g, blocked, w["spillover_radius_m"]),
            work_zones=work_zones,
            f_traffic_by_class={c: traffic_factor(s.time, s.day, c, w) for c in ("main", "local")},
            f_rain_hotspot=rain_factor(s.rain_mm, s.hours_since_rain, True, w),
            risk_band=risk_band(s.time, w),
        )


def spillover_nodes(g: nx.MultiDiGraph, blocked: set[int], radius_m: float) -> set[int]:
    """বন্ধ node থেকে radius_m এর মধ্যে থাকা সব node। এদের ছোঁয়া edge এ jam বাড়ে।"""
    if not blocked:
        return set()
    ids = np.fromiter(g.nodes, dtype=np.int64)
    lat = np.array([g.nodes[n]["y"] for n in ids])
    lng = np.array([g.nodes[n]["x"] for n in ids])
    near = np.zeros(len(ids), dtype=bool)
    for b in blocked:
        near |= haversine_m(lat, lng, g.nodes[b]["y"], g.nodes[b]["x"]) <= radius_m
    return set(ids[near].tolist())


def edge_factors(u: int, v: int, data: dict, ctx: CostContext) -> dict:
    """একটা edge এর cost আর প্রতিটা factor আলাদা করে। cost_min ∞ মানে edge টা নেই।"""
    p, w = ctx.p, ctx.w
    out = {"from": u, "to": v, "base_min": 0.0, "f_traffic": 1.0, "f_rain": 1.0,
           "f_work": 1.0, "U": 0.0, "R": 0.0, "cost_min": INF}

    if u in ctx.blocked or v in ctx.blocked:
        out["reason"] = "blocked"
        return out                                          # অবরোধ

    base_min = data["length_m"] / 1000 / data["v_free_kmh"] * 60
    out["base_min"] = base_min

    f_traffic = ctx.f_traffic_by_class[data["road_class"]]
    if u in ctx.spillover_nodes or v in ctx.spillover_nodes:
        f_traffic *= w["blockade_spillover"]
    if p.gridlock_threshold is not None and f_traffic < p.gridlock_threshold:
        f_traffic = max(1.0, f_traffic / 2)                 # উল্টো lane এর সুবিধা, gridlock এ না
    out["f_traffic"] = f_traffic

    f_rain = ctx.f_rain_hotspot if data["flood_hotspot"] else 1.0
    out["f_rain"] = f_rain
    if f_rain == INF:
        out["reason"] = "flooded"
        return out
    if p.avoid_rain_factor is not None and f_rain >= p.avoid_rain_factor:
        out["reason"] = "flooded_for_profile"               # ambulance পানি জমা রাস্তা এড়ায়
        return out

    f_work = w["work_zone_factor"] if (u, v) in ctx.work_zones else 1.0
    if p.work_zone_extra is not None and f_work > 1.0:
        f_work *= p.work_zone_extra
    if p.terminal_factor is not None and data["terminal_zone"]:
        f_work *= p.terminal_factor
    out["f_work"] = f_work

    T = base_min * f_traffic * f_rain * f_work
    U = uncertainty(data, ctx.s.month, w)
    R = risk(data, ctx.risk_band, w)
    exposure = data["length_m"] / w["risk_ref_length_m"]    # edge কত ছোট করে কাটা তার উপর নির্ভর না করতে
    out.update(U=U, R=R, cost_min=T * (1 + p.beta * U) + p.lam * R * exposure)
    return out


def edge_cost(u: int, v: int, data: dict, ctx: CostContext) -> float:
    return edge_factors(u, v, data, ctx)["cost_min"]


def edge_breakdown(g: nx.MultiDiGraph, sg: SearchGraph, path: list[int], ctx: CostContext) -> list[dict]:
    """Final path এর প্রতিটা edge এর factor, frontend এর hover এর জন্য।"""
    return [edge_factors(u, v, g.edges[u, v, sg.edges[(u, v)][2]], ctx) for u, v in zip(path, path[1:])]


# ---------- Search graph আর heuristic ----------

def build_search_graph(g: nx.MultiDiGraph, ctx: CostContext) -> SearchGraph:
    edges: dict[tuple[int, int], tuple[float, float, int]] = {}
    for u, v, k, data in g.edges(keys=True, data=True):
        c = edge_cost(u, v, data, ctx)
        if c == INF:
            continue
        if (u, v) not in edges or c < edges[(u, v)][0]:     # parallel edge: সবচেয়ে সস্তাটা
            edges[(u, v)] = (c, data["length_m"], k)

    succ: dict[int, list[tuple[int, float]]] = {n: [] for n in g.nodes}
    pred: dict[int, list[tuple[int, float]]] = {n: [] for n in g.nodes}
    for (u, v), (c, _, _) in edges.items():
        succ[u].append((v, c))
        pred[v].append((u, c))
    for adj in (succ, pred):
        for lst in adj.values():
            lst.sort()                                      # node id ক্রমে, যাতে DFS প্রতিবার একই ফল দেয়

    coords = {n: (d["y"], d["x"]) for n, d in g.nodes(data=True)}
    return SearchGraph(succ=succ, pred=pred, edges=edges, coords=coords, v_max_kmh=g.graph["v_max_kmh"])


def make_heuristic(sg: SearchGraph, goal: int) -> Heuristic:
    """h(n) = সরলরেখা দূরত্ব (km) × এই scenario র সর্বনিম্ন cost প্রতি km, মিনিটে।

    Admissible: প্রতিটা edge এর cost ≥ rate × length ≥ rate × সরলরেখা দূরত্ব, তাই যেকোনো পথের
    cost ≥ rate × (n থেকে goal এর সরলরেখা)। একই যুক্তিতে consistent: h(u) ≤ cost(u,v) + h(v)।
    Free-flow v_max (spec এর আগের সংস্করণ) এর চেয়ে টাইট, কারণ jam এর সময় কোনো রাস্তাই
    ৬০ km/h এ চলে না; তাই A* কম node ঘাঁটে।
    """
    glat, glng = sg.coords[goal]
    coords, rate = sg.coords, sg.min_cost_per_km

    def h(n: int) -> float:
        lat, lng = coords[n]
        return haversine_km(lat, lng, glat, glng) * rate

    return h
