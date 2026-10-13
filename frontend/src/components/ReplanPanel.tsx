import { useState } from "react";
import type { useTrip } from "../hooks/useTrip";
import { SIM_SPEEDS } from "../hooks/useTrip";
import { minutesToHHMM } from "../lib/format";
import { positionAt, totalMinutes } from "../lib/trip";
import { algorithmLabels, strings } from "../strings";
import type { AlgorithmName, SearchResultOut } from "../types";

interface Props {
  trip: ReturnType<typeof useTrip>;
  results: SearchResultOut[];
  departureMin: number;
}

const btnCls = "rounded-md border border-line bg-surface-2 px-2.5 py-1 text-sm text-ink-1 hover:border-accent disabled:opacity-40";
const fieldCls = "w-full rounded-md border border-line bg-surface-1 px-2 py-1 text-sm text-ink-1";

export function ReplanPanel({ trip, results, departureMin }: Props) {
  const found = results.filter((r) => r.status === "found" && r.path.length > 1);
  const [choice, setChoice] = useState<AlgorithmName | null>(null);
  const selected = found.find((r) => r.algorithm === choice) ?? found.find((r) => r.algorithm === "astar") ?? found[0];
  const s = trip.state;
  const t = strings.trip;

  if (!s) {
    return (
      <div>
        {found.length === 0 ? (
          <p className="text-xs text-ink-3">{t.needRoute}</p>
        ) : (
          <>
            <label className="block text-sm text-ink-2">
              {t.follow}
              <select className={fieldCls} value={selected?.algorithm} onChange={(e) => setChoice(e.target.value as AlgorithmName)}>
                {found.map((r) => <option key={r.algorithm} value={r.algorithm}>{algorithmLabels[r.algorithm]}</option>)}
              </select>
            </label>
            <button type="button" className={`${btnCls} mt-2 w-full`} onClick={() => selected && trip.start(selected, departureMin)}>
              ▶ {t.start}
            </button>
            <p className="mt-2 text-xs text-ink-3">{t.hint}</p>
          </>
        )}
      </div>
    );
  }

  const total = totalMinutes(s.trip);
  const done = Math.min(s.elapsed, total);
  const pos = positionAt(s.trip, s.elapsed);
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <span className="text-sm text-ink-2">{t.clock}</span>
        <span className="text-2xl font-semibold tabular-nums text-ink-1">{minutesToHHMM(s.departureMin + s.elapsed)}</span>
      </div>
      <div className="text-xs text-ink-3">
        {t.departed} {minutesToHHMM(s.departureMin)} · {algorithmLabels[s.algorithm]}
        {s.replans > 0 && ` · ${t.replans(s.replans)}`}
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded bg-surface-2">
        <div className="h-full bg-accent" style={{ width: `${total ? (100 * done) / total : 100}%` }} />
      </div>
      <div className="mt-1 flex justify-between text-xs tabular-nums text-ink-2">
        <span>{t.elapsed} {done.toFixed(0)} {t.minutes}</span>
        <span>{t.remaining} {Math.max(0, total - done).toFixed(0)} {t.minutes}</span>
      </div>

      {s.replanning && <p className="mt-2 text-sm text-accent" role="status">{t.replanning}</p>}
      {s.ended === "arrived" && <p className="mt-2 text-sm font-medium text-ink-1">✓ {t.arrived}</p>}

      <div className="mt-2 flex gap-2">
        {!s.ended &&
          (s.running ? (
            <button type="button" className={btnCls} onClick={trip.pause}>❚❚ {t.pause}</button>
          ) : (
            <button type="button" className={btnCls} onClick={trip.resume}>▶ {t.resume}</button>
          ))}
        <button type="button" className={btnCls} onClick={trip.stop}>■ {t.stop}</button>
      </div>
      <label className="mt-2 block text-sm text-ink-2">
        <span className="flex justify-between">
          {t.speed}
          <span className="tabular-nums text-ink-1">{SIM_SPEEDS[trip.speedIdx]} {t.perSecond}</span>
        </span>
        <input type="range" min={0} max={SIM_SPEEDS.length - 1} value={trip.speedIdx}
          onChange={(e) => trip.setSpeedIdx(Number(e.target.value))} className="w-full" />
      </label>
      {!s.ended && !pos.done && <p className="mt-1 text-xs text-ink-3">{t.hint}</p>}
    </div>
  );
}
