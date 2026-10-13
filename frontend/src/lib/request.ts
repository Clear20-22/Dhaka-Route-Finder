import type { ScenarioState } from "../components/ControlPanel";
import type { AlgorithmName, NearestEdge, ScenarioIn, SearchRequest, SnappedNode } from "../types";
import { minutesToHHMM } from "./format";

/** UI অবস্থা থেকে API scenario; `timeMin` দিলে সেই সময় (যেমন চলমান যাত্রার ঘড়ি)। */
export function buildScenario(sc: ScenarioState, blocked: SnappedNode[], workZones: NearestEdge[], timeMin = sc.timeMin): ScenarioIn {
  return {
    time: minutesToHHMM(timeMin),
    day: sc.day,
    month: sc.month,
    rain_mm: sc.rainMm,
    hours_since_rain: sc.rainMm > 0 ? sc.hoursSinceRain : 0,
    profile: sc.profile,
    blocked_nodes: blocked.map((b) => b.node),
    work_zone_edges: workZones.map((w) => [w.u, w.v]),
  };
}

export function buildSearchRequest(
  start: SnappedNode,
  goal: SnappedNode,
  algorithms: AlgorithmName[],
  sc: ScenarioState,
  blocked: SnappedNode[],
  workZones: NearestEdge[],
): SearchRequest {
  return {
    start: { lat: start.lat, lng: start.lng },
    goal: { lat: goal.lat, lng: goal.lng },
    algorithms,
    scenario: buildScenario(sc, blocked, workZones),
    include_explored: true,
  };
}

/** একই রাস্তা দুই দিক থেকে click করলেও একটাই খোঁড়াখুঁড়ি। */
export function toggleWorkZone(list: NearestEdge[], e: NearestEdge): NearestEdge[] {
  const same = (w: NearestEdge) => (w.u === e.u && w.v === e.v) || (w.u === e.v && w.v === e.u);
  return list.some(same) ? list.filter((w) => !same(w)) : [...list, e];
}

export function toggleBlocked(list: SnappedNode[], n: SnappedNode): SnappedNode[] {
  return list.some((b) => b.node === n.node) ? list.filter((b) => b.node !== n.node) : [...list, n];
}
