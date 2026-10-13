import L from "leaflet";
import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Circle, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";
import { algorithmColor, COST_BLIND, type Theme } from "../lib/algorithms";
import { type ExploredSeries, ExploredLayer } from "../lib/exploredLayer";
import { nearestSegment } from "../lib/geometry";
import { mapColors } from "../lib/theme";
import { algorithmLabels, hotspotLabels, strings } from "../strings";
import type { TripBanner } from "../hooks/useTrip";
import type { AlgorithmName, EdgeBreakdown, Hotspot, HotspotType, LatLngPair, NearestEdge, SearchResultOut, SnappedNode } from "../types";
import { Legend } from "./Legend";

const DHAKA_CENTER: LatLngPair = [23.78, 90.4];
// Dark mode এ আলাদা tile provider না (CARTO এখন API key চায়), একই OSM tile CSS filter দিয়ে অন্ধকার (index.css)
const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';

function pin(color: string, label: string): L.DivIcon {
  return L.divIcon({
    className: "map-pin",
    html: `<div style="display:flex;flex-direction:column;align-items:center;transform:translateY(-6px)">
      <div style="background:${color};color:#fff;font:600 11px 'Hind Siliguri',sans-serif;padding:1px 6px;border-radius:4px;white-space:nowrap">${label}</div>
      <div style="width:12px;height:12px;border-radius:50%;background:${color};border:2px solid #fff;box-shadow:0 0 0 1px ${color}"></div></div>`,
    iconSize: [60, 34],
    iconAnchor: [30, 34],
  });
}

const blockIcon = L.divIcon({
  className: "map-pin",
  html: `<div style="width:22px;height:22px;border-radius:50%;background:var(--danger);color:#fff;display:grid;place-items:center;font:700 14px sans-serif;border:2px solid #fff">✕</div>`,
  iconSize: [22, 22],
  iconAnchor: [11, 11],
});

function hotspotIcon(type: HotspotType): L.DivIcon {
  return L.divIcon({
    className: "map-pin",
    html: `<div style="font-size:15px;line-height:1;opacity:.85">${hotspotLabels[type].icon}</div>`,
    iconSize: [18, 18],
    iconAnchor: [9, 9],
  });
}

export interface TripView {
  algorithm: AlgorithmName;
  traveled: LatLngPair[];
  remaining: LatLngPair[];
  oldRemaining: LatLngPair[] | null;
  vehicle: LatLngPair;
  vehicleIcon: string;
  banner: TripBanner | null;
}

function vehicleIcon(emoji: string): L.DivIcon {
  return L.divIcon({
    className: "map-pin",
    html: `<div style="font-size:26px;line-height:1;filter:drop-shadow(0 1px 2px rgba(0,0,0,.5))">${emoji}</div>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  });
}

function Banner({ banner, onClose }: { banner: TripBanner; onClose: () => void }) {
  const t = strings.trip;
  const changed = ["blocked_node_on_path", "impassable_edge_on_path", "better_route_found"].includes(banner.reason);
  const bad = banner.reason === "no_route" || banner.reason === "error";
  let detail: string | null = null;
  if (banner.reason === "error") detail = banner.message ?? null;
  else if (banner.oldCost !== null && banner.newCost !== null && banner.reason !== "no_change") detail = t.delta(banner.newCost - banner.oldCost);
  else if (banner.oldCost === null && banner.newCost !== null) detail = t.newCost(banner.newCost);
  return (
    <div
      role="status"
      className={`absolute left-1/2 top-3 z-[1000] flex max-w-lg -translate-x-1/2 items-start gap-3 rounded-md border bg-surface-1 px-4 py-2.5 shadow-lg ${bad ? "border-danger" : changed ? "border-accent" : "border-line"}`}
    >
      <span aria-hidden className="text-lg">{bad ? "⛔" : changed ? "↻" : "✓"}</span>
      <div className="text-sm">
        <div className="font-semibold text-ink-1">{t.reason[banner.reason]}</div>
        {detail && <div className="text-ink-2">{detail}</div>}
        {changed && (
          <div className="mt-1 flex items-center gap-3 text-xs text-ink-3">
            <span className="flex items-center gap-1"><svg width="18" height="4" aria-hidden><line x1="0" y1="2" x2="18" y2="2" stroke="currentColor" strokeWidth="2" strokeDasharray="4 3" /></svg>{t.oldRoute}</span>
            <span>{t.newRoute}: {t.brightLine}</span>
          </div>
        )}
      </div>
      <button type="button" onClick={onClose} className="text-ink-3 hover:text-ink-1" aria-label={t.close}>✕</button>
    </div>
  );
}

interface Hover {
  edge: EdgeBreakdown;
  algorithm: SearchResultOut["algorithm"];
  x: number;
  y: number;
}

export interface MapViewProps {
  theme: Theme;
  start: SnappedNode | null;
  goal: SnappedNode | null;
  blocked: SnappedNode[];
  workZones: NearestEdge[];
  hotspots: Hotspot[];
  visibleHotspots: Set<HotspotType>;
  results: SearchResultOut[];
  step: number;
  fitKey: number;
  onMapClick: (lat: number, lng: number) => void;
  onDragMarker: (which: "start" | "goal", lat: number, lng: number) => void;
  onRemoveBlocked: (node: number) => void;
  onRemoveWorkZone: (u: number, v: number) => void;
  onToggleHotspot: (t: HotspotType) => void;
  trip: TripView | null;
  onDismissBanner: () => void;
}

function ClickHandler({ onClick }: { onClick: (lat: number, lng: number) => void }) {
  useMapEvents({ click: (e) => onClick(e.latlng.lat, e.latlng.lng) });
  return null;
}

/** নতুন preset বা route এ map কে start আর goal এর দিকে নিয়ে যাওয়া */
function FitBounds({ start, goal, fitKey }: { start: SnappedNode | null; goal: SnappedNode | null; fitKey: number }) {
  const map = useMap();
  useEffect(() => {
    if (fitKey && start && goal) {
      map.fitBounds(L.latLngBounds([start.lat, start.lng], [goal.lat, goal.lng]), { padding: [60, 60] });
    }
    // শুধু fitKey বদলালে, marker টানলে না
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey]);
  return null;
}

function Explored({ series, step }: { series: ExploredSeries[]; step: number }) {
  const map = useMap();
  const layer = useRef<ExploredLayer | null>(null);
  useEffect(() => {
    const l = new ExploredLayer();
    l.addTo(map);
    layer.current = l;
    return () => {
      l.remove();
    };
  }, [map]);
  useEffect(() => layer.current?.setSeries(series), [series]);
  useEffect(() => layer.current?.setStep(step), [step]);
  return null;
}

function HoverCard({ hover, theme }: { hover: Hover; theme: Theme }) {
  const e = hover.edge;
  const rows: [string, string][] = [
    [strings.hover.base, `${e.base_min.toFixed(2)} ${strings.hover.minutes}`],
    [strings.hover.traffic, `× ${e.f_traffic.toFixed(2)}`],
    [strings.hover.rain, `× ${e.f_rain.toFixed(2)}`],
    [strings.hover.work, `× ${e.f_work.toFixed(2)}`],
    [strings.hover.uncertainty, e.U.toFixed(2)],
    [strings.hover.risk, e.R.toFixed(2)],
  ];
  return (
    <div
      className="pointer-events-none absolute z-[1000] w-56 rounded-md border border-line bg-surface-1 p-2.5 text-xs shadow-lg"
      style={{ left: hover.x + 14, top: hover.y + 14 }}
    >
      <div className="text-base font-semibold text-ink-1">
        {e.cost_min.toFixed(2)} <span className="text-xs font-normal text-ink-2">{strings.hover.minutes}</span>
      </div>
      <div className="mb-1.5 flex items-center gap-1.5 text-ink-2">
        <span className="inline-block h-0.5 w-3" style={{ background: algorithmColor(hover.algorithm, theme) }} />
        {algorithmLabels[hover.algorithm]} · {e.name ?? strings.hover.unnamed}
        <span className="text-ink-3">({e.highway})</span>
      </div>
      <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-ink-2">{k}</dt>
            <dd className="text-right font-medium tabular-nums text-ink-1">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function MapViewInner(props: MapViewProps) {
  const { theme, start, goal, results, step } = props;
  const [hover, setHover] = useState<Hover | null>(null);
  const colors = mapColors(theme);

  const trip = props.trip;
  const tripActive = trip !== null;
  const series = useMemo<ExploredSeries[]>(
    () => (tripActive ? [] : results.map((r) => ({ color: algorithmColor(r.algorithm, theme), points: r.explored }))),
    [results, theme, tripActive],
  );

  // একই path এ একাধিক algorithm থাকলে সবাই যাতে দেখা যায়: আগেরটা চওড়া, পরেরটা সরু
  const paths = tripActive
    ? []
    : results
        .map((r, i) => ({ r, i }))
        .filter(({ r }) => r.status === "found" && r.path.length > 1 && step >= r.explored.length);
  const vIcon = useMemo(() => vehicleIcon(trip?.vehicleIcon ?? "🚗"), [trip?.vehicleIcon]);

  const startIcon = useMemo(() => pin("var(--start)", strings.legend.start), []);
  const goalIcon = useMemo(() => pin("var(--goal)", strings.legend.goal), []);

  return (
    <div className="relative h-full w-full">
      <MapContainer center={DHAKA_CENTER} zoom={12} preferCanvas className="h-full w-full" zoomControl={false}>
        <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} />
        <ClickHandler onClick={props.onMapClick} />
        <FitBounds start={start} goal={goal} fitKey={props.fitKey} />
        <Explored series={series} step={step} />

        {props.hotspots
          .filter((h) => props.visibleHotspots.has(h.type))
          .map((h) => (
            <Circle
              key={h.id}
              center={[h.lat, h.lng]}
              radius={h.radius_m}
              pathOptions={{ color: colors.hotspot, weight: 1, dashArray: "4 4", fillOpacity: 0.06 }}
              interactive={false}
            />
          ))}
        {props.hotspots
          .filter((h) => props.visibleHotspots.has(h.type))
          .map((h) => (
            <Marker key={`${h.id}-icon`} position={[h.lat, h.lng]} icon={hotspotIcon(h.type)} keyboard={false}>
              <Tooltip direction="top" offset={[0, -8]}>
                <strong>{h.name}</strong> · {hotspotLabels[h.type].name}
                {h.note && <div className="max-w-56 whitespace-normal text-ink-3">{h.note}</div>}
              </Tooltip>
            </Marker>
          ))}

        {paths.map(({ r, i }) => (
          <Polyline
            key={r.algorithm}
            positions={r.path}
            pathOptions={{
              color: algorithmColor(r.algorithm, theme),
              weight: Math.max(3, 16 - i * 3),              // প্রতি ধাপে দুই পাশে ১.৫ px দেখা যায়
              opacity: 1,
              dashArray: COST_BLIND.has(r.algorithm) ? "10 7" : undefined,
              lineCap: "round",
            }}
            eventHandlers={{
              mousemove: (e) => {
                const idx = nearestSegment(r.path, e.latlng.lat, e.latlng.lng);
                if (idx >= 0) setHover({ edge: r.path_edges[idx], algorithm: r.algorithm, x: e.containerPoint.x, y: e.containerPoint.y });
              },
              mouseout: () => setHover(null),
            }}
          />
        ))}

        {trip?.oldRemaining && (
          <Polyline positions={trip.oldRemaining} interactive={false}
            pathOptions={{ color: colors.hotspot, weight: 5, opacity: 0.9, dashArray: "8 8" }} />
        )}
        {trip && (
          <>
            <Polyline positions={trip.traveled} interactive={false}
              pathOptions={{ color: algorithmColor(trip.algorithm, theme), weight: 6, opacity: 0.4, lineCap: "round" }} />
            <Polyline positions={trip.remaining} interactive={false}
              pathOptions={{ color: algorithmColor(trip.algorithm, theme), weight: 8, opacity: 1, lineCap: "round" }} />
          </>
        )}

        {props.workZones.map((wz) => (
          <Polyline
            key={`${wz.u}-${wz.v}`}
            positions={wz.coords}
            pathOptions={{ color: colors.work, weight: 8, opacity: 0.85, dashArray: "2 6" }}
            eventHandlers={{ click: (e) => { L.DomEvent.stopPropagation(e); props.onRemoveWorkZone(wz.u, wz.v); } }}
          >
            <Tooltip>{wz.name ?? strings.hover.unnamed}</Tooltip>
          </Polyline>
        ))}
        {props.blocked.map((b) => (
          <Marker
            key={b.node}
            position={[b.lat, b.lng]}
            icon={blockIcon}
            eventHandlers={{ click: () => props.onRemoveBlocked(b.node) }}
          />
        ))}

        {start && (
          <Marker position={[start.lat, start.lng]} icon={startIcon} draggable
            eventHandlers={{ dragend: (e) => { const p = (e.target as L.Marker).getLatLng(); props.onDragMarker("start", p.lat, p.lng); } }} />
        )}
        {goal && (
          <Marker position={[goal.lat, goal.lng]} icon={goalIcon} draggable
            eventHandlers={{ dragend: (e) => { const p = (e.target as L.Marker).getLatLng(); props.onDragMarker("goal", p.lat, p.lng); } }} />
        )}
        {trip && <Marker position={trip.vehicle} icon={vIcon} interactive={false} keyboard={false} zIndexOffset={1000} />}
      </MapContainer>

      {trip?.banner && <Banner banner={trip.banner} onClose={props.onDismissBanner} />}

      {hover && <HoverCard hover={hover} theme={theme} />}
      <Legend theme={theme} results={results} visibleHotspots={props.visibleHotspots} onToggleHotspot={props.onToggleHotspot} />
    </div>
  );
}

export const MapView = memo(MapViewInner);
