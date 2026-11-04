/**
 * RUN A SEARCH: calls the chosen algorithm on the backend, animates how it explored
 * the city, draws the final route, and fills the Route Analytics and Step-by-Step panels.
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { map, beamRenderer, searchBeamLayer } from "./map.js";
import { showToast, setSearchStatus, soundSuccess, soundWarn } from "./ui.js";
import { esc, fmt, pointPayload } from "./utils.js";

const selAlgo = document.getElementById("sel-algo");
const selCostMode = document.getElementById("sel-cost-mode");
const selSpeed = document.getElementById("sel-speed");
const btnRun = document.getElementById("btn-run");
const metricsPanel = document.getElementById("metrics-panel");
const stepPanel = document.getElementById("step-panel");

let activePathPolyline = null;

export const ALGO_SHORT_NAMES = { astar: "A*", ucs: "UCS", gbfs: "GBFS", bidirectional: "Bidirectional", ids: "IDS", bfs: "BFS", dfs: "DFS" };
export const runLabel = () => `▶ Run ${ALGO_SHORT_NAMES[selAlgo.value] || "Search"}`;

// Unit of the path cost: km in "shortest" mode, minutes otherwise
export function costUnit() {
  return state.costMode === "shortest" ? "km" : "min";
}

// The drawn route (used by the Drive animation)
export function getActivePath() {
  return activePathPolyline;
}

export function stopRun() {
  state.runToken++;           // any running animation sees a new token and stops
  btnRun.disabled = false;
  btnRun.textContent = runLabel();
  setSearchStatus(null);
}

export async function runAlgorithm(isStepMode = false) {
  if (!state.start || !state.dest) {
    showToast("⚠️ Click the map twice to set Start and Destination first!", "warn");
    soundWarn();
    return;
  }

  const token = ++state.runToken;
  clearVisualization();
  stepPanel.classList.add("hidden");
  state.stepModeActive = false;

  // Make sure both points (and so the search) are in view
  const pair = L.latLngBounds([[state.start.lat, state.start.lng], [state.dest.lat, state.dest.lng]]);
  if (!map.getBounds().contains(pair)) map.fitBounds(pair, { padding: [80, 80], maxZoom: 16 });

  const algoKey = selAlgo.value;
  const nodeText = state.graphInfo ? `${fmt(state.graphInfo.nodeCount)} nodes` : "the road graph";
  setSearchStatus(algoKey === "ids"
    ? `⏳ IDS is searching depth by depth on ${nodeText}… long routes can take up to 30 s`
    : `⏳ Running ${ALGO_SHORT_NAMES[algoKey]} on ${nodeText}…`);
  btnRun.disabled = true;
  btnRun.textContent = "⏳ Searching...";

  let result;
  try {
    result = await apiClient.route(pointPayload(state.start), pointPayload(state.dest),
      algoKey, selCostMode.value, state.vehicleType);
  } catch (err) {
    if (token === state.runToken) {
      stopRun();
      showToast(`❌ ${err.message}`, "error");
      soundWarn();
    }
    return;
  }
  if (token !== state.runToken) return;   // a newer search was started meanwhile
  setSearchStatus(null);

  state.currentResult = result;

  if (!result.pathFound) {
    btnRun.disabled = false;
    btnRun.textContent = runLabel();
    if (result.budgetExceeded) {
      showToast(`⏱ IDS stopped after ${result.timeBudgetS}s at depth ${result.depthReached} (${fmt(result.totalExpansionsAllDepths)} expansions). Try a shorter route.`, "warn", 7000);
    } else if (result.blockedEndpoint === "start") {
      showToast("❌ The road at your Start point is blocked. Pick a start on another road.", "error");
    } else if (result.blockedEndpoint === "target") {
      showToast("❌ The road at your Destination is blocked. Pick a destination on another road.", "error");
    } else {
      showToast("❌ No path found! Every connecting road is blocked.", "error");
    }
    soundWarn();
    drawSearchTrace(result.searchTrace, true);
    renderMetrics(result);
    return;
  }

  document.getElementById("algo-subtitle").textContent =
    `${result.algorithmName} · ${state.vehicleType.toUpperCase()} · ${state.costMode}`;

  if (isStepMode) {
    btnRun.disabled = false;
    btnRun.textContent = runLabel();
    state.stepModeActive = true;
    state.stepData = result.explorationSteps || [];
    state.stepIndex = 0;
    stepPanel.classList.remove("hidden");
    metricsPanel.classList.add("hidden");
    advanceStepDebug();
    showToast("⏭ Step Mode: click 'Next Step' to expand one node at a time", "info");
    return;
  }

  const durationMs = parseInt(selSpeed.value, 10);
  if (durationMs > 0) {
    await animateSearchTrace(result.searchTrace, durationMs, token);
    if (token !== state.runToken) return;
  } else {
    drawSearchTrace(result.searchTrace, true);
  }

  drawRealRoadOptimalPath(result.routeCoordinates);
  renderMetrics(result);
  soundSuccess();
  btnRun.disabled = false;
  btnRun.textContent = runLabel();
  showToast(`✅ Path found: ${Math.round(result.totalCost)} ${costUnit()}, ${result.totalDistanceKm} km, ` +
    `${fmt(result.nodesVisitedCount)} nodes explored`, "ok");
}

// ==========================================
// SEARCH ANIMATION
// The backend sends [parentLat, parentLng, lat, lng, side] lines for the explored nodes.
// ==========================================
const BEAM_COLORS = ["#0ea5e9", "#ec4899"];   // forward, backward (bidirectional)

function addBeamBatch(lines, faded) {
  const groups = [[], []];
  lines.forEach(l => groups[l[4] ? 1 : 0].push([[l[0], l[1]], [l[2], l[3]]]));
  groups.forEach((segs, side) => {
    if (!segs.length) return;
    searchBeamLayer.addLayer(L.polyline(segs, {
      renderer: beamRenderer,
      color: BEAM_COLORS[side],
      weight: faded ? 2 : 3,
      opacity: faded ? 0.5 : 0.85,
      interactive: false
    }));
  });
}

function drawSearchTrace(trace, faded) {
  searchBeamLayer.clearLayers();
  if (trace && trace.length) addBeamBatch(trace, faded);
}

function animateSearchTrace(trace, durationMs, token) {
  return new Promise(resolve => {
    searchBeamLayer.clearLayers();
    if (!trace || !trace.length) return resolve();
    const t0 = performance.now();
    let drawn = 0;
    let head = null;

    const frame = (now) => {
      if (token !== state.runToken) return resolve();   // cancelled
      const upTo = Math.min(trace.length, Math.ceil(((now - t0) / durationMs) * trace.length));
      if (upTo > drawn) {
        addBeamBatch(trace.slice(drawn, upTo), false);
        drawn = upTo;
        const last = trace[drawn - 1];
        if (head) searchBeamLayer.removeLayer(head);
        head = L.circleMarker([last[2], last[3]], {
          renderer: beamRenderer, radius: 6, color: BEAM_COLORS[last[4] ? 1 : 0],
          fillColor: BEAM_COLORS[last[4] ? 1 : 0], fillOpacity: 0.5, weight: 2, interactive: false
        });
        searchBeamLayer.addLayer(head);
      }
      if (drawn < trace.length) {
        requestAnimationFrame(frame);
      } else {
        // Keep the explored area faintly visible under the final route
        setTimeout(() => {
          if (token === state.runToken) drawSearchTrace(trace, true);
          resolve();
        }, 250);
      }
    };
    requestAnimationFrame(frame);
  });
}

function drawRealRoadOptimalPath(coords) {
  if (activePathPolyline) {
    map.removeLayer(activePathPolyline);
    activePathPolyline = null;
  }
  if (!coords || coords.length < 2) return;

  activePathPolyline = L.polyline(coords, {
    color: "#2563eb",
    weight: 6.5,
    opacity: 0.95,
    lineCap: "round",
    lineJoin: "round",
    className: "route-glow-polyline"
  }).addTo(map);
  activePathPolyline.bringToFront();

  map.fitBounds(activePathPolyline.getBounds(), { padding: [60, 60], maxZoom: 16, animate: true, duration: 0.8 });
}

export function clearVisualization() {
  searchBeamLayer.clearLayers();
  if (activePathPolyline) {
    map.removeLayer(activePathPolyline);
    activePathPolyline = null;
  }
}

// ==========================================
// STEP-BY-STEP DEBUG MODE
// ==========================================
function renderStepBeam(step) {
  const color = step.type.includes("backward") ? BEAM_COLORS[1] : BEAM_COLORS[0];
  if (step.plat != null) {
    searchBeamLayer.addLayer(L.polyline([[step.plat, step.plng], [step.lat, step.lng]], {
      renderer: beamRenderer, color, weight: step.type.includes("visit") ? 4 : 2.5,
      opacity: step.type.includes("visit") ? 0.9 : 0.5, interactive: false
    }));
  }
  if (step.type.includes("visit")) {
    searchBeamLayer.addLayer(L.circleMarker([step.lat, step.lng], {
      renderer: beamRenderer, radius: 5, color, fillColor: color, fillOpacity: 0.6, weight: 2, interactive: false
    }));
  }
}

function advanceStepDebug() {
  const result = state.currentResult;
  if (!state.stepData || state.stepIndex >= state.stepData.length) {
    if (result && result.pathFound) {
      drawSearchTrace(result.searchTrace, true);
      drawRealRoadOptimalPath(result.routeCoordinates);
      renderMetrics(result);
      showToast(result.stepsTruncated
        ? `✅ Step Mode shows the first ${fmt(state.stepData.length)} steps; the server finished the whole search. Path drawn.`
        : "✅ Step search completed! Path drawn.", "ok", 6000);
    }
    return;
  }

  const step = state.stepData[state.stepIndex];
  renderStepBeam(step);
  state.stepIndex++;

  document.getElementById("step-count").textContent = state.stepIndex;
  document.getElementById("step-node").textContent = step.name || step.nodeId;
  if (step.limit != null) {
    document.getElementById("step-g").textContent = `Depth: ${step.depth != null ? step.depth : "—"}`;
    document.getElementById("step-h").textContent = `Limit: ${step.limit}`;
    document.getElementById("step-f").textContent = `DLS L=${step.limit}`;
  } else {
    const unit = costUnit();
    const g = step.gCost != null ? step.gCost : step.costSoFar;
    const h = step.heuristic != null ? step.heuristic : (step.fCost != null && step.gCost != null ? step.fCost - step.gCost : null);
    document.getElementById("step-g").textContent = g != null ? `${g.toFixed(2)} ${unit}` : "—";
    document.getElementById("step-h").textContent = h != null ? `${h.toFixed(2)} ${unit}` : "—";
    document.getElementById("step-f").textContent = step.fCost != null ? `${step.fCost.toFixed(2)} ${unit}` : "—";
  }

  const recentFrontier = state.stepData
    .slice(Math.max(0, state.stepIndex - 60), state.stepIndex)
    .filter(s => s.type.includes("discover"))
    .slice(-8);

  document.getElementById("step-openlist").innerHTML = recentFrontier.map((s, idx) => {
    const badge = s.fCost != null ? `f=${s.fCost.toFixed(1)}` : (s.costSoFar != null ? `g=${s.costSoFar.toFixed(1)}`
      : (s.heuristic != null ? `h=${s.heuristic.toFixed(1)}` : (s.depth != null ? `d=${s.depth}` : "")));
    const isCurrent = idx === recentFrontier.length - 1;
    return `<div class="ol-item ${isCurrent ? "current" : ""}">➔ ${esc(s.name || s.nodeId)} <span style="float:right">${badge}</span></div>`;
  }).join("");
}

// ==========================================
// ROUTE ANALYTICS PANEL
// ==========================================
function renderMetrics(result) {
  metricsPanel.classList.remove("hidden");
  const shortest = state.costMode === "shortest";
  const costLbl = document.getElementById("m-cost-lbl");
  if (costLbl) costLbl.textContent = shortest ? "Path Cost (km)" : "Effective Time";

  document.getElementById("m-cost").textContent = result.pathFound
    ? (shortest ? `${result.totalCost} km` : `${Math.round(result.totalCost)} min`) : "--";
  document.getElementById("m-dist").textContent = result.pathFound ? `${result.totalDistanceKm} km` : "--";
  document.getElementById("m-nodes").textContent = fmt(result.nodesVisitedCount || 0);
  document.getElementById("m-time").textContent = `${result.executionTimeMs} ms`;

  const stepsContainer = document.getElementById("route-steps");
  const extra = [];
  if (result.algorithmKey === "ids" && result.totalExpansionsAllDepths != null) {
    extra.push(`IDS depth ${result.depthReached}, ${fmt(result.totalExpansionsAllDepths)} expansions over all depth limits`);
  }
  if (result.pathFound) {
    extra.push(`${fmt(result.pathNodeCount)} intersections on the path`);
  }
  const metaHtml = extra.length ? `<div class="step-card"><div class="step-meta">${esc(extra.join(" · "))}</div></div>` : "";

  if (!result.pathFound) {
    stepsContainer.innerHTML = metaHtml;
    return;
  }

  // Turn-by-turn: consecutive pieces of the same road are already joined by the backend
  const turns = result.turnByTurn || [];
  const cards = [`<div class="step-card start"><div class="step-name">🟢 Start: ${esc(state.start ? state.start.roadName : result.startName)}</div></div>`];
  const turnCard = (t, i) => `
    <div class="step-card">
      <div class="step-name">${i + 1}. ${esc(t.road)}</div>
      <div class="step-road">➔ ${t.distanceKm.toFixed(2)} km${t.segments > 1 ? ` · ${t.segments} road pieces` : ""}</div>
    </div>`;
  if (turns.length > 45) {
    turns.slice(0, 35).forEach((t, i) => cards.push(turnCard(t, i)));
    cards.push(`<div class="step-card"><div class="step-meta">… ${fmt(turns.length - 40)} more road changes …</div></div>`);
    turns.slice(-5).forEach((t, i) => cards.push(turnCard(t, turns.length - 5 + i)));
  } else {
    turns.forEach((t, i) => cards.push(turnCard(t, i)));
  }
  cards.push(`<div class="step-card end"><div class="step-name">🏁 Destination: ${esc(state.dest ? state.dest.roadName : result.targetName)}</div></div>`);
  stepsContainer.innerHTML = metaHtml + cards.join("");
}

export function initSearch() {
  document.getElementById("btn-next-step").addEventListener("click", advanceStepDebug);
  document.getElementById("btn-close-metrics").addEventListener("click", () => metricsPanel.classList.add("hidden"));
}
