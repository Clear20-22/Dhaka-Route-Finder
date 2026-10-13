import type { ReactNode } from "react";
import { minutesToHHMM } from "../lib/format";
import type { Theme } from "../lib/algorithms";
import { dayLabels, monthLabels, presetRoutes, profileLabels, strings } from "../strings";
import { DAYS, PROFILES, type AlgorithmName, type Day, type ProfileName, type SnappedNode } from "../types";
import { AlgorithmPicker } from "./AlgorithmPicker";

export type MapMode = "route" | "blockade" | "workzone";

export interface ScenarioState {
  timeMin: number;
  day: Day;
  month: number;
  rainMm: number;
  hoursSinceRain: number;
  profile: ProfileName;
}

export const SPEEDS = [250, 500, 1000, 2000, 4000, 8000, 16000];

interface Props {
  theme: Theme;
  onToggleTheme: () => void;
  mode: MapMode;
  onMode: (m: MapMode) => void;
  start: SnappedNode | null;
  goal: SnappedNode | null;
  onPreset: (i: number) => void;
  onSwap: () => void;
  onResetRoute: () => void;
  blockedCount: number;
  workZoneCount: number;
  onClearBlocked: () => void;
  onClearWorkZones: () => void;
  scenario: ScenarioState;
  onScenario: (s: ScenarioState) => void;
  algorithms: AlgorithmName[];
  onAlgorithms: (a: AlgorithmName[]) => void;
  anim: { step: number; total: number; playing: boolean; play: () => void; pause: () => void; skip: () => void };
  speedIdx: number;
  onSpeedIdx: (i: number) => void;
  tripSection: ReactNode;
  tripActive: boolean;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-b border-line px-4 py-3">
      <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-3">{title}</h2>
      {children}
    </section>
  );
}

const fieldCls = "w-full rounded-md border border-line bg-surface-1 px-2 py-1 text-sm text-ink-1";
const btnCls = "rounded-md border border-line bg-surface-2 px-2.5 py-1 text-sm text-ink-1 hover:border-accent disabled:opacity-40";

function Point({ label, color, p }: { label: string; color: string; p: SnappedNode | null }) {
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: color }} />
      <span className="w-14 text-ink-2">{label}</span>
      <span className="truncate tabular-nums text-ink-1">
        {p ? `${p.lat.toFixed(4)}, ${p.lng.toFixed(4)}` : <span className="text-ink-3">{strings.route.notSet}</span>}
      </span>
    </div>
  );
}

export function ControlPanel(props: Props) {
  const { scenario: sc, onScenario } = props;
  const set = <K extends keyof ScenarioState>(k: K, v: ScenarioState[K]) => onScenario({ ...sc, [k]: v });
  const monsoon = [6, 7, 8, 9].includes(sc.month);

  return (
    <aside className="flex h-full w-80 shrink-0 flex-col overflow-y-auto border-r border-line bg-surface-1">
      <header className="flex items-start justify-between gap-2 border-b border-line px-4 py-3">
        <div>
          <h1 className="text-lg font-semibold leading-tight text-ink-1">{strings.appTitle}</h1>
          <p className="text-xs text-ink-2">{strings.appSubtitle}</p>
        </div>
        <button type="button" onClick={props.onToggleTheme} className={btnCls} title={strings.theme.toggle} aria-label={strings.theme.toggle}>
          {props.theme === "dark" ? "☀" : "☾"}
        </button>
      </header>

      <Section title={strings.mode.title}>
        <div className="grid grid-cols-3 overflow-hidden rounded-md border border-line text-sm" role="radiogroup">
          {(["route", "blockade", "workzone"] as const).map((m) => (
            <button
              key={m}
              type="button"
              role="radio"
              aria-checked={props.mode === m}
              onClick={() => props.onMode(m)}
              className={`px-1 py-1.5 ${props.mode === m ? "bg-accent text-accent-ink" : "bg-surface-1 text-ink-1 hover:bg-surface-2"}`}
            >
              {strings.mode[m]}
            </button>
          ))}
        </div>
        <p className="mt-2 text-xs text-ink-2">{strings.mode.hint[props.mode]}</p>
        {(props.blockedCount > 0 || props.workZoneCount > 0) && (
          <div className="mt-2 flex flex-wrap gap-2">
            {props.blockedCount > 0 && (
              <button type="button" className={btnCls} onClick={props.onClearBlocked}>
                {strings.mode.clearBlockades} ({props.blockedCount})
              </button>
            )}
            {props.workZoneCount > 0 && (
              <button type="button" className={btnCls} onClick={props.onClearWorkZones}>
                {strings.mode.clearWorkzones} ({props.workZoneCount})
              </button>
            )}
          </div>
        )}
      </Section>

      <Section title={strings.route.title}>
        <div className="space-y-1">
          <Point label={strings.route.start} color="var(--start)" p={props.start} />
          <Point label={strings.route.goal} color="var(--goal)" p={props.goal} />
        </div>
        <div className="mt-2 flex gap-2">
          <button type="button" className={btnCls} onClick={props.onSwap} disabled={!props.start || !props.goal || props.tripActive}>⇅ {strings.route.swap}</button>
          <button type="button" className={btnCls} onClick={props.onResetRoute} disabled={!props.start || props.tripActive}>{strings.route.reset}</button>
        </div>
        <div className="mt-3 text-xs text-ink-3">{strings.route.presets}</div>
        <div className="mt-1 flex flex-col gap-1">
          {presetRoutes.map((p, i) => (
            <button key={p.name} type="button" className={`${btnCls} text-left`} disabled={props.tripActive} onClick={() => props.onPreset(i)}>
              {p.name}
            </button>
          ))}
        </div>
      </Section>

      <Section title={strings.scenario.title}>
        <label className="block text-sm text-ink-2">
          <span className="flex justify-between">
            {strings.scenario.time}
            <span className="font-semibold tabular-nums text-ink-1">{minutesToHHMM(sc.timeMin)}</span>
          </span>
          <input type="range" min={0} max={1425} step={15} value={sc.timeMin} disabled={props.tripActive}
            onChange={(e) => set("timeMin", Number(e.target.value))} className="w-full disabled:opacity-40" />
        </label>

        <div className="mt-2 grid grid-cols-2 gap-2">
          <label className="text-sm text-ink-2">
            {strings.scenario.day}
            <select className={fieldCls} value={sc.day} disabled={props.tripActive} onChange={(e) => set("day", e.target.value as Day)}>
              {DAYS.map((d) => <option key={d} value={d}>{dayLabels[d]}</option>)}
            </select>
          </label>
          <label className="text-sm text-ink-2">
            {strings.scenario.month}
            <select className={fieldCls} value={sc.month} onChange={(e) => set("month", Number(e.target.value))}>
              {monthLabels.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
            </select>
          </label>
        </div>
        {monsoon && <p className="mt-1 text-xs text-ink-3">{strings.scenario.monsoon}</p>}

        <label className="mt-3 block text-sm text-ink-2">
          <span className="flex justify-between">
            {strings.scenario.rain}
            <span className="font-semibold tabular-nums text-ink-1">{sc.rainMm === 0 ? strings.scenario.rainNone : `${sc.rainMm} mm`}</span>
          </span>
          <input type="range" min={0} max={150} step={5} value={sc.rainMm} onChange={(e) => set("rainMm", Number(e.target.value))} className="w-full" />
        </label>
        {sc.rainMm > 0 && (
          <label className="mt-1 block text-sm text-ink-2">
            {strings.scenario.hoursSinceRain}
            <select className={fieldCls} value={sc.hoursSinceRain} onChange={(e) => set("hoursSinceRain", Number(e.target.value))}>
              {[0, 1, 2, 3, 4].map((h) => (
                <option key={h} value={h}>{h === 0 ? strings.scenario.rainOngoing : strings.scenario.hoursAgo(h)}</option>
              ))}
            </select>
          </label>
        )}

        <label className="mt-3 block text-sm text-ink-2">
          {strings.scenario.profile}
          <select className={fieldCls} value={sc.profile} onChange={(e) => set("profile", e.target.value as ProfileName)}>
            {PROFILES.map((p) => <option key={p} value={p}>{profileLabels[p].name}</option>)}
          </select>
        </label>
        <p className="mt-1 text-xs text-ink-3">{profileLabels[sc.profile].help}</p>
      </Section>

      <Section title={strings.algorithms.title}>
        <AlgorithmPicker theme={props.theme} selected={props.algorithms} onChange={props.onAlgorithms} />
      </Section>

      <Section title={strings.trip.title}>{props.tripSection}</Section>

      <Section title={strings.animation.title}>
        <div className="flex gap-2">
          {props.anim.playing ? (
            <button type="button" className={btnCls} onClick={props.anim.pause}>❚❚ {strings.animation.pause}</button>
          ) : (
            <button type="button" className={btnCls} onClick={props.anim.play} disabled={!props.anim.total}>
              ▶ {props.anim.step >= props.anim.total && props.anim.total ? strings.animation.replay : strings.animation.play}
            </button>
          )}
          <button type="button" className={btnCls} onClick={props.anim.skip} disabled={!props.anim.total}>⏭ {strings.animation.skip}</button>
        </div>
        <div className="mt-2 h-1 overflow-hidden rounded bg-surface-2">
          <div className="h-full bg-accent" style={{ width: `${props.anim.total ? (100 * props.anim.step) / props.anim.total : 0}%` }} />
        </div>
        <div className="mt-1 text-xs tabular-nums text-ink-3">
          {strings.animation.step} {Math.floor(props.anim.step).toLocaleString("en-US")} / {props.anim.total.toLocaleString("en-US")}
        </div>
        <label className="mt-2 block text-sm text-ink-2">
          <span className="flex justify-between">
            {strings.animation.speed}
            <span className="tabular-nums text-ink-1">{SPEEDS[props.speedIdx].toLocaleString("en-US")} {strings.animation.perSecond}</span>
          </span>
          <input type="range" min={0} max={SPEEDS.length - 1} value={props.speedIdx} onChange={(e) => props.onSpeedIdx(Number(e.target.value))} className="w-full" />
        </label>
      </Section>
    </aside>
  );
}
