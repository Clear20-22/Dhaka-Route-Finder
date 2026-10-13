"""Pydantic request/response model (docs/SPEC.md ৮ আর ১০ নম্বর অংশ)।"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.scenario import DAYS

AlgorithmName = Literal["bfs", "dfs", "ids", "ucs", "bidirectional", "greedy", "astar"]
Day = Literal[DAYS]
LatLngPair = tuple[float, float]                      # [lat, lng], frontend সরাসরি আঁকতে পারে


class LatLng(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class ScenarioIn(BaseModel):
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", examples=["17:30"])
    day: Day
    month: int = Field(ge=1, le=12)
    rain_mm: float = Field(default=0.0, ge=0)
    hours_since_rain: float = Field(default=0.0, ge=0)
    profile: str = "general"
    blocked_nodes: list[int] = []
    work_zone_edges: list[tuple[int, int]] = []


class SearchRequest(BaseModel):
    start: LatLng
    goal: LatLng
    algorithms: list[AlgorithmName] = Field(min_length=1)
    scenario: ScenarioIn
    include_explored: bool = True


class SnappedNode(BaseModel):
    node: int
    lat: float
    lng: float
    distance_m: float                                 # click করা জায়গা থেকে কত দূরে


class NearestEdge(BaseModel):
    u: int
    v: int
    name: str | None
    coords: list[LatLngPair]                          # রাস্তার আকার, map এ আঁকার জন্য


class EdgeBreakdown(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: int = Field(alias="from")
    to: int
    name: str | None = None                           # রাস্তার নাম (OSM)
    highway: str
    base_min: float
    f_traffic: float
    f_rain: float
    f_work: float
    U: float
    R: float
    cost_min: float


class ResultOut(BaseModel):
    algorithm: AlgorithmName
    status: Literal["found", "not_found", "limit_reached", "timeout"]
    path: list[LatLngPair]
    path_nodes: list[int]                             # replan এর remaining_path এর জন্য
    path_edges: list[EdgeBreakdown]
    cost_min: float | None                            # path না থাকলে null
    distance_m: float
    nodes_expanded: int
    max_frontier: int
    runtime_ms: float
    explored: list[LatLngPair]


class SearchResponse(BaseModel):
    start: SnappedNode
    goal: SnappedNode
    results: list[ResultOut]
    warnings: list[str]


class ReplanRequest(BaseModel):
    current_node: int
    goal: LatLng
    remaining_path: list[int] = Field(min_length=1)   # current_node থেকে শুরু
    scenario: ScenarioIn
    algorithm: AlgorithmName = "astar"
    include_explored: bool = False


class ReplanResponse(BaseModel):
    changed: bool
    reason: Literal["blocked_node_on_path", "impassable_edge_on_path", "better_route_found",
                    "no_change", "no_route"]
    old_remaining_cost_min: float | None              # নতুন scenario তে পুরনো বাকি path এর cost; ∞ হলে null
    new_cost_min: float | None
    result: ResultOut
    warnings: list[str]
