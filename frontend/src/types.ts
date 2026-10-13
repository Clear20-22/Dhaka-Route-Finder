// backend/app/schemas.py এর সাথে মিল রেখে

export const ALGORITHMS = ["astar", "ucs", "bidirectional", "greedy", "bfs", "dfs", "ids"] as const;
export type AlgorithmName = (typeof ALGORITHMS)[number];

export const DAYS = ["SAT", "SUN", "MON", "TUE", "WED", "THU", "FRI"] as const;
export type Day = (typeof DAYS)[number];

export const PROFILES = ["general", "ambulance", "meeting", "night_solo", "bus_truck"] as const;
export type ProfileName = (typeof PROFILES)[number];

export const HOTSPOT_TYPES = ["flood", "blockade", "crime", "accident", "terminal"] as const;
export type HotspotType = (typeof HOTSPOT_TYPES)[number];

export type LatLngPair = [number, number];

export interface ScenarioIn {
  time: string;
  day: Day;
  month: number;
  rain_mm: number;
  hours_since_rain: number;
  profile: ProfileName;
  blocked_nodes: number[];
  work_zone_edges: [number, number][];
}

export interface SnappedNode {
  node: number;
  lat: number;
  lng: number;
  distance_m: number;
}

export interface NearestEdge {
  u: number;
  v: number;
  name: string | null;
  coords: LatLngPair[];
}

export interface EdgeBreakdown {
  from: number;
  to: number;
  name: string | null;
  highway: string;
  base_min: number;
  f_traffic: number;
  f_rain: number;
  f_work: number;
  U: number;
  R: number;
  cost_min: number;
}

export type Status = "found" | "not_found" | "limit_reached" | "timeout";

export interface SearchResultOut {
  algorithm: AlgorithmName;
  status: Status;
  path: LatLngPair[];
  path_nodes: number[];
  path_edges: EdgeBreakdown[];
  cost_min: number | null;
  distance_m: number;
  nodes_expanded: number;
  max_frontier: number;
  runtime_ms: number;
  explored: LatLngPair[];
}

export interface SearchRequest {
  start: { lat: number; lng: number };
  goal: { lat: number; lng: number };
  algorithms: AlgorithmName[];
  scenario: ScenarioIn;
  include_explored: boolean;
}

export interface SearchResponse {
  start: SnappedNode;
  goal: SnappedNode;
  results: SearchResultOut[];
  warnings: string[];
}

export interface Hotspot {
  id: string;
  type: HotspotType;
  name: string;
  lat: number;
  lng: number;
  radius_m: number;
  source: string;
  note?: string;
}

export interface GraphMeta {
  nodes: number;
  edges: number;
  bounds: { south: number; west: number; north: number; east: number };
  v_max_kmh: number;
}

export type ReplanReason =
  | "blocked_node_on_path"
  | "impassable_edge_on_path"
  | "better_route_found"
  | "no_change"
  | "no_route";

export interface ReplanRequest {
  current_node: number;
  goal: { lat: number; lng: number };
  remaining_path: number[];
  scenario: ScenarioIn;
  algorithm: AlgorithmName;
  include_explored: boolean;
}

export interface ReplanResponse {
  changed: boolean;
  reason: ReplanReason;
  old_remaining_cost_min: number | null;
  new_cost_min: number | null;
  result: SearchResultOut;
  warnings: string[];
}
