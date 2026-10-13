import { strings } from "./strings";
import type { GraphMeta, Hotspot, NearestEdge, ReplanRequest, ReplanResponse, SearchRequest, SearchResponse, SnappedNode } from "./types";

const BASE = import.meta.env.VITE_API_URL ?? "";

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(strings.errors.network);
  }
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    // Backend বন্ধ থাকলে Vite এর proxy খালি body সহ 5xx দেয়; backend নিজে crash করলে body তে লেখা থাকে
    if (res.status >= 500 && !text.trim()) throw new ApiError(strings.errors.network);
    let detail = text;
    try {
      const body = JSON.parse(text);
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* JSON না হলে লেখাটাই */
    }
    throw new ApiError(`${strings.errors.server} (${res.status})${detail ? `: ${detail}` : ""}`);
  }
  return res.json() as Promise<T>;
}

const q = (lat: number, lng: number) => `lat=${lat}&lng=${lng}`;

export const api = {
  meta: () => request<GraphMeta>("/api/graph/meta"),
  hotspots: () => request<{ hotspots: Hotspot[] }>("/api/hotspots").then((r) => r.hotspots),
  nearestNode: (lat: number, lng: number) => request<SnappedNode>(`/api/nearest-node?${q(lat, lng)}`),
  nearestEdge: (lat: number, lng: number) => request<NearestEdge>(`/api/nearest-edge?${q(lat, lng)}`),
  search: (body: SearchRequest, signal?: AbortSignal) =>
    request<SearchResponse>("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    }),
  replan: (body: ReplanRequest) =>
    request<ReplanResponse>("/api/replan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
};
