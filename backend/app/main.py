"""FastAPI app (docs/SPEC.md ৮)। চালানো: backend/ থেকে `.venv/bin/uvicorn app.main:app --reload`"""
import ast
import math
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass

import networkx as nx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app import replan as rp
from app.config import load_hotspots, load_weights
from app.cost import CostContext, build_search_graph, edge_breakdown, make_heuristic
from app.geo import haversine_m
from app.graph_store import edge_coords, load_graph, nearest_edge, nearest_node
from app.scenario import Scenario
from app.schemas import (EdgeBreakdown, LatLng, NearestEdge, ReplanRequest, ReplanResponse, ResultOut, ScenarioIn,
                         SearchRequest, SearchResponse, SnappedNode)
from app.search import ALGORITHMS
from app.search.base import INF, SearchGraph, SearchLimits, SearchResult

CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")


@dataclass
class AppState:
    g: nx.MultiDiGraph
    w: dict
    hotspots: list[dict]


def create_app(g: nx.MultiDiGraph | None = None, w: dict | None = None,
               hotspots: list[dict] | None = None) -> FastAPI:
    """Test এ ছোট graph দেওয়া যায়; না দিলে server চালুর সময় একবার cache থেকে load।"""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.data = AppState(
            g=g if g is not None else load_graph(),
            w=w if w is not None else load_weights(),
            hotspots=hotspots if hotspots is not None else load_hotspots(),
        )
        yield

    app = FastAPI(title="Dhaka Smart Route Finder", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=1000)  # explored এর হাজার হাজার বিন্দু অনেক ছোট হয়
    app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])
    _register_routes(app)
    return app


# ---------- helper ----------

def _state(request: Request) -> AppState:
    return request.app.state.data


def _finite(x: float) -> float | None:
    return None if x == INF else x


def _json_safe(obj):
    """weights.yaml এর .inf JSON এ যায় না; null করে দেওয়া।"""
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, float) and math.isinf(obj):
        return None
    return obj


def _road_name(data: dict) -> str | None:
    name = data.get("name")
    if isinstance(name, str) and name.startswith("["):
        name = ast.literal_eval(name)                 # GraphML এ list string হিসেবে থাকে
    if isinstance(name, list):
        return " / ".join(map(str, name))
    return name


def _latlng(g: nx.MultiDiGraph, n: int) -> tuple[float, float]:
    return (round(g.nodes[n]["y"], 6), round(g.nodes[n]["x"], 6))


def _snap(st: AppState, p: LatLng) -> SnappedNode:
    n = nearest_node(st.g, p.lat, p.lng)
    lat, lng = st.g.nodes[n]["y"], st.g.nodes[n]["x"]
    return SnappedNode(node=n, lat=lat, lng=lng, distance_m=float(haversine_m(p.lat, p.lng, lat, lng)))


def _build(st: AppState, sc: ScenarioIn) -> tuple[Scenario, CostContext, SearchGraph]:
    """Request এর scenario যাচাই করে cost context আর search graph বানানো।"""
    if sc.profile not in st.w["profiles"]:
        raise HTTPException(422, f"profile '{sc.profile}' অজানা; {list(st.w['profiles'])} এর একটা দাও")
    unknown = [n for n in sc.blocked_nodes if n not in st.g]
    if unknown:
        raise HTTPException(422, f"blocked_nodes এ অজানা node: {unknown}")
    bad_edges = [e for e in sc.work_zone_edges if not st.g.has_edge(*e)]
    if bad_edges:
        raise HTTPException(422, f"work_zone_edges এ graph এ নেই এমন edge: {bad_edges}")
    s = Scenario(**sc.model_dump())
    ctx = CostContext.build(st.g, s, st.w)
    return s, ctx, build_search_graph(st.g, ctx)


def _result_out(st: AppState, sg: SearchGraph, ctx: CostContext, r: SearchResult,
                include_explored: bool) -> ResultOut:
    edges = []
    for f in edge_breakdown(st.g, sg, r.path, ctx):
        data = st.g.edges[f["from"], f["to"], sg.edges[(f["from"], f["to"])][2]]
        edges.append(EdgeBreakdown(**f, name=_road_name(data), highway=data["highway"]))
    return ResultOut(
        algorithm=r.algorithm, status=r.status,
        path=[_latlng(st.g, n) for n in r.path], path_nodes=r.path, path_edges=edges,
        cost_min=_finite(r.cost_min), distance_m=r.distance_m,
        nodes_expanded=r.nodes_expanded, max_frontier=r.max_frontier, runtime_ms=r.runtime_ms,
        explored=[_latlng(st.g, n) for n in r.explored] if include_explored else [],
    )


def _status_warning(r: SearchResult, limits: SearchLimits) -> str | None:
    if r.status == "not_found":
        return f"{r.algorithm}: start থেকে goal এ যাওয়ার কোনো খোলা পথ নেই (অবরোধ বা জলাবদ্ধতায় বন্ধ হতে পারে)।"
    if r.status == "limit_reached":
        return f"{r.algorithm}: {limits.max_expanded:,} node expand করেও (বা সর্বোচ্চ depth পর্যন্ত) পথ পায়নি, থামানো হয়েছে।"
    if r.status == "timeout":
        return f"{r.algorithm}: {limits.timeout_ms} ms এর মধ্যে শেষ হয়নি, থামানো হয়েছে।"
    return None


def _endpoint_warnings(st: AppState, ctx: CostContext, **points: SnappedNode) -> list[str]:
    out = []
    for label, p in points.items():
        if p.distance_m > st.w["limits"]["snap_warning_m"]:
            out.append(f"{label}: click করা জায়গা সবচেয়ে কাছের রাস্তা থেকে {p.distance_m:.0f} m দূরে।")
        if p.node in ctx.blocked:
            out.append(f"{label}: এই মোড়টাই অবরোধে বন্ধ।")
    return out


# ---------- route ----------

def _register_routes(app: FastAPI) -> None:

    @app.get("/api/health")
    def health(request: Request):
        return {"status": "ok", "graph_loaded": _state(request).g is not None}

    @app.get("/api/graph/meta")
    def graph_meta(request: Request):
        g = _state(request).g
        lats = [d["y"] for _, d in g.nodes(data=True)]
        lngs = [d["x"] for _, d in g.nodes(data=True)]
        return {
            "nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
            "bounds": {"south": min(lats), "west": min(lngs), "north": max(lats), "east": max(lngs)},
            "v_max_kmh": g.graph["v_max_kmh"],
        }

    @app.get("/api/hotspots")
    def hotspots(request: Request):
        return {"hotspots": _state(request).hotspots}

    @app.get("/api/nearest-node", response_model=SnappedNode)
    def nearest(request: Request, lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180)):
        return _snap(_state(request), LatLng(lat=lat, lng=lng))

    @app.get("/api/nearest-edge", response_model=NearestEdge)
    def nearest_road(request: Request, lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180)):
        """খোঁড়াখুঁড়ি দেওয়ার জন্য click এর কাছের রাস্তা।"""
        g = _state(request).g
        u, v, k = nearest_edge(g, lat, lng)
        return NearestEdge(u=u, v=v, name=_road_name(g.edges[u, v, k]), coords=edge_coords(g, u, v, k))

    @app.get("/api/config/weights")
    def weights(request: Request):
        return _json_safe(_state(request).w)

    @app.post("/api/search", response_model=SearchResponse)
    def search(req: SearchRequest, request: Request):
        st = _state(request)
        _, ctx, sg = _build(st, req.scenario)
        start, goal = _snap(st, req.start), _snap(st, req.goal)
        warnings = _endpoint_warnings(st, ctx, start=start, goal=goal)
        limits = SearchLimits.from_weights(st.w)
        h = make_heuristic(sg, goal.node)
        results = []
        for name in dict.fromkeys(req.algorithms):    # ক্রম রেখে duplicate বাদ
            r = ALGORITHMS[name](sg, start.node, goal.node, h, limits)
            if msg := _status_warning(r, limits):
                warnings.append(msg)
            results.append(_result_out(st, sg, ctx, r, req.include_explored))
        return SearchResponse(start=start, goal=goal, results=results, warnings=warnings)

    @app.post("/api/replan", response_model=ReplanResponse)
    def replan(req: ReplanRequest, request: Request):
        st = _state(request)
        path = req.remaining_path
        if path[0] != req.current_node:
            raise HTTPException(422, "remaining_path এর প্রথম node হতে হবে current_node")
        if req.current_node not in st.g:
            raise HTTPException(422, f"current_node {req.current_node} graph এ নেই")
        missing = [(u, v) for u, v in zip(path, path[1:]) if not st.g.has_edge(u, v)]
        if missing:
            raise HTTPException(422, f"remaining_path এ graph এ নেই এমন edge: {missing[:5]}")

        _, ctx, sg = _build(st, req.scenario)
        goal = _snap(st, req.goal)
        limits = SearchLimits.from_weights(st.w)
        old_cost = rp.remaining_cost(sg, path)
        new = ALGORITHMS[req.algorithm](sg, req.current_node, goal.node, make_heuristic(sg, goal.node), limits)
        changed, reason = rp.decide(path, old_cost, new, ctx, st.w["limits"]["replan_min_gain_min"])

        warnings = []
        if msg := _status_warning(new, limits):
            warnings.append(msg)
        return ReplanResponse(
            changed=changed, reason=reason,
            old_remaining_cost_min=_finite(old_cost), new_cost_min=_finite(new.cost_min),
            result=_result_out(st, sg, ctx, new, req.include_explored), warnings=warnings,
        )


app = create_app()
