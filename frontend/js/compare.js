/**
 * COMPARE: runs all 7 algorithms on the same Start/Destination and shows them in a table.
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { showToast, setSearchStatus, soundClick, soundWarn } from "./ui.js";
import { fmt, pointPayload } from "./utils.js";
import { costUnit } from "./search.js";

function optimalityNote(res, isOptimal) {
  if (isOptimal) return '⭐ <b style="color:#10b981">Optimal (Least Cost)</b>';
  if (!res.pathFound && res.budgetExceeded) return `Stopped at depth ${res.depthReached} after ${fmt(res.totalExpansionsAllDepths)} expansions`;
  if (["bfs", "bidirectional", "ids"].includes(res.algorithmKey)) return "Fewest intersections, not least cost";
  if (res.algorithmKey === "dfs") return "Suboptimal (Deep First)";
  return "Heuristic guided, not guaranteed";
}

function renderTable(results) {
  const found = results.filter(r => r.pathFound);
  const minCost = found.length ? Math.min(...found.map(r => r.totalCostExact)) : 0;
  const unit = costUnit();

  document.getElementById("compare-table-body").innerHTML = results.map(res => {
    const isOptimal = res.pathFound && res.totalCostExact <= minCost * (1 + 1e-9) + 1e-9;
    const status = res.pathFound ? '<span class="status-badge status-ok">Found</span>'
      : (res.budgetExceeded ? '<span class="status-badge status-fail">Time budget</span>' : '<span class="status-badge status-fail">Blocked</span>');
    const explored = res.algorithmKey === "ids" && res.totalExpansionsAllDepths != null
      ? `${fmt(res.nodesVisitedCount)} <small>(${fmt(res.totalExpansionsAllDepths)} expansions)</small>`
      : fmt(res.nodesVisitedCount);
    return `
      <tr class="${isOptimal ? "optimal" : ""}">
        <td><b>${res.algorithmName}</b></td>
        <td>${status}</td>
        <td><b>${res.pathFound ? (unit === "km" ? `${res.totalCost} km` : `${Math.round(res.totalCost)} min`) : "--"}</b></td>
        <td>${res.pathFound ? `${res.totalDistanceKm} km` : "--"}</td>
        <td><span class="nodes-badge">${explored}</span></td>
        <td>${res.executionTimeMs} ms</td>
        <td>${optimalityNote(res, isOptimal)}</td>
      </tr>`;
  }).join("");
}

export function initCompare() {
  const btnCompare = document.getElementById("btn-compare");
  const selCostMode = document.getElementById("sel-cost-mode");

  btnCompare.addEventListener("click", async () => {
    if (!state.start || !state.dest) {
      showToast("⚠️ Set Start and Destination on the map first!", "warn");
      soundWarn();
      return;
    }
    soundClick();
    btnCompare.disabled = true;
    btnCompare.textContent = "⏳ Computing...";
    setSearchStatus("⏳ Running all 7 algorithms (IDS may use up to 6 s)…");

    let results;
    try {
      results = await apiClient.benchmark(pointPayload(state.start), pointPayload(state.dest),
        selCostMode.value, state.vehicleType);
    } catch (err) {
      showToast(`❌ ${err.message}`, "error");
      return;
    } finally {
      btnCompare.disabled = false;
      btnCompare.textContent = "📊 Compare";
      setSearchStatus(null);
    }
    state.lastBenchmarkResults = results;
    renderTable(results);
    document.getElementById("modal-compare").classList.remove("hidden");
  });

  document.getElementById("btn-close-compare").addEventListener("click", () => {
    document.getElementById("modal-compare").classList.add("hidden");
  });
}
