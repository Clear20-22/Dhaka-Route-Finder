import { algorithmColor, COST_BLIND, type Theme } from "../lib/algorithms";
import { algorithmLabels, hotspotLabels, strings } from "../strings";
import { HOTSPOT_TYPES, type HotspotType, type SearchResultOut } from "../types";

interface Props {
  theme: Theme;
  results: SearchResultOut[];
  visibleHotspots: Set<HotspotType>;
  onToggleHotspot: (t: HotspotType) => void;
}

export function Legend({ theme, results, visibleHotspots, onToggleHotspot }: Props) {
  return (
    <div className="absolute right-3 top-3 z-[900] w-48 rounded-md border border-line bg-surface-1/95 p-2.5 text-xs shadow">
      {results.length > 0 && (
        <ul className="mb-2 space-y-1">
          {results.map((r) => (
            <li key={r.algorithm} className="flex items-center gap-2 text-ink-1">
              <svg width="22" height="6" aria-hidden>
                <line x1="1" y1="3" x2="21" y2="3" stroke={algorithmColor(r.algorithm, theme)} strokeWidth="3"
                  strokeLinecap="round" strokeDasharray={COST_BLIND.has(r.algorithm) ? "5 3" : undefined} />
              </svg>
              {algorithmLabels[r.algorithm]}
            </li>
          ))}
        </ul>
      )}
      <div className="mb-1 font-semibold text-ink-2">{strings.legend.hotspots}</div>
      <ul className="space-y-0.5">
        {HOTSPOT_TYPES.map((t) => (
          <li key={t}>
            <label className="flex cursor-pointer items-center gap-2 text-ink-1">
              <input type="checkbox" checked={visibleHotspots.has(t)} onChange={() => onToggleHotspot(t)} />
              <span aria-hidden>{hotspotLabels[t].icon}</span>
              {hotspotLabels[t].name}
            </label>
          </li>
        ))}
      </ul>
    </div>
  );
}
