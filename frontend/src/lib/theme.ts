import type { Theme } from "./algorithms";

// Canvas এ আঁকা জিনিস (Leaflet preferCanvas) CSS variable বোঝে না, তাই hex। index.css এর সাথে মিল রেখে।
const MAP_COLORS: Record<Theme, { hotspot: string; work: string }> = {
  light: { hotspot: "#74736e", work: "#ec835a" },
  dark: { hotspot: "#9a998f", work: "#ec835a" },
};

export function mapColors(theme: Theme) {
  return MAP_COLORS[theme];
}

const KEY = "dsrf-theme";

export function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    /* private window এ storage না থাকতে পারে */
  }
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function saveTheme(theme: Theme): void {
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    /* ঠিক আছে, শুধু মনে থাকবে না */
  }
}
