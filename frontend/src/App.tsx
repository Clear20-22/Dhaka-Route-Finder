import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { ControlPanel, type MapMode, type ScenarioState, SPEEDS } from "./components/ControlPanel";
import { MapView, type TripView } from "./components/MapView";
import { ReplanPanel } from "./components/ReplanPanel";
import { ResultsTable } from "./components/ResultsTable";
import { useAnimation } from "./hooks/useAnimation";
import { useTrip } from "./hooks/useTrip";
import type { Theme } from "./lib/algorithms";
import { buildScenario, buildSearchRequest, toggleBlocked, toggleWorkZone } from "./lib/request";
import { initialTheme, saveTheme } from "./lib/theme";
import { positionAt } from "./lib/trip";
import { presetRoutes, strings } from "./strings";
import { HOTSPOT_TYPES, type AlgorithmName, type Hotspot, type HotspotType, type NearestEdge, type SearchResponse, type SnappedNode } from "./types";

const SEARCH_DEBOUNCE_MS = 350;
const VEHICLE_ICON: Record<string, string> = { ambulance: "🚑", bus_truck: "🚌" };

function message(e: unknown): string {
  return e instanceof ApiError ? e.message : `${strings.errors.server}: ${String(e)}`;
}

export default function App() {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [mode, setMode] = useState<MapMode>("route");
  const [start, setStart] = useState<SnappedNode | null>(null);
  const [goal, setGoal] = useState<SnappedNode | null>(null);
  const [blocked, setBlocked] = useState<SnappedNode[]>([]);
  const [workZones, setWorkZones] = useState<NearestEdge[]>([]);
  const [scenario, setScenario] = useState<ScenarioState>({
    timeMin: 17 * 60 + 30, day: "SUN", month: 7, rainMm: 0, hoursSinceRain: 0, profile: "general",
  });
  const [algorithms, setAlgorithms] = useState<AlgorithmName[]>(["astar", "ucs", "greedy", "bfs"]);
  const [hotspots, setHotspots] = useState<Hotspot[]>([]);
  const [visibleHotspots, setVisibleHotspots] = useState<Set<HotspotType>>(new Set(HOTSPOT_TYPES));
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fitKey, setFitKey] = useState(0);
  const [speedIdx, setSpeedIdx] = useState(4);
  const trip = useTrip();
  const tripActive = trip.state !== null;
  const tripActiveRef = useRef(tripActive);
  tripActiveRef.current = tripActive;

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    saveTheme(theme);
  }, [theme]);

  useEffect(() => {
    api.hotspots().then(setHotspots).catch((e) => setError(message(e)));
  }, []);

  // প্রতিটা পরিবর্তনের পর cost নতুন করে হিসাব আর algorithm আবার চালানো (docs/CONCEPT.md ২ক)
  useEffect(() => {
    if (!start || !goal || algorithms.length === 0 || tripActive) return;   // যাত্রা চলাকালে replan করে
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      setLoading(true);
      api
        .search(buildSearchRequest(start, goal, algorithms, scenario, blocked, workZones), ctrl.signal)
        .then((r) => {
          setResponse(r);
          setError(null);
        })
        .catch((e) => {
          if (!(e instanceof DOMException && e.name === "AbortError")) setError(message(e));
        })
        .finally(() => {
          if (!ctrl.signal.aborted) setLoading(false);
        });
    }, SEARCH_DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [start, goal, algorithms, scenario, blocked, workZones, tripActive]);

  // যাত্রা চলাকালে অবস্থা বদলালে বাকি route আবার হিসাব (docs/SPEC.md ১০)
  const { replan } = trip;
  useEffect(() => {
    if (!tripActiveRef.current) return;
    const timer = setTimeout(() => replan((timeMin) => buildScenario(scenario, blocked, workZones, timeMin)), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // রওনার সময় বদলালে না, শুধু শহরের অবস্থা বদলালে
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [blocked, workZones, scenario.rainMm, scenario.hoursSinceRain, scenario.profile, scenario.month, replan]);

  const tripView = useMemo<TripView | null>(() => {
    const s = trip.state;
    if (!s) return null;
    const pos = positionAt(s.trip, s.elapsed);
    return {
      algorithm: s.algorithm,
      traveled: [...s.trip.coords.slice(0, pos.segIdx + 1), pos.latlng],
      remaining: [pos.latlng, ...s.trip.coords.slice(pos.segIdx + 1)],
      oldRemaining: s.oldRemaining,
      vehicle: pos.latlng,
      vehicleIcon: VEHICLE_ICON[scenario.profile] ?? "🚗",
      banner: s.banner,
    };
  }, [trip.state, scenario.profile]);

  const results = useMemo(() => response?.results ?? [], [response]);
  const total = useMemo(() => Math.max(0, ...results.map((r) => r.explored.length)), [results]);
  const anim = useAnimation(total, SPEEDS[speedIdx], response);

  const snap = useCallback(async (lat: number, lng: number) => {
    try {
      return await api.nearestNode(lat, lng);
    } catch (e) {
      setError(message(e));
      return null;
    }
  }, []);

  const onMapClick = useCallback(
    async (lat: number, lng: number) => {
      try {
        if (mode === "route") {
          if (tripActiveRef.current) return;                     // যাত্রা চলাকালে route বদলানো যায় না
          const n = await snap(lat, lng);
          if (!n) return;
          if (!start || goal) {
            setStart(n);
            setGoal(null);
            setResponse(null);
          } else {
            setGoal(n);
          }
        } else if (mode === "blockade") {
          const n = await snap(lat, lng);
          if (n) setBlocked((b) => toggleBlocked(b, n));
        } else {
          const e = await api.nearestEdge(lat, lng);
          setWorkZones((w) => toggleWorkZone(w, e));
        }
      } catch (e) {
        setError(message(e));
      }
    },
    [mode, start, goal, snap],
  );

  const onDragMarker = useCallback(
    async (which: "start" | "goal", lat: number, lng: number) => {
      const n = await snap(lat, lng);
      if (n) (which === "start" ? setStart : setGoal)(n);
    },
    [snap],
  );

  const onPreset = useCallback(
    async (i: number) => {
      const p = presetRoutes[i];
      const [s, g] = await Promise.all([snap(p.start[0], p.start[1]), snap(p.goal[0], p.goal[1])]);
      if (s && g) {
        setStart(s);
        setGoal(g);
        setFitKey((k) => k + 1);
      }
    },
    [snap],
  );

  return (
    <div className="flex h-full font-sans">
      <ControlPanel
        theme={theme}
        onToggleTheme={() => setTheme(theme === "dark" ? "light" : "dark")}
        mode={mode}
        onMode={setMode}
        start={start}
        goal={goal}
        onPreset={onPreset}
        onSwap={() => { setStart(goal); setGoal(start); }}
        onResetRoute={() => { setStart(null); setGoal(null); setResponse(null); }}
        blockedCount={blocked.length}
        workZoneCount={workZones.length}
        onClearBlocked={() => setBlocked([])}
        onClearWorkZones={() => setWorkZones([])}
        scenario={scenario}
        onScenario={setScenario}
        algorithms={algorithms}
        onAlgorithms={setAlgorithms}
        anim={{ ...anim, total }}
        speedIdx={speedIdx}
        onSpeedIdx={setSpeedIdx}
        tripActive={tripActive}
        tripSection={<ReplanPanel trip={trip} results={results} departureMin={scenario.timeMin} />}
      />
      <main className="flex min-w-0 flex-1 flex-col">
        <div className="relative min-h-0 flex-1">
          <MapView
            theme={theme}
            start={start}
            goal={goal}
            blocked={blocked}
            workZones={workZones}
            hotspots={hotspots}
            visibleHotspots={visibleHotspots}
            results={results}
            step={anim.step}
            fitKey={fitKey}
            trip={tripView}
            onDismissBanner={trip.dismissBanner}
            onMapClick={onMapClick}
            onDragMarker={onDragMarker}
            onRemoveBlocked={(node) => setBlocked((b) => b.filter((x) => x.node !== node))}
            onRemoveWorkZone={(u, v) => setWorkZones((w) => w.filter((x) => !(x.u === u && x.v === v)))}
            onToggleHotspot={(t) =>
              setVisibleHotspots((s) => {
                const next = new Set(s);
                if (next.has(t)) next.delete(t);
                else next.add(t);
                return next;
              })
            }
          />
        </div>
        <ResultsTable theme={theme} results={results} loading={loading} warnings={response?.warnings ?? []} error={error} />
      </main>
    </div>
  );
}
