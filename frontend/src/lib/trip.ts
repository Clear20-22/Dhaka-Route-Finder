import type { EdgeBreakdown, LatLngPair, SearchResultOut } from "../types";

/** চলমান যাত্রার route: node, বিন্দু, আর প্রতিটা অংশ পার হতে কত মিনিট লাগে। */
export interface Trip {
  nodes: number[];
  coords: LatLngPair[];
  segMin: number[];          // segMin[i] = nodes[i] → nodes[i+1] এর travel time
}

/** Travel time = T (risk আর uncertainty penalty ছাড়া, ওগুলো আসল সময় না)। */
export function travelMinutes(e: EdgeBreakdown): number {
  return e.base_min * e.f_traffic * e.f_rain * e.f_work;
}

export function tripFromResult(r: SearchResultOut): Trip {
  return { nodes: r.path_nodes, coords: r.path, segMin: r.path_edges.map(travelMinutes) };
}

export function totalMinutes(trip: Trip): number {
  return trip.segMin.reduce((a, b) => a + b, 0);
}

export interface Position {
  segIdx: number;            // কোন অংশে আছে (শেষে পৌঁছালে শেষ অংশ)
  frac: number;              // সেই অংশের কতটা পার হলো, 0–1
  latlng: LatLngPair;
  done: boolean;
}

/** যাত্রা শুরুর `elapsed` মিনিট পরে গাড়ি কোথায়। */
export function positionAt(trip: Trip, elapsed: number): Position {
  const last = trip.coords[trip.coords.length - 1];
  if (trip.segMin.length === 0) return { segIdx: 0, frac: 1, latlng: last, done: true };
  let t = Math.max(0, elapsed);
  for (let i = 0; i < trip.segMin.length; i++) {
    const d = trip.segMin[i];
    if (t < d) {
      const frac = d === 0 ? 1 : t / d;
      const [a, b] = [trip.coords[i], trip.coords[i + 1]];
      return { segIdx: i, frac, latlng: [a[0] + (b[0] - a[0]) * frac, a[1] + (b[1] - a[1]) * frac], done: false };
    }
    t -= d;
  }
  return { segIdx: trip.segMin.length - 1, frac: 1, latlng: last, done: true };
}

/**
 * চলার মাঝে replan এর জায়গা: গাড়ি এখন যে অংশে, তার শেষ node (সেখানে না পৌঁছে ঘোরা যায় না)।
 * ফেরত দেয় সেই node এর index।
 */
export function replanIndex(trip: Trip, pos: Position): number {
  return pos.done ? trip.nodes.length - 1 : pos.segIdx + 1;
}

/** `at` index পর্যন্ত পুরনো route রেখে বাকিটা নতুন route দিয়ে বদলানো। নতুন route `nodes[at]` থেকে শুরু। */
export function spliceTrip(trip: Trip, at: number, next: Trip): Trip {
  if (next.nodes[0] !== trip.nodes[at]) throw new Error("নতুন route বর্তমান node থেকে শুরু হয়নি");
  return {
    nodes: [...trip.nodes.slice(0, at), ...next.nodes],
    coords: [...trip.coords.slice(0, at), ...next.coords],
    segMin: [...trip.segMin.slice(0, at), ...next.segMin],
  };
}
