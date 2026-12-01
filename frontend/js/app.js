/**
 * DHAKA SMART ROUTER - ENTRY POINT
 * The road graph is the real OpenStreetMap network of Dhaka (~40k intersections),
 * held by the Python backend. Nothing is hard-coded here:
 *  1. Click the map -> the click is snapped to the nearest road -> Start / Destination.
 *  2. Right-click a road (or use "Block Roads" mode) -> jam / flood / rally / close it.
 *  3. Run any of the 7 search algorithms and watch how it explores the city.
 *
 * Modules:
 *   state.js         shared state           ui.js            toast, sound, menus
 *   map.js           Leaflet map & layers   api_client.js    calls the Python backend
 *   search.js        run / animate / panels incidents.js     block & jam roads
 *   compare.js       all-7 comparison       drive.js         vehicle animation
 *   graph_overlay.js show nodes & edges     utils.js         small helpers
 *   dispatch.js      emergency dispatch (fire / ambulance / police units to incidents)
 *   adversarial.js   Lab 3: Minimax / Alpha-Beta / MCTS ambulance vs a Disruption Agent
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { map, initTileSwitcher } from "./map.js";
import { initUi, showToast, soundClick, soundWarn } from "./ui.js";
import { esc, fmt, haversineKm } from "./utils.js";
import { initSearch, runAlgorithm, stopRun, clearVisualization, runLabel } from "./search.js";
import { initIncidents, openQuickTroubleCard, refreshTroubleRoads } from "./incidents.js";
import { initCompare } from "./compare.js";
import { initDrive } from "./drive.js";
import { initGraphOverlay } from "./graph_overlay.js";
import { initDispatch, handleDispatchClick } from "./dispatch.js";
import { initAdversarial, adversarialPointsChanged, leaveAdversarial } from "./adversarial.js";

window.__dhakaAppStarted = true;   // checked by index.html: shows a message if the app failed to load

let startMarker = null;
let destMarker = null;

// ==========================================
// 1. CLICK -> NEAREST ROAD (snapped by the backend)
// ==========================================
async function snapClick(lat, lng) {
  try {
    const s = await apiClient.snap(lat, lng);
    return { lat: s.lat, lng: s.lng, edgeId: s.edgeId, edge: s.edge, roadName: s.edge.roadName, distanceM: s.distanceM };
  } catch (err) {
    showToast(`⚠️ ${err.message}`, "warn");
    soundWarn();
    return null;
  }
}

function farFromRoadNote(p) {
  return p && p.distanceM > 60 ? ` (nearest road, ${Math.round(p.distanceM)} m from your click)` : "";
}

// ==========================================
// 2. START / DESTINATION MARKERS
// ==========================================
function updatePillDisplay() {
  document.getElementById("lbl-source").textContent = state.start ? state.start.roadName : "Click anywhere on map";
  document.getElementById("lbl-dest").textContent = state.dest ? state.dest.roadName : "Click anywhere on map";
}

function makePin(cls, letter) {
  return L.divIcon({
    html: `<div class="${cls}"><span>${letter}</span></div>`,
    className: cls === "custom-pin-start" ? "start-marker-wrap" : "dest-marker-wrap",
    iconSize: [30, 30],
    iconAnchor: [15, 30]
  });
}

function placeMarkers() {
  if (startMarker) { map.removeLayer(startMarker); startMarker = null; }
  if (destMarker) { map.removeLayer(destMarker); destMarker = null; }
  if (state.start) {
    startMarker = L.marker([state.start.lat, state.start.lng], { icon: makePin("custom-pin-start", "A"), zIndexOffset: 1000 }).addTo(map);
    startMarker.bindTooltip(`🟢 <b>Start</b><br>${esc(state.start.roadName)}`, { direction: "top", offset: [0, -28] });
  }
  if (state.dest) {
    destMarker = L.marker([state.dest.lat, state.dest.lng], { icon: makePin("custom-pin-dest", "B"), zIndexOffset: 1000 }).addTo(map);
    destMarker.bindTooltip(`🔴 <b>Destination</b><br>${esc(state.dest.roadName)}`, { direction: "top", offset: [0, -28] });
  }
}

function setStartLocation(p) {
  stopRun();
  state.start = p;
  state.dest = null;
  state.currentResult = null;
  clearVisualization();
  placeMarkers();
  if (startMarker) startMarker.openTooltip();
  updatePillDisplay();
  showToast(`🟢 Start: ${p.roadName}${farFromRoadNote(p)} — now click the Destination`, "info");
}

function setDestLocation(p, quiet = false) {
  if (state.start && haversineKm(state.start.lat, state.start.lng, p.lat, p.lng) * 1000 < 20) {
    showToast("⚠️ Destination is too close to Start! Click a different location", "warn");
    return false;
  }
  state.dest = p;
  placeMarkers();
  if (destMarker) destMarker.openTooltip();
  updatePillDisplay();
  if (!quiet) showToast(`🔴 Destination: ${p.roadName}${farFromRoadNote(p)} — computing route...`, "ok");
  return true;
}

function clearRoute(silent = false) {
  stopRun();
  clearVisualization();
  state.start = null;
  state.dest = null;
  state.currentResult = null;
  placeMarkers();
  updatePillDisplay();
  document.getElementById("metrics-panel").classList.add("hidden");
  document.getElementById("step-panel").classList.add("hidden");
  if (!silent) showToast("Route and markers cleared. Click anywhere on map to set Start.", "info");
}

let clickBusy = false;
async function handleMapPointClick(lat, lng) {
  // Emergency mode: a click places an incident (or a new station)
  if (state.emergencyMode && !state.troubleMode) {
    handleDispatchClick(lat, lng);
    return;
  }
  if (clickBusy) return;
  clickBusy = true;
  const p = await snapClick(lat, lng);
  clickBusy = false;
  if (!p) return;

  // Block-roads mode: a click opens the incident card for the clicked road
  if (state.troubleMode) {
    openQuickTroubleCard(p.edge);
    return;
  }

  // Lab 3: the same two clicks, but the Destination starts an adversarial episode instead
  if (state.adversarialMode) {
    if (!state.start || state.dest) {
      setStartLocation(p);
      adversarialPointsChanged();
    } else if (setDestLocation(p, true)) {
      adversarialPointsChanged(true);
    }
    return;
  }

  // Two clicks: Start, then Destination (a third click starts over)
  if (!state.start || state.dest) {
    setStartLocation(p);
    return;
  }
  if (setDestLocation(p)) {
    setTimeout(() => runAlgorithm(false), 120);
  }
}

function initMapClicks() {
  // A click on the map while a popup is open only closes the popup (Leaflet closes it on
  // "preclick", then still sends "click"). Remember that, so the click does not also place
  // a Start point or an emergency incident.
  let popupOpen = false;
  let clickClosedPopup = false;
  map.on("popupopen", () => { popupOpen = true; });
  map.on("popupclose", () => { popupOpen = false; });
  map.on("preclick", () => { clickClosedPopup = popupOpen; });

  map.on("click", (e) => {
    if (clickClosedPopup) { clickClosedPopup = false; return; }
    if (e.originalEvent && e.originalEvent.detail > 1) return;   // 2nd click of a double-click = zoom
    handleMapPointClick(e.latlng.lat, e.latlng.lng);
  });

  // Right-click any road: open its incident card directly
  map.on("contextmenu", async (e) => {
    const p = await snapClick(e.latlng.lat, e.latlng.lng);
    if (p) openQuickTroubleCard(p.edge);
  });

  document.getElementById("btn-swap-nodes").addEventListener("click", () => {
    if (!state.start || !state.dest) {
      showToast("Set both Start and Destination on map before swapping!", "warn");
      return;
    }
    [state.start, state.dest] = [state.dest, state.start];
    placeMarkers();
    updatePillDisplay();
    showToast("⇄ Swapped Start and Destination!", "info");
    if (state.currentResult) runAlgorithm(false);
  });

  updatePillDisplay();
}

// ==========================================
// 3. TOP-BAR CONTROLS
// ==========================================
function initControls() {
  const selAlgo = document.getElementById("sel-algo");
  const selCostMode = document.getElementById("sel-cost-mode");
  const selVehicle = document.getElementById("sel-vehicle");
  const btnRun = document.getElementById("btn-run");
  const btnStep = document.getElementById("btn-step");
  const btnCompare = document.getElementById("btn-compare");
  const btnClear = document.getElementById("btn-clear");
  const navbar = document.getElementById("navbar");
  const btnMobileMenu = document.getElementById("btn-mobile-menu");
  const btnMobileRun = document.getElementById("btn-mobile-run");

  // Mobile drawer
  const closeMobileDrawer = () => {
    if (navbar.classList.contains("nav-open")) {
      navbar.classList.remove("nav-open");
      btnMobileMenu.innerHTML = `<span class="hamburger-icon">☰</span><span class="menu-label">Options</span>`;
      setTimeout(() => map.invalidateSize(), 240);
    }
  };
  btnMobileMenu.addEventListener("click", () => {
    soundClick();
    navbar.classList.toggle("nav-open");
    const isExpanded = navbar.classList.contains("nav-open");
    btnMobileMenu.innerHTML = isExpanded
      ? `<span class="hamburger-icon">✕</span><span class="menu-label">Close</span>`
      : `<span class="hamburger-icon">☰</span><span class="menu-label">Options</span>`;
    setTimeout(() => map.invalidateSize(), 240);
  });
  btnMobileRun.addEventListener("click", () => {
    soundClick();
    closeMobileDrawer();
    runAlgorithm(false);
  });
  [btnRun, btnStep, btnCompare, btnClear].forEach(btn => btn.addEventListener("click", closeMobileDrawer));
  map.on("click", closeMobileDrawer);

  // Settings in the "⋯" menu: changing them re-runs the current route
  selCostMode.addEventListener("change", (e) => {
    state.costMode = e.target.value;
    soundClick();
    if (state.currentResult) runAlgorithm(false);
  });
  selVehicle.addEventListener("change", (e) => {
    state.vehicleType = e.target.value;
    soundClick();
    showToast(`Vehicle: ${selVehicle.options[selVehicle.selectedIndex].text}`, "info");
    if (state.currentResult) runAlgorithm(false);
  });

  // Main buttons
  btnRun.addEventListener("click", () => { soundClick(); runAlgorithm(false); });
  btnStep.addEventListener("click", () => { soundClick(); runAlgorithm(true); });
  btnClear.addEventListener("click", () => {
    soundClick();
    if (state.emergencyMode) document.getElementById("dp-clear").click();   // clears the incidents
    else clearRoute();
    if (state.adversarialMode) adversarialPointsChanged();
  });

  // Run buttons show the chosen algorithm, e.g. "▶ Run A*"
  const refreshRunLabels = () => {
    if (!btnRun.disabled) btnRun.textContent = runLabel();
    btnMobileRun.textContent = runLabel();
  };
  selAlgo.addEventListener("change", () => { soundClick(); refreshRunLabels(); });
  refreshRunLabels();
}

// ==========================================
// 4. BACKEND CONNECTION & GRAPH SIZE
// ==========================================
async function connectBackend() {
  const badge = document.getElementById("backend-badge");
  const graphBadge = document.getElementById("graph-badge");
  state.graphInfo = await apiClient.graphInfo();
  if (!state.graphInfo) {
    badge.textContent = "🔴 Backend Offline";
    badge.className = "badge badge-offline";
    showToast("❌ Python backend is not running. Start it with: python3 run.py", "error", 10000);
    return;
  }
  badge.textContent = "🟢 Python Backend: Online";
  badge.className = "badge badge-online";
  graphBadge.textContent = `${fmt(state.graphInfo.nodeCount)} nodes · ${fmt(state.graphInfo.edgeCount)} roads`;
  const b = state.graphInfo.bbox;
  if (b) map.setMaxBounds(L.latLngBounds([b.south - 0.05, b.west - 0.05], [b.north + 0.05, b.east + 0.05]));
  await refreshTroubleRoads();
  showToast(`📍 Real Dhaka road graph loaded: ${fmt(state.graphInfo.nodeCount)} intersections. Click the map to set Start.`, "info", 6000);
}

// ==========================================
// START THE APP
// ==========================================
initUi();
initTileSwitcher();
initMapClicks();
initControls();
initSearch();
initIncidents();
initCompare();
initDrive();
initGraphOverlay();
initDispatch({ onEnter: () => { leaveAdversarial(); clearRoute(true); } });
initAdversarial({
  onEnter: () => { stopRun(); clearVisualization(); },   // keep Start / Destination, drop the Lab 2 route
  setDestinationAt: async (lat, lng) => {
    const p = await snapClick(lat, lng);
    if (p && setDestLocation(p, true)) adversarialPointsChanged(true);
  }
});
connectBackend();
