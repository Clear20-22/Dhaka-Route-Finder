import { algorithmColor, COST_BLIND, OPTIMAL, type Theme } from "../lib/algorithms";
import { algorithmLabels, strings } from "../strings";
import { ALGORITHMS, type AlgorithmName } from "../types";

interface Props {
  theme: Theme;
  selected: AlgorithmName[];
  onChange: (next: AlgorithmName[]) => void;
}

export function AlgorithmPicker({ theme, selected, onChange }: Props) {
  const toggle = (a: AlgorithmName) =>
    onChange(selected.includes(a) ? selected.filter((x) => x !== a) : ALGORITHMS.filter((x) => x === a || selected.includes(x)));

  return (
    <div>
      <ul className="grid grid-cols-2 gap-x-2 gap-y-1">
        {ALGORITHMS.map((a) => (
          <li key={a}>
            <label
              className="flex cursor-pointer items-center gap-2 text-sm text-ink-1"
              title={OPTIMAL.has(a) ? strings.algorithms.optimal : COST_BLIND.has(a) ? strings.algorithms.costBlind : strings.algorithms.notOptimal}
            >
              <input type="checkbox" checked={selected.includes(a)} onChange={() => toggle(a)} />
              <svg width="18" height="6" aria-hidden>
                <line x1="1" y1="3" x2="17" y2="3" stroke={algorithmColor(a, theme)} strokeWidth="3"
                  strokeLinecap="round" strokeDasharray={COST_BLIND.has(a) ? "4 3" : undefined} />
              </svg>
              {algorithmLabels[a]}
            </label>
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => onChange([...ALGORITHMS])}
        className="mt-2 w-full rounded-md border border-line bg-surface-2 px-3 py-1.5 text-sm font-medium text-ink-1 hover:border-accent"
      >
        {strings.algorithms.compareAll}
      </button>
    </div>
  );
}
