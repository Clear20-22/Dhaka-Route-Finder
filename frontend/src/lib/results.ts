import type { SearchResultOut } from "../types";
import { OPTIMAL } from "./algorithms";

/** এই run এর optimal algorithm গুলোর মধ্যে সবচেয়ে কম cost; কোনোটা না চললে বা না পেলে null। */
export function bestOptimalCost(results: SearchResultOut[]): number | null {
  const costs = results
    .filter((r) => OPTIMAL.has(r.algorithm) && r.status === "found" && r.cost_min !== null)
    .map((r) => r.cost_min as number);
  return costs.length ? Math.min(...costs) : null;
}

/** Cost ÷ সেরা optimal cost; ১.০০ মানে optimal। হিসাব না করা গেলে null। */
export function costRatio(r: SearchResultOut, best: number | null): number | null {
  if (best === null || r.cost_min === null) return null;
  return best === 0 ? (r.cost_min === 0 ? 1 : null) : r.cost_min / best;
}

/** সবচেয়ে কম cost এর algorithm গুলো (সমান হলে একাধিক)। */
export function cheapest(results: SearchResultOut[]): Set<string> {
  const found = results.filter((r) => r.cost_min !== null);
  if (!found.length) return new Set();
  const min = Math.min(...found.map((r) => r.cost_min as number));
  return new Set(found.filter((r) => Math.abs((r.cost_min as number) - min) < 1e-6).map((r) => r.algorithm));
}
