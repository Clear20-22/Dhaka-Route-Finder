"""
FASTAPI BACKEND SERVER FOR DHAKA AI SMART ROUTER
REST API for the real OpenStreetMap road graph of Dhaka (~40k intersections):
snapping map clicks to roads, the 7 AI search algorithms, and live road conditions
(jam / flood / rally / construction / closure) set by clicking roads on the map,
and the emergency dispatcher (which fire / ambulance / police units go to which incident),
and Lab 3: adversarial routing (Minimax / Alpha-Beta / MCTS vs a Disruption Agent).
Also serves the static frontend.
"""

import functools
import os
import threading
import time
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.graph_data import ROAD_GRAPH
from backend.cost_engine import CostEngine
from backend.algorithms import RoutingAlgorithms
from backend.route_geometry import build_search_graph, build_route_coordinates, turn_by_turn, endpoint_blocked
from backend.dispatch import (StationRegistry, plan_dispatch, INCIDENT_TYPES, SERVICES, SERVICE_LABELS,
                              DEFAULT_UNITS, MAX_UNITS_PER_NEED)
from backend import adversarial

# 1. Load graph & cost engine (once, at start-up)
graph = ROAD_GRAPH
cost_engine = CostEngine(graph.edges)
stations = StationRegistry(graph)   # fire stations, hospitals, police stations

# FastAPI runs these endpoints in parallel threads, but there is only ONE cost engine and its
# settings (vehicle, cost mode) change per request. Example: blocking a road makes the browser
# re-route AND re-plan the dispatch at the same time; without this lock the route could be
# priced with the dispatcher's fire truck. So requests that use the engine run one at a time.
ENGINE_LOCK = threading.Lock()


def one_at_a_time(endpoint):
    @functools.wraps(endpoint)
    def wrapper(*args, **kwargs):
        with ENGINE_LOCK:
            return endpoint(*args, **kwargs)
    return wrapper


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


class LockedUnits(BaseModel):
    stationId: str
    units: int = Field(..., ge=1, le=20)


class IncidentIn(BaseModel):
    id: str
    lat: float
    lng: float
    type: str                                   # fire / medical / accident / crime
    severity: int = Field(2, ge=1, le=3)        # 1 low, 2 medium, 3 high
    needs: Optional[Dict[str, int]] = None      # units per service the user chose (default: rule table)
    locked: List[LockedUnits] = []              # units already sent to it: they stay with it


class DispatchRequest(BaseModel):
    incidents: List[IncidentIn]
    strategy: Optional[str] = "optimal"         # optimal / greedy / csp_plain / csp / csp_mac / min_conflicts
    trace: Optional[bool] = True                # include the search animation data


class StationIn(BaseModel):
    lat: float
    lng: float
    service: str                                # fire / ambulance / police
    name: Optional[str] = ""
    units: Optional[int] = Field(None, ge=0, le=20)


class StationUnits(BaseModel):
    units: int = Field(..., ge=0, le=20)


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
@one_at_a_time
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
@one_at_a_time
def compute_benchmark(req: BenchmarkRequest):
    """Runs all 7 algorithms on the same start/destination and returns their metrics."""
    _apply_settings(req)
    g, start, target = _prepare(req)
    t0 = time.perf_counter()
    results = RoutingAlgorithms(cost_engine, g, light=True).run_benchmark(start, target)
    return {"results": results, "totalMs": round((time.perf_counter() - t0) * 1000.0, 1)}


@app.post("/api/edge/update")
@one_at_a_time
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
@one_at_a_time
def troubled_edges():
    """All roads whose conditions were changed by the user (drawn as coloured lines on the map)."""
    return {"edges": [graph.public_edge(eid) for eid in sorted(cost_engine.modified)]}


@app.post("/api/reset")
@one_at_a_time
def reset_roads():
    """Clears every jam / flood / block the user set."""
    cost_engine.reset_all_roads()
    return {"status": "success", "troubledRoads": 0}


# --- Emergency dispatch ---
@app.get("/api/dispatch/config")
def dispatch_config():
    """The rule table: which incident needs which services (for low / medium / high severity)."""
    return {
        "services": [{"key": s, "label": SERVICE_LABELS[s], "defaultUnits": DEFAULT_UNITS[s]} for s in SERVICES],
        "incidentTypes": [{"key": k, "label": v["label"], "weight": v["weight"], "needs": v["needs"]}
                          for k, v in INCIDENT_TYPES.items()],
        "maxUnitsPerNeed": MAX_UNITS_PER_NEED,
        "source": stations.meta.get("source"),
    }


@app.get("/api/dispatch/stations")
@one_at_a_time
def dispatch_stations():
    """Every emergency station: OpenStreetMap ones plus the ones added in the app."""
    return {"stations": stations.public_list()}


@app.post("/api/dispatch/stations")
@one_at_a_time
def add_station(req: StationIn):
    """Adds a station at a clicked map point."""
    if req.service not in SERVICES:
        raise HTTPException(status_code=400, detail=f"Unknown service: {req.service}")
    station = stations.add_custom(req.service, (req.name or "").strip(), req.lat, req.lng, req.units)
    if station is None:
        raise HTTPException(status_code=400, detail="No road near this point.")
    return stations.public(station)


@app.post("/api/dispatch/stations/reset")
@one_at_a_time
def reset_stations():
    """Back to the OpenStreetMap stations with their default units."""
    stations.reset()
    return {"stations": stations.public_list()}


@app.post("/api/dispatch/stations/{station_id}/units")
@one_at_a_time
def set_station_units(station_id: str, req: StationUnits):
    """Changes how many units a station has (0 = it has nothing to send)."""
    station = stations.stations.get(station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found.")
    station["units"] = req.units
    return stations.public(station)


@app.delete("/api/dispatch/stations/{station_id}")
@one_at_a_time
def delete_station(station_id: str):
    if stations.stations.pop(station_id, None) is None:
        raise HTTPException(status_code=404, detail="Station not found.")
    return {"status": "success"}


@app.post("/api/dispatch/plan")
@one_at_a_time
def dispatch_plan(req: DispatchRequest):
    """Decides which units go to which of the active incidents, under the live road conditions."""
    for inc in req.incidents:
        if inc.type not in INCIDENT_TYPES:
            raise HTTPException(status_code=400, detail=f"Unknown incident type: {inc.type}")
        if inc.needs is not None:
            for svc, n in inc.needs.items():
                if svc not in SERVICES or not 0 <= n <= MAX_UNITS_PER_NEED:
                    raise HTTPException(status_code=400, detail=f"Needs: {svc} must be one of {', '.join(SERVICES)} "
                                                                f"with 0 to {MAX_UNITS_PER_NEED} units")
            if not any(inc.needs.values()):
                raise HTTPException(status_code=400, detail="An incident needs at least one unit")
    return plan_dispatch(graph, cost_engine, stations, [i.model_dump() for i in req.incidents],
                         req.strategy or "optimal", bool(req.trace))


# --- Lab 3: adversarial routing ---
class AdversarialRequest(BaseModel):
    start: MapPoint
    goal: MapPoint
    algorithm: Optional[str] = "alphabeta"      # minimax / alphabeta / mcts
    scenario: Optional[str] = "normal"          # normal / heavy_traffic / heavy_rain / false_info
    seed: int = Field(42, ge=0, le=10 ** 6)
    depth: Optional[int] = Field(None, ge=1, le=6)
    rollouts: Optional[int] = Field(None, ge=10, le=500)
    budget: Optional[int] = Field(None, ge=0, le=6)
    disruption: Optional[str] = None            # adversarial / random
    depths: Optional[List[int]] = None          # pruning test only


_adversarial_service: Optional[adversarial.AdversarialService] = None
_adversarial_init = threading.Lock()


def adversarial_service() -> adversarial.AdversarialService:
    """Built on the first Lab 3 request (about 1.5 s), so the Lab 2 app still starts instantly."""
    global _adversarial_service
    with _adversarial_init:
        if _adversarial_service is None:
            _adversarial_service = adversarial.AdversarialService(graph)
    return _adversarial_service


def lab2_road_incidents() -> List[str]:
    """Roads changed in the Lab 2 map: they are part of the TRUE world in Lab 3 too."""
    with ENGINE_LOCK:
        return sorted(cost_engine.modified)


def _adversarial_call(fn):
    try:
        return fn()
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))


def _options(req: AdversarialRequest) -> Dict[str, Any]:
    return {"depth": req.depth, "rollouts": req.rollouts, "budget": req.budget, "disruption": req.disruption}


@app.get("/api/adversarial/config")
def adversarial_config():
    cfg = adversarial.CONFIG
    return {
        "algorithms": [{"key": "minimax", "label": "Minimax"}, {"key": "alphabeta", "label": "Alpha-Beta pruning"},
                       {"key": "mcts", "label": "MCTS (UCT)"}],
        "scenarios": [{"key": "normal", "label": "Normal"}, {"key": "heavy_traffic", "label": "Heavy traffic"},
                      {"key": "heavy_rain", "label": "Heavy rainfall"}, {"key": "false_info", "label": "False information"}],
        "defaults": {k: cfg[k] for k in ("depth", "rollouts", "budget", "disruption_mode", "disruption_cooldown",
                                         "top_k", "candidate_m", "seed")},
        "weights": {k: cfg[k] for k in ("alpha", "beta", "gamma", "delta", "safety_threshold", "safety_hard_penalty")},
    }


@app.post("/api/adversarial/run")
def adversarial_run(req: AdversarialRequest):
    """One episode: the Coordinator searches every move while the Disruption Agent strikes."""
    svc = adversarial_service()
    return _adversarial_call(lambda: svc.run((req.start.lat, req.start.lng), (req.goal.lat, req.goal.lng),
                                             req.algorithm, req.scenario, req.seed, lab2_road_incidents(),
                                             _options(req)))


@app.post("/api/adversarial/compare")
def adversarial_compare(req: AdversarialRequest):
    """Every algorithm x every scenario with the same seed, start and goal."""
    svc = adversarial_service()
    return _adversarial_call(lambda: svc.compare((req.start.lat, req.start.lng), (req.goal.lat, req.goal.lng),
                                                 req.seed, lab2_road_incidents(), _options(req)))


@app.post("/api/adversarial/pruning")
def adversarial_pruning(req: AdversarialRequest):
    """Minimax vs Alpha-Beta at several depths on the start state (same value and move is checked)."""
    svc = adversarial_service()
    return _adversarial_call(lambda: svc.pruning((req.start.lat, req.start.lng), (req.goal.lat, req.goal.lng),
                                                 req.scenario or "normal", req.depths or [2, 3, 4, 5, 6],
                                                 lab2_road_incidents()))


@app.get("/api/adversarial/attributes")
def adversarial_attributes(scenario: str = "normal", south: float = Query(...), west: float = Query(...),
                           north: float = Query(...), east: float = Query(...)):
    """Congestion / waterlogging / safety of the roads in the visible area (for the map layers)."""
    if scenario not in adversarial.SCENARIOS:
        raise HTTPException(status_code=400, detail=f"Unknown scenario: {scenario}")
    svc = adversarial_service()
    return svc.attributes_in_bbox(scenario, (south, west, north, east), lab2_road_incidents())


@app.get("/api/adversarial/nearest-hospital")
def adversarial_nearest_hospital(lat: float, lng: float):
    svc = adversarial_service()
    return _adversarial_call(lambda: svc.nearest_hospital(lat, lng))


# --- Mount Static Frontend ---
frontend_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
if os.path.exists(frontend_path):
    app.mount("/", StaticFiles(directory=frontend_path, html=True), name="frontend")
