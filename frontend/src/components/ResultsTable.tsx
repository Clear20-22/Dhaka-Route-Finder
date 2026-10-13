import { memo, useState } from "react";
import { algorithmColor, COST_BLIND, OPTIMAL, type Theme } from "../lib/algorithms";
import { fmtCost, fmtNumber } from "../lib/format";
import { bestOptimalCost, cheapest, costRatio } from "../lib/results";
import { algorithmLabels, strings } from "../strings";
import type { SearchResultOut } from "../types";

interface Props {
  theme: Theme;
  results: SearchResultOut[];
  loading: boolean;
  warnings: string[];
  error: string | null;
}

function ResultsTableInner({ theme, results, loading, warnings, error }: Props) {
  const [open, setOpen] = useState(true);
  const best = bestOptimalCost(results);
  const lowest = cheapest(results);
  const th = "px-3 py-1.5 text-right font-medium text-ink-2";

  return (
    <div className="border-t border-line bg-surface-1">
      <div className="flex items-center justify-between px-4 py-1.5">
        <div className="flex items-center gap-3">
          <h2 className="text-sm font-semibold text-ink-1">{strings.results.title}</h2>
          {loading && <span className="text-xs text-ink-2" role="status">{strings.loading}</span>}
        </div>
        <button type="button" onClick={() => setOpen(!open)} className="text-xs text-accent">
          {open ? strings.results.hide : strings.results.show}
        </button>
      </div>

      {open && (
        <div className="max-h-72 overflow-auto px-4 pb-3">
          {error && <div className="mb-2 rounded-md border border-danger px-3 py-2 text-sm text-danger" role="alert">{error}</div>}
          {warnings.length > 0 && (
            <ul className="mb-2 space-y-0.5 text-xs text-ink-2">
              {warnings.map((w) => <li key={w}>⚠ {w}</li>)}
            </ul>
          )}
          {results.length === 0 ? (
            !error && <p className="text-sm text-ink-3">{strings.results.empty}</p>
          ) : (
            <table className={`w-full border-collapse text-sm tabular-nums transition-opacity ${loading ? "opacity-50" : ""}`}>
              <thead>
                <tr className="border-b border-line">
                  <th className="px-3 py-1.5 text-left font-medium text-ink-2">{strings.results.algorithm}</th>
                  <th className="px-3 py-1.5 text-left font-medium text-ink-2">{strings.results.status}</th>
                  <th className={th}>{strings.results.cost}</th>
                  <th className={th} title={strings.results.ratioHelp}>{strings.results.ratio}</th>
                  <th className={th}>{strings.results.distance}</th>
                  <th className={th}>{strings.results.expanded}</th>
                  <th className={th}>{strings.results.frontier}</th>
                  <th className={th}>{strings.results.runtime}</th>
                </tr>
              </thead>
              <tbody>
                {results.map((r) => {
                  const ratio = costRatio(r, best);
                  const isBest = lowest.has(r.algorithm);
                  return (
                    <tr key={r.algorithm} className={`border-b border-line ${isBest ? "bg-row-best" : ""}`} title={isBest ? strings.results.best : undefined}>
                      <td className="px-3 py-1.5 text-ink-1">
                        <span className="flex items-center gap-2">
                          <svg width="18" height="6" aria-hidden>
                            <line x1="1" y1="3" x2="17" y2="3" stroke={algorithmColor(r.algorithm, theme)} strokeWidth="3"
                              strokeLinecap="round" strokeDasharray={COST_BLIND.has(r.algorithm) ? "4 3" : undefined} />
                          </svg>
                          {algorithmLabels[r.algorithm]}
                          {!OPTIMAL.has(r.algorithm) && <span className="text-ink-3" title={strings.results.notOptimalMark}>≈</span>}
                        </span>
                      </td>
                      <td className={`px-3 py-1.5 ${r.status === "found" ? "text-ink-1" : "text-danger"}`}>{strings.status[r.status]}</td>
                      <td className="px-3 py-1.5 text-right font-semibold text-ink-1">{fmtCost(r.cost_min)}</td>
                      <td className="px-3 py-1.5 text-right text-ink-1">{ratio === null ? "–" : ratio.toFixed(2)}</td>
                      <td className="px-3 py-1.5 text-right text-ink-1">{r.status === "found" ? fmtNumber(r.distance_m / 1000, 1) : "–"}</td>
                      <td className="px-3 py-1.5 text-right text-ink-1">{fmtNumber(r.nodes_expanded)}</td>
                      <td className="px-3 py-1.5 text-right text-ink-1">{fmtNumber(r.max_frontier)}</td>
                      <td className="px-3 py-1.5 text-right text-ink-1">{fmtNumber(r.runtime_ms, 1)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}

export const ResultsTable = memo(ResultsTableInner);
