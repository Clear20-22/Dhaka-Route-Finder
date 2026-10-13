import { describe, expect, it } from "vitest";
import type { NearestEdge, SearchResultOut, SnappedNode } from "../types";
import { hhmmToMinutes, minutesToHHMM } from "./format";
import { nearestSegment } from "./geometry";
import { buildSearchRequest, toggleBlocked, toggleWorkZone } from "./request";
import { bestOptimalCost, cheapest, costRatio } from "./results";

function result(algorithm: SearchResultOut["algorithm"], cost: number | null): SearchResultOut {
  return {
    algorithm, status: cost === null ? "not_found" : "found", path: [], path_nodes: [], path_edges: [],
    cost_min: cost, distance_m: 0, nodes_expanded: 0, max_frontier: 0, runtime_ms: 0, explored: [],
  };
}

const node = (n: number): SnappedNode => ({ node: n, lat: 23.7, lng: 90.4, distance_m: 0 });
const edge = (u: number, v: number): NearestEdge => ({ u, v, name: null, coords: [] });

describe("time", () => {
  it("formats minutes as HH:MM", () => {
    expect(minutesToHHMM(0)).toBe("00:00");
    expect(minutesToHHMM(17 * 60 + 30)).toBe("17:30");
    expect(minutesToHHMM(1425)).toBe("23:45");
    expect(minutesToHHMM(1440)).toBe("00:00");
  });
  it("round-trips", () => {
    for (const m of [0, 15, 615, 1425]) expect(hhmmToMinutes(minutesToHHMM(m))).toBe(m);
  });
});

describe("results", () => {
  it("best cost comes only from optimal algorithms", () => {
    const rs = [result("greedy", 50), result("astar", 80), result("ucs", 80)];
    expect(bestOptimalCost(rs)).toBe(80);
  });
  it("no optimal algorithm means no ratio", () => {
    const rs = [result("greedy", 50), result("bfs", 70)];
    expect(bestOptimalCost(rs)).toBeNull();
    expect(costRatio(rs[0], null)).toBeNull();
  });
  it("ratio against the best optimal cost", () => {
    expect(costRatio(result("bfs", 120), 80)).toBeCloseTo(1.5);
    expect(costRatio(result("bfs", null), 80)).toBeNull();
  });
  it("cheapest marks ties", () => {
    const rs = [result("astar", 80), result("ucs", 80.0000001), result("bfs", 90), result("ids", null)];
    expect([...cheapest(rs)].sort()).toEqual(["astar", "ucs"]);
  });
});

describe("nearestSegment", () => {
  const path: [number, number][] = [[23.70, 90.40], [23.70, 90.41], [23.71, 90.41]];
  it("finds the closest segment", () => {
    expect(nearestSegment(path, 23.7001, 90.405)).toBe(0);
    expect(nearestSegment(path, 23.705, 90.4101)).toBe(1);
  });
  it("needs at least two points", () => {
    expect(nearestSegment([[23.7, 90.4]], 23.7, 90.4)).toBe(-1);
  });
});

describe("request", () => {
  const sc = { timeMin: 17 * 60 + 30, day: "SUN" as const, month: 7, rainMm: 0, hoursSinceRain: 2, profile: "ambulance" as const };
  it("builds the API request", () => {
    const req = buildSearchRequest(node(1), node(2), ["astar"], sc, [node(5)], [edge(7, 8)]);
    expect(req.scenario).toEqual({
      time: "17:30", day: "SUN", month: 7, rain_mm: 0, hours_since_rain: 0, profile: "ambulance",
      blocked_nodes: [5], work_zone_edges: [[7, 8]],
    });
    expect(req.include_explored).toBe(true);
  });
  it("sends hours since rain only when it rained", () => {
    expect(buildSearchRequest(node(1), node(2), ["ucs"], { ...sc, rainMm: 40 }, [], []).scenario.hours_since_rain).toBe(2);
  });
  it("toggles blockades", () => {
    const once = toggleBlocked([], node(3));
    expect(once.map((b) => b.node)).toEqual([3]);
    expect(toggleBlocked(once, node(3))).toEqual([]);
  });
  it("treats both directions of a road as one work zone", () => {
    const once = toggleWorkZone([], edge(1, 2));
    expect(toggleWorkZone(once, edge(2, 1))).toEqual([]);
  });
});
