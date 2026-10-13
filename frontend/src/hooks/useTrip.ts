import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { positionAt, replanIndex, spliceTrip, tripFromResult, type Trip } from "../lib/trip";
import type { AlgorithmName, LatLngPair, ReplanReason, ScenarioIn, SearchResultOut } from "../types";

export interface TripBanner {
  reason: ReplanReason | "error";
  oldCost: number | null;
  newCost: number | null;
  message?: string;
}

export interface TripState {
  trip: Trip;
  algorithm: AlgorithmName;
  departureMin: number;
  elapsed: number;                 // simulation মিনিট
  running: boolean;
  replanning: boolean;
  ended: "arrived" | "no_route" | null;
  oldRemaining: LatLngPair[] | null;
  banner: TripBanner | null;
  replans: number;
}

export const SIM_SPEEDS = [0.5, 1, 2, 5, 10];     // simulation মিনিট প্রতি সেকেন্ড; ১ = spec এর ১ সেকেন্ড = ১ মিনিট

export function useTrip() {
  const [state, setState] = useState<TripState | null>(null);
  const [speedIdx, setSpeedIdx] = useState(1);
  const ref = useRef(state);
  ref.current = state;
  const speedRef = useRef(SIM_SPEEDS[speedIdx]);
  speedRef.current = SIM_SPEEDS[speedIdx];

  const moving = !!state && state.running && !state.replanning && !state.ended;
  useEffect(() => {
    if (!moving) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      setState((s) => {
        if (!s) return s;
        const elapsed = s.elapsed + dt * speedRef.current;
        return positionAt(s.trip, elapsed).done ? { ...s, elapsed, running: false, ended: "arrived" } : { ...s, elapsed };
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [moving]);

  const start = useCallback((r: SearchResultOut, departureMin: number) => {
    setState({
      trip: tripFromResult(r), algorithm: r.algorithm, departureMin, elapsed: 0, running: true,
      replanning: false, ended: null, oldRemaining: null, banner: null, replans: 0,
    });
  }, []);

  const stop = useCallback(() => setState(null), []);
  const pause = useCallback(() => setState((s) => (s ? { ...s, running: false } : s)), []);
  const resume = useCallback(() => setState((s) => (s && !s.ended ? { ...s, running: true } : s)), []);
  const dismissBanner = useCallback(() => setState((s) => (s ? { ...s, banner: null } : s)), []);

  /** নতুন অবস্থায় বাকি route আবার হিসাব। `scenarioAt` এখনকার simulation সময় থেকে scenario বানায়। */
  const replan = useCallback(async (scenarioAt: (timeMin: number) => ScenarioIn) => {
    const s = ref.current;
    if (!s || s.ended || s.replanning) return;
    const at = replanIndex(s.trip, positionAt(s.trip, s.elapsed));
    if (at >= s.trip.nodes.length - 1) return;                  // গন্তব্যের ঠিক আগে, ঘোরার জায়গা নেই
    setState((st) => (st ? { ...st, replanning: true } : st));  // উত্তর আসা পর্যন্ত গাড়ি থামে
    const [glat, glng] = s.trip.coords[s.trip.coords.length - 1];
    try {
      const res = await api.replan({
        current_node: s.trip.nodes[at],
        goal: { lat: glat, lng: glng },
        remaining_path: s.trip.nodes.slice(at),
        scenario: scenarioAt(s.departureMin + s.elapsed),
        algorithm: s.algorithm,
        include_explored: false,
      });
      const banner: TripBanner = { reason: res.reason, oldCost: res.old_remaining_cost_min, newCost: res.new_cost_min };
      setState((st) => {
        if (!st) return st;
        if (res.changed && res.result.status === "found") {
          return {
            ...st, trip: spliceTrip(st.trip, at, tripFromResult(res.result)), oldRemaining: st.trip.coords.slice(at),
            banner, replanning: false, replans: st.replans + 1,
          };
        }
        if (res.reason === "no_route") return { ...st, banner, replanning: false, running: false, ended: "no_route" };
        return { ...st, banner, replanning: false };
      });
    } catch (e) {
      const message = e instanceof ApiError ? e.message : String(e);
      setState((st) => (st ? { ...st, replanning: false, banner: { reason: "error", oldCost: null, newCost: null, message } } : st));
    }
  }, []);

  return { state, start, stop, pause, resume, replan, dismissBanner, speedIdx, setSpeedIdx };
}
