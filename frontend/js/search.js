/**
 * RUN A SEARCH: calls the chosen algorithm on the backend, replays how it explored the
 * roads (search animation + live panel), draws the final route, and fills the
 * Route Analytics and Step-by-Step panels.
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { map, beamRenderer, searchBeamLayer } from "./map.js";
import { showToast, setSearchStatus, soundSuccess, soundWarn } from "./ui.js";
import { esc, fmt, pointPayload, toPairs } from "./utils.js";

const selAlgo = document.getElementById("sel-algo");
const selCostMode = document.getElementById("sel-cost-mode");
const selSpeed = document.getElementById("sel-speed");
const btnRun = document.getElementById("btn-run");
const metricsPanel = document.getElementById("metrics-panel");
const stepPanel = document.getElementById("step-panel");

let activePathPolyline = null;   // the final route
let routeCasing = null;          // white outline under it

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
  stopAutoStep();
  state.stepModeActive = false;   // a new Start or Clear also ends Step Mode
  stepPanel.classList.add("hidden");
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
  stopAutoStep();
  clearVisualization();
  stepPanel.classList.add("hidden");
  metricsPanel.classList.add("hidden");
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
  result.trace = (result.searchTrace || []).map(t => ({ pts: toPairs(t[0]), side: t[1] ? 1 : 0, value: t[2] }));
  delete result.searchTrace;

  document.getElementById("algo-subtitle").textContent =
    `${result.algorithmName} · ${state.vehicleType.toUpperCase()} · ${state.costMode}`;

  if (isStepMode && result.pathFound) {
    btnRun.disabled = false;
    btnRun.textContent = runLabel();
    state.stepModeActive = true;
    state.stepData = result.explorationSteps || [];
    state.stepIndex = 0;
    stepPanel.classList.remove("hidden");
    metricsPanel.classList.add("hidden");
    map.getContainer().classList.add("search-focus");
    map.setView([state.start.lat, state.start.lng], 17);   // close enough to see single roads
    advanceStepDebug();
    showToast("⏭ Step Mode: click 'Next Step' (or ▶ Auto) to expand one node at a time", "info");
    return;
  }

  await presentResult(result, token, parseInt(selSpeed.value, 10));
}

// Shows a finished search: replays how the algorithm explored the roads, then the route.
async function presentResult(result, token, durationMs) {
  showHud(result);
  map.getContainer().classList.add("search-focus");

  if (durationMs > 0) {
    await animateSearchTrace(result, durationMs, token);
    if (token !== state.runToken) return;
  }
  drawSettledTrace(result);
  btnRun.disabled = false;
  btnRun.textContent = runLabel();

  if (!result.pathFound) {
    if (result.budgetExceeded) {
      setHudPhase(`⏱ Stopped at depth limit ${result.depthReached} (time budget)`, "warn");
      showToast(`⏱ IDS stopped after ${result.timeBudgetS}s at depth ${result.depthReached} (${fmt(result.totalExpansionsAllDepths)} expansions). Try a shorter route.`, "warn", 7000);
    } else {
      setHudPhase("❌ Frontier is empty — the goal cannot be reached", "warn");
      if (result.blockedEndpoint === "start") {
        showToast("❌ The road at your Start point is blocked. Pick a start on another road.", "error");
      } else if (result.blockedEndpoint === "target") {
        showToast("❌ The road at your Destination is blocked. Pick a destination on another road.", "error");
      } else {
        showToast("❌ No path found! Every connecting road is blocked.", "error");
      }
    }
    soundWarn();
    renderMetrics(result);
    return;
  }

  if (result.meetPoint) showMeetPoint(result.meetPoint);
  setHudPhase("🎯 Goal reached — following the parent links back to Start…", "ok");
  await revealRoute(result.routeCoordinates, token, durationMs > 0 ? 900 : 0);
  if (token !== state.runToken) return;

  setHudPhase(`✅ Route: ${Math.round(result.totalCost)} ${costUnit()} · ${result.totalDistanceKm} km · ` +
    `${fmt(result.pathNodeCount)} intersections`, "ok");
  renderMetrics(result);
  soundSuccess();
  showToast(`✅ Path found: ${Math.round(result.totalCost)} ${costUnit()}, ${result.totalDistanceKm} km, ` +
    `${fmt(result.nodesVisitedCount)} nodes explored`, "ok");
}

function replaySearch() {
  const result = state.currentResult;
  if (!result || state.stepModeActive) return;
  const token = ++state.runToken;
  clearVisualization();
  presentResult(result, token, parseInt(selSpeed.value, 10) || 4500);
}

// ==========================================
// SEARCH ANIMATION
// The backend sends, for every node the algorithm expanded (in order), the real road it was
// reached by. Replaying them shows how the algorithm chose roads:
//   - colour  = WHEN a road was explored (first -> last), so the shape of the search is visible
//   - white   = the roads being expanded right now (the moving frontier)
//   - pink    = the wave from the Destination (bidirectional search)
// ==========================================
const PANE = "searchPane";
const BUCKETS = 24;   // colour steps from "explored first" to "explored last"
const RAMP_STOPS = [
  ["#a855f7", "#6366f1", "#3b82f6", "#06b6d4", "#10b981", "#a3e635", "#fde047", "#fb923c"],   // from Start
  ["#9d174d", "#db2777", "#f472b6", "#fda4af"]                                               // from Destination
];

function lerpColor(a, b, t) {
  const pa = [1, 3, 5].map(i => parseInt(a.slice(i, i + 2), 16));
  const pb = [1, 3, 5].map(i => parseInt(b.slice(i, i + 2), 16));
  return "#" + pa.map((v, i) => Math.round(v + (pb[i] - v) * t).toString(16).padStart(2, "0")).join("");
}

function buildRamp(stops) {
  return Array.from({ length: BUCKETS }, (_, i) => {
    const x = (i / (BUCKETS - 1)) * (stops.length - 1);
    const k = Math.min(stops.length - 2, Math.floor(x));
    return lerpColor(stops[k], stops[k + 1], x - k);
  });
}
const RAMPS = RAMP_STOPS.map(buildRamp);

// Draws trace[from..to) grouped by colour (one Leaflet layer per colour keeps the canvas fast)
function addTraceSlice(trace, from, to, style) {
  const groups = new Map();
  for (let i = from; i < to; i++) {
    const t = trace[i];
    const key = t.side * BUCKETS + Math.min(BUCKETS - 1, Math.floor((i / trace.length) * BUCKETS));
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(t.pts);
  }
  groups.forEach((lines, key) => {
    searchBeamLayer.addLayer(L.polyline(lines, {
      pane: PANE, renderer: beamRenderer, interactive: false, lineCap: "round",
      color: RAMPS[Math.floor(key / BUCKETS)][key % BUCKETS], ...style
    }));
  });
}

// The explored roads, shown calmly under the final route
function drawSettledTrace(result) {
  searchBeamLayer.clearLayers();
  const trace = result.trace;
  if (!trace || !trace.length) return;
  addTraceSlice(trace, 0, trace.length, { weight: 2.2, opacity: 0.7 });
  updateHud(result, trace.length);
}

const anim = { paused: false, skip: false };

function animateSearchTrace(result, durationMs, token) {
  return new Promise(resolve => {
    searchBeamLayer.clearLayers();
    const trace = result.trace;
    if (!trace || !trace.length) return resolve();

    anim.paused = false;
    anim.skip = false;
    refreshPauseButton();
    const headSize = Math.max(12, Math.min(400, Math.round(trace.length * 0.012)));
    let elapsed = 0;
    let lastTs = performance.now();
    let drawn = 0;
    let headLayers = [];

    const frame = (now) => {
      if (token !== state.runToken) return resolve();   // cancelled
      if (!anim.paused) elapsed += now - lastTs;
      lastTs = now;
      const upTo = anim.skip ? trace.length : Math.min(trace.length, Math.ceil((elapsed / durationMs) * trace.length));

      if (upTo > drawn) {
        headLayers.forEach(l => searchBeamLayer.removeLayer(l));
        addTraceSlice(trace, drawn, upTo, { weight: 2.6, opacity: 0.9 });
        drawn = upTo;

        // The frontier: roads expanded in the last moments, in white, with a dot at each node
        const from = Math.max(0, drawn - headSize);
        const glow = L.polyline(trace.slice(from, drawn).map(t => t.pts), {
          pane: PANE, renderer: beamRenderer, interactive: false, color: "#ffffff", weight: 4, opacity: 0.95
        });
        headLayers = [glow];
        for (let i = Math.max(from, drawn - 16); i < drawn; i++) {
          const pts = trace[i].pts;
          headLayers.push(L.circleMarker(pts[pts.length - 1], {
            pane: PANE, renderer: beamRenderer, interactive: false, radius: 3.5,
            color: "#f59e0b", weight: 1.5, fillColor: "#fef08a", fillOpacity: 1
          }));
        }
        headLayers.forEach(l => searchBeamLayer.addLayer(l));
        updateHud(result, drawn);
      }

      if (drawn < trace.length) {
        requestAnimationFrame(frame);
      } else {
        setTimeout(resolve, 200);
      }
    };
    requestAnimationFrame(frame);
  });
}

// Bidirectional search: where the two waves touched
function showMeetPoint(latlng) {
  searchBeamLayer.addLayer(L.marker(latlng, {
    icon: L.divIcon({ html: '<div class="meet-pulse"></div>', className: "meet-marker-wrap", iconSize: [22, 22], iconAnchor: [11, 11] }),
    interactive: true, zIndexOffset: 900
  }).bindTooltip("The two waves met here", { direction: "top" }));
}

// ==========================================
// FINAL ROUTE
// A search only stores, for each node, the road it came from. The route is found by following
// those parent links from the Destination back to the Start - so it is drawn in that direction.
// ==========================================
function routeStyle(casing) {
  return casing
    ? { color: "#ffffff", weight: 11, opacity: 0.95, lineCap: "round", lineJoin: "round", interactive: false }
    : { color: "#2563eb", weight: 6.5, opacity: 1, lineCap: "round", lineJoin: "round", className: "route-glow-polyline" };
}

function removeRoute() {
  [routeCasing, activePathPolyline].forEach(l => { if (l) map.removeLayer(l); });
  routeCasing = null;
  activePathPolyline = null;
}

function revealRoute(coords, token, durationMs) {
  return new Promise(resolve => {
    removeRoute();
    if (!coords || coords.length < 2) return resolve();
    routeCasing = L.polyline([], routeStyle(true)).addTo(map);
    activePathPolyline = L.polyline([], routeStyle(false)).addTo(map);
    const casing = routeCasing, line = activePathPolyline;

    const finish = () => {
      casing.setLatLngs(coords);
      line.setLatLngs(coords);
      map.fitBounds(line.getBounds(), { padding: [60, 60], maxZoom: 16, animate: true, duration: 0.8 });
      resolve();
    };
    if (durationMs <= 0) return finish();

    const back = coords.slice().reverse();   // Destination -> Start
    const cum = [0];
    for (let i = 1; i < back.length; i++) {
      cum.push(cum[i - 1] + Math.hypot(back[i][0] - back[i - 1][0], back[i][1] - back[i - 1][1]));
    }
    const total = cum[cum.length - 1] || 1;
    const t0 = performance.now();
    let k = 1;
    const frame = (now) => {
      if (token !== state.runToken) return resolve();
      const p = Math.min(1, (now - t0) / durationMs);
      while (k < back.length - 1 && cum[k] < p * total) k++;
      const part = back.slice(0, k + 1);
      casing.setLatLngs(part);
      line.setLatLngs(part);
      if (p < 1) requestAnimationFrame(frame); else finish();
    };
    requestAnimationFrame(frame);
  });
}

export function clearVisualization() {
  searchBeamLayer.clearLayers();
  removeRoute();
  hud.classList.add("hidden");
  map.getContainer().classList.remove("search-focus");
}

// ==========================================
// LIVE SEARCH PANEL (HUD): what the algorithm is doing while the animation runs
// ==========================================
const hud = document.getElementById("search-hud");
const ALGO_RULES = {
  astar: "Priority queue — always expands the node with the lowest f(n) = g(n) + h(n)",
  ucs: "Priority queue — always expands the cheapest node so far, lowest g(n)",
  gbfs: "Priority queue — always expands the node that looks nearest to the goal, lowest h(n)",
  bfs: "FIFO queue — expands level by level: every road 1 hop away, then 2 hops, …",
  dfs: "LIFO stack — follows one road as deep as it can, turns back only at a dead end",
  bidirectional: "Two BFS waves — one from Start, one from Destination, until they touch",
  ids: "Depth-limited DFS restarted with limit L = 0, 1, 2, … — each round repeats all earlier levels and reaches 1 hop further (only the new ring is drawn)"
};

function valueText(result, v) {
  if (v == null) return "";
  const unit = costUnit();
  switch (result.algorithmKey) {
    case "astar":
    case "ucs": return `g(n) = ${v.toFixed(1)} ${unit} from Start`;
    case "gbfs": return `h(n) = ${v.toFixed(1)} ${unit} to goal`;
    case "bfs": return `depth = ${v} hops`;
    case "bidirectional": return `wave depth = ${v} hops`;
    case "ids": return `depth limit L = ${v}`;
    default: return "";
  }
}

function showHud(result) {
  hud.classList.remove("hidden");
  document.getElementById("hud-title").textContent = result.algorithmName;
  document.getElementById("hud-rule").textContent = ALGO_RULES[result.algorithmKey] || "";
  const bar = (stops) => `<span class="hud-ramp" style="background:linear-gradient(90deg, ${stops.join(",")})"></span>`;
  const two = result.algorithmKey === "bidirectional";
  document.getElementById("hud-legend").innerHTML =
    `<span>${bar(RAMP_STOPS[0])} ${two ? "from Start" : "explored first → last"}</span>` +
    (two ? `<span>${bar(RAMP_STOPS[1])} from Destination</span>` : "") +
    `<span><span class="hud-swatch hud-swatch-front"></span> expanding now</span>` +
    `<span><span class="hud-swatch hud-swatch-route"></span> final route</span>`;
  setHudPhase("🔎 Exploring roads…", "");
  updateHud(result, 0);
}

function updateHud(result, drawn) {
  const n = result.trace.length || 1;
  const total = result.totalExpansions || 0;
  const count = drawn >= n ? total : Math.round((drawn / n) * total);
  document.getElementById("hud-count").textContent = result.algorithmKey === "ids"
    ? `${fmt(total)} expansions over all rounds · ${fmt(result.nodesVisitedCount)} nodes`
    : `${fmt(count)} / ${fmt(total)} nodes expanded`;
  document.getElementById("hud-value").textContent = drawn > 0 ? valueText(result, result.trace[Math.min(n, drawn) - 1].value) : "";
  document.getElementById("hud-bar-fill").style.width = `${Math.min(100, (drawn / n) * 100)}%`;
}

function setHudPhase(text, kind) {
  const el = document.getElementById("hud-phase");
  el.textContent = text;
  el.className = `hud-phase ${kind ? "hud-phase-" + kind : ""}`;
}

function refreshPauseButton() {
  const btn = document.getElementById("hud-pause");
  btn.textContent = anim.paused ? "▶" : "⏸";
  btn.title = anim.paused ? "Resume" : "Pause";
}

// ==========================================
// STEP-BY-STEP DEBUG MODE
// ==========================================
let autoStepTimer = null;

function stopAutoStep() {
  if (autoStepTimer) clearInterval(autoStepTimer);
  autoStepTimer = null;
  const btn = document.getElementById("btn-auto-step");
  if (btn) btn.textContent = "▶ Auto";
}

function toggleAutoStep() {
  if (autoStepTimer) return stopAutoStep();
  if (!state.stepModeActive) return;
  document.getElementById("btn-auto-step").textContent = "⏸ Pause";
  autoStepTimer = setInterval(advanceStepDebug, 140);
}

function renderStepBeam(step) {
  const side = step.type.includes("backward") ? 1 : 0;
  const isVisit = step.type.includes("visit");
  // visit = the node is expanded now (bright); discover = a neighbour is added to the frontier (thin)
  const color = isVisit ? RAMPS[side][side ? 8 : 10] : RAMPS[side][side ? 20 : 2];
  if (step.line) {
    searchBeamLayer.addLayer(L.polyline(toPairs(step.line), {
      pane: PANE, renderer: beamRenderer, color, weight: isVisit ? 4.5 : 2.5,
      opacity: isVisit ? 0.95 : 0.75, dashArray: isVisit ? null : "4,5", interactive: false
    }));
  }
  searchBeamLayer.addLayer(L.circleMarker([step.lat, step.lng], {
    pane: PANE, renderer: beamRenderer, radius: isVisit ? 5 : 3, color: isVisit ? "#ffffff" : color,
    fillColor: color, fillOpacity: 1, weight: isVisit ? 2 : 1, interactive: false
  }));
}

function advanceStepDebug() {
  const result = state.currentResult;
  if (!state.stepModeActive) return stopAutoStep();
  if (!state.stepData || state.stepIndex >= state.stepData.length) {
    stopAutoStep();
    if (result && result.pathFound) {
      state.stepModeActive = false;
      drawSettledTrace(result);
      revealRoute(result.routeCoordinates, state.runToken, 900);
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

  const isVisit = step.type.includes("visit");
  if (isVisit && !map.getBounds().pad(-0.15).contains([step.lat, step.lng])) map.panTo([step.lat, step.lng]);
  document.getElementById("step-count").textContent = `${state.stepIndex} / ${state.stepData.length}`;
  document.getElementById("step-action").textContent = isVisit
    ? "Expand: take this node out of the frontier"
    : "Discover: add this neighbour to the frontier";
  document.getElementById("step-node").textContent = step.name || step.nodeId;
  if (step.limit != null) {
    document.getElementById("step-g").textContent = `Depth: ${step.depth != null ? step.depth : "—"}`;
    document.getElementById("step-h").textContent = `Limit: ${step.limit}`;
    document.getElementById("step-f").textContent = `DLS L=${step.limit}`;
  } else {
    const unit = costUnit();
    const g = step.gCost != null ? step.gCost : step.costSoFar;
    const h = step.heuristic != null ? step.heuristic : (step.fCost != null && step.gCost != null ? step.fCost - step.gCost : null);
    document.getElementById("step-g").textContent = g != null ? `${g.toFixed(2)} ${unit}` : (step.depth != null ? `depth ${step.depth}` : "—");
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
  document.getElementById("btn-next-step").addEventListener("click", () => { stopAutoStep(); advanceStepDebug(); });
  document.getElementById("btn-auto-step").addEventListener("click", toggleAutoStep);
  document.getElementById("hud-pause").addEventListener("click", () => { anim.paused = !anim.paused; refreshPauseButton(); });
  document.getElementById("hud-skip").addEventListener("click", () => { anim.skip = true; anim.paused = false; refreshPauseButton(); });
  document.getElementById("hud-replay").addEventListener("click", replaySearch);
  document.getElementById("btn-close-metrics").addEventListener("click", () => metricsPanel.classList.add("hidden"));
}
