import type { AlgorithmName } from "../types";

// Validated categorical palette (dataviz skill এর reference palette, light ও dark আলাদা step)।
// রং algorithm এর সাথে বাঁধা, কয়টা বাছাই করা তার উপর না।
const COLORS: Record<AlgorithmName, { light: string; dark: string }> = {
  astar: { light: "#2a78d6", dark: "#3987e5" },
  ucs: { light: "#eb6834", dark: "#d95926" },
  bidirectional: { light: "#1baf7a", dark: "#199e70" },
  greedy: { light: "#eda100", dark: "#c98500" },
  bfs: { light: "#e87ba4", dark: "#d55181" },
  dfs: { light: "#008300", dark: "#008300" },
  ids: { light: "#6250d6", dark: "#9085e9" },
};

export const OPTIMAL: ReadonlySet<AlgorithmName> = new Set(["astar", "ucs", "bidirectional"]);

// Cost দেখে না: map এ দাগ কাটা লাইন, যাতে রং ছাড়াও আলাদা করা যায়
export const COST_BLIND: ReadonlySet<AlgorithmName> = new Set(["bfs", "dfs", "ids"]);

export type Theme = "light" | "dark";

export function algorithmColor(a: AlgorithmName, theme: Theme): string {
  return COLORS[a][theme];
}
