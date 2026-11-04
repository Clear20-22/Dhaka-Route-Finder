"""
FASTAPI BACKEND SERVER FOR DHAKA AI SMART ROUTER
REST API for the real OpenStreetMap road graph of Dhaka (~40k intersections):
snapping map clicks to roads, the 7 AI search algorithms, and live road conditions
(jam / flood / rally / construction / closure) set by clicking roads on the map.
Also serves the static frontend.
"""

import os
import time
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.graph_data import ROAD_GRAPH
from backend.cost_engine import CostEngine
from backend.algorithms import RoutingAlgorithms
from backend.route_geometry import build_search_graph, build_route_coordinates, turn_by_turn, endpoint_blocked

# 1. Load graph & cost engine (once, at start-up)
graph = ROAD_GRAPH
cost_engine = CostEngine(graph.edges)

app = FastAPI(
    title="Dhaka AI Smart Router API",
    description="7 AI search algorithms on the real OpenStreetMap road graph of Dhaka, with live road incidents",
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def no_stale_frontend(request, call_next):
    """Browsers must re-check HTML/JS/CSS with the server on every load (cheap 304 if unchanged),
    so an old cached app file is never mixed with new ones after an update."""
    response = await call_next(request)
    if not request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-cache"
    return response


ALGORITHMS = {
    "bfs": "run_bfs", "dfs": "run_dfs",
    "ids": "run_ids", "iddfs": "run_ids", "dls": "run_ids",
    "ucs": "run_dijkstra", "dijkstra": "run_dijkstra",
    "gbfs": "run_gbfs", "bidirectional": "run_bidirectional", "astar": "run_astar",
}


# --- Request Models ---
class MapPoint(BaseModel):
    """A point on the map. edgeId = the road it was snapped to (from /api/snap), if known."""
    lat: float
    lng: float
    edgeId: Optional[str] = None


class RouteRequest(BaseModel):
    startPoint: MapPoint
    targetPoint: MapPoint
    algorithm: Optional[str] = "astar"
    costMode: Optional[str] = "balanced"
    vehicleType: Optional[str] = "car"
    nightMode: Optional[bool] = False


class BenchmarkRequest(BaseModel):
    startPoint: MapPoint
    targetPoint: MapPoint
    costMode: Optional[str] = "balanced"
    vehicleType: Optional[str] = "car"
    nightMode: Optional[bool] = False


class SnapRequest(BaseModel):
    lat: float
    lng: float


class EdgeUpdateRequest(BaseModel):
    edgeId: str
    jamMultiplier: Optional[float] = None
    isWaterlogged: Optional[bool] = None
    isProtestBlocked: Optional[bool] = None
    isConstruction: Optional[bool] = None
    crimeRisk: Optional[float] = None
    isClosed: Optional[bool] = None
    baseSpeed: Optional[float] = None
    extentM: Optional[float] = 0     # also apply to this many metres of the same road around the click
    bothDirections: Optional[bool] = True   # divided road: also the other one-way carriageway


# --- Helpers ---
def _apply_settings(req):
    cost_engine.set_mode(req.costMode or "balanced")
    cost_engine.set_vehicle_type(req.vehicleType or "car")
    cost_engine.night_mode = bool(req.nightMode)


def _snap_point(p: MapPoint, label: str) -> Dict[str, Any]:
    if p.edgeId and p.edgeId in graph.edges:
        return graph.locate_on_edge(p.edgeId, p.lat, p.lng)
    snap = graph.snap(p.lat, p.lng)
    if snap is None:
        raise HTTPException(status_code=400, detail=f"No road found near the {label} point.")
    return snap


def _prepare(req):
    start_snap = _snap_point(req.startPoint, "start")
    target_snap = _snap_point(req.targetPoint, "destination")
    return build_search_graph(graph, start_snap, target_snap)


# --- API Endpoints ---
@app.get("/api/graph/info")
def graph_info():
    """Size and source of the road graph (also used as the health check)."""
    meta = graph.meta
    return {
        "nodeCount": graph.node_count,
        "edgeCount": len(graph.edges),
        "totalRoadKm": meta.get("totalRoadKm"),
        "bbox": meta.get("bbox"),
        "source": meta.get("source"),
        "osmTimestamp": meta.get("osmTimestamp"),
        "troubledRoads": len(cost_engine.modified),
    }


@app.get("/api/graph/edges")
def graph_edges(south: float, west: float, north: float, east: float,
                limit: int = Query(5000, le=8000)):
    """Road pieces and intersections inside the visible map area (for the 'Road graph' overlay)."""
    ids, truncated = graph.edges_in_bbox(south, west, north, east, limit)
    nodes = {}
    lines = []
    for eid in ids:
        e = graph.edges[eid]
        lines.append({"id": eid, "c": graph.coords[eid], "cls": e["roadClass"]})
        for n in (e["u"], e["v"]):
            nodes[n] = graph.node_coord(n)
    return {"edges": lines, "nodes": [[n, c[0], c[1]] for n, c in nodes.items()], "truncated": truncated}


@app.post("/api/snap")
def snap(req: SnapRequest):
    """Finds the road nearest to a clicked map point and the exact point on it."""
    s = graph.snap(req.lat, req.lng)
    if s is None:
        raise HTTPException(status_code=404, detail="No drivable road within 600 m of this point.")
    return {
        "lat": s["lat"],
        "lng": s["lng"],
        "edgeId": s["edgeId"],
        "distanceM": round(s["distanceFromClickKm"] * 1000.0, 1),
        "edge": graph.public_edge(s["edgeId"]),
    }


@app.post("/api/route")
def compute_route(req: RouteRequest):
    """Runs one AI search algorithm from the start point to the destination point."""
    method = ALGORITHMS.get((req.algorithm or "astar").lower())
    if method is None:
        raise HTTPException(status_code=400, detail=f"Unknown algorithm: {req.algorithm}")

    _apply_settings(req)
    g, start, target = _prepare(req)
    engine = RoutingAlgorithms(cost_engine, g)
    result = getattr(engine, method)(start, target)

    result["routeCoordinates"] = build_route_coordinates(g, result["path"], result["edgePath"]) \
        if result["pathFound"] else []
    result["turnByTurn"] = turn_by_turn(g, result["path"], result["edgePath"]) if result["pathFound"] else []
    result["startName"] = g.name(start)
    result["targetName"] = g.name(target)
    result["blockedEndpoint"] = None
    if not result["pathFound"] and not result.get("budgetExceeded"):
        if endpoint_blocked(cost_engine, g, start):
            result["blockedEndpoint"] = "start"
        elif endpoint_blocked(cost_engine, g, target):
            result["blockedEndpoint"] = "target"
    return result


@app.post("/api/benchmark")
def compute_benchmark(req: BenchmarkRequest):
    """Runs all 7 algorithms on the same start/destination and returns their metrics."""
    _apply_settings(req)
    g, start, target = _prepare(req)
    t0 = time.perf_counter()
    results = RoutingAlgorithms(cost_engine, g, light=True).run_benchmark(start, target)
    return {"results": results, "totalMs": round((time.perf_counter() - t0) * 1000.0, 1)}


@app.post("/api/edge/update")
def update_edge(req: EdgeUpdateRequest):
    """Sets live conditions on a clicked road (and optionally the same road around it)."""
    if req.edgeId not in graph.edges:
        raise HTTPException(status_code=404, detail="Road not found.")
    extent_km = max(0.0, min(3.0, (req.extentM or 0) / 1000.0))
    edge_ids = graph.stretch_along_road(req.edgeId, extent_km) if extent_km > 0 else [req.edgeId]
    twin_ids = graph.twin_carriageways(edge_ids) if req.bothDirections else []
    changes = req.model_dump(exclude={"edgeId", "extentM", "bothDirections"})
    for eid in edge_ids + twin_ids:
        cost_engine.update_edge(eid, changes)
    return {
        "status": "success",
        "edgeIds": edge_ids + twin_ids,
        "twinEdgeIds": twin_ids,
        "lengthKm": round(sum(graph.edges[e]["baseDistance"] for e in edge_ids), 3),
        "troubledRoads": len(cost_engine.modified),
    }


@app.get("/api/edges/troubled")
def troubled_edges():
    """All roads whose conditions were changed by the user (drawn as coloured lines on the map)."""
    return {"edges": [graph.public_edge(eid) for eid in sorted(cost_engine.modified)]}


@app.post("/api/reset")
def reset_roads():
    """Clears every jam / flood / block the user set."""
    cost_engine.reset_all_roads()
    return {"status": "success", "troubledRoads": 0}


# --- Mount Static Frontend ---
frontend_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
if os.path.exists(frontend_path):
    app.mount("/", StaticFiles(directory=frontend_path, html=True), name="frontend")
