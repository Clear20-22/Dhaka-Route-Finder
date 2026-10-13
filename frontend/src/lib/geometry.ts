import type { LatLngPair } from "../types";

/** Path এর কোন segment (i → i+1) বিন্দুর সবচেয়ে কাছে; ছোট এলাকায় সমতল ধরে হিসাব। */
export function nearestSegment(path: LatLngPair[], lat: number, lng: number): number {
  if (path.length < 2) return -1;
  const kx = Math.cos((lat * Math.PI) / 180);       // longitude এর এক ডিগ্রি ছোট হয়
  let best = -1;
  let bestD = Infinity;
  for (let i = 0; i < path.length - 1; i++) {
    const [ay, ax0] = path[i];
    const [by, bx0] = path[i + 1];
    const ax = ax0 * kx, bx = bx0 * kx, px = lng * kx;
    const dx = bx - ax, dy = by - ay;
    const len2 = dx * dx + dy * dy;
    const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (lat - ay) * dy) / len2));
    const ex = ax + t * dx - px, ey = ay + t * dy - lat;
    const d = ex * ex + ey * ey;
    if (d < bestD) {
      bestD = d;
      best = i;
    }
  }
  return best;
}
