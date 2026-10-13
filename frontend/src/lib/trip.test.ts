import { describe, expect, it } from "vitest";
import { positionAt, replanIndex, spliceTrip, totalMinutes, travelMinutes, type Trip } from "./trip";

// 1 → 2 → 3 → 4, প্রতিটা অংশ ২, ৪, ২ মিনিট
const trip: Trip = {
  nodes: [1, 2, 3, 4],
  coords: [[0, 0], [0, 1], [0, 2], [0, 3]],
  segMin: [2, 4, 2],
};

describe("trip", () => {
  it("travel time ignores risk and uncertainty", () => {
    expect(travelMinutes({ from: 1, to: 2, name: null, highway: "primary", base_min: 2, f_traffic: 3,
      f_rain: 1.5, f_work: 1, U: 1, R: 5, cost_min: 99 })).toBe(9);
  });

  it("total", () => expect(totalMinutes(trip)).toBe(8));

  it("interpolates along a segment", () => {
    const p = positionAt(trip, 4);                  // ২ মিনিটে node 2, তারপর ৪ এর অর্ধেক
    expect(p.segIdx).toBe(1);
    expect(p.frac).toBeCloseTo(0.5);
    expect(p.latlng).toEqual([0, 1.5]);
    expect(p.done).toBe(false);
  });

  it("is done at the end", () => {
    const p = positionAt(trip, 100);
    expect(p.done).toBe(true);
    expect(p.latlng).toEqual([0, 3]);
  });

  it("replans from the end of the current segment", () => {
    expect(replanIndex(trip, positionAt(trip, 3))).toBe(2);       // ২য় অংশে, তাই node 3 থেকে
    expect(replanIndex(trip, positionAt(trip, 100))).toBe(3);
  });

  it("splices a new route keeping the travelled part", () => {
    const next: Trip = { nodes: [3, 9, 4], coords: [[0, 2], [1, 2], [0, 3]], segMin: [5, 5] };
    const s = spliceTrip(trip, 2, next);
    expect(s.nodes).toEqual([1, 2, 3, 9, 4]);
    expect(s.segMin).toEqual([2, 4, 5, 5]);
    // splice এর আগের অংশে গাড়ির অবস্থান বদলায় না
    expect(positionAt(s, 4)).toEqual(positionAt(trip, 4));
  });

  it("rejects a route that does not start at the replan node", () => {
    expect(() => spliceTrip(trip, 2, { nodes: [9, 4], coords: [[1, 2], [0, 3]], segMin: [1] })).toThrow();
  });
});
