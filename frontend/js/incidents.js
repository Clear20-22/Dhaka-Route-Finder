/**
 * ROAD INCIDENTS: the card that opens when you click a road (jam / flood / rally /
 * construction / block / normal), the coloured lines for changed roads, the
 * "Clear All Road Blocks" button and the "Block Roads" click mode.
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { map, troubleDisplayLayer } from "./map.js";
import { showToast, soundClick } from "./ui.js";
import { esc } from "./utils.js";
import { runAlgorithm } from "./search.js";

const quickTroubleCard = document.getElementById("quick-trouble-card");
const qtRoadName = document.getElementById("qt-road-name");
const qtRoadNodes = document.getElementById("qt-road-nodes");
const selExtent = document.getElementById("sel-extent");
const chkBothDirections = document.getElementById("chk-both-directions");
const sliderJam = document.getElementById("slider-jam");
const sliderSpeed = document.getElementById("slider-speed");
const sliderCrime = document.getElementById("slider-crime");
const troubleCountEl = document.getElementById("trouble-count");

let activeEditingEdge = null;
let activeHoverPolyline = null;
let sliderStart = {};   // slider values when the card opened (only changed sliders are sent)

// What each 1-click button changes on the road
const TROUBLE_CHANGES = {
  jam: { jamMultiplier: 3.0, isWaterlogged: false, isProtestBlocked: false, isConstruction: false, isClosed: false },
  water: { isWaterlogged: true, isProtestBlocked: false, isClosed: false },
  protest: { isProtestBlocked: true, isWaterlogged: false, isClosed: false },
  construction: { isConstruction: true, jamMultiplier: 2.2 },
  closed: { isClosed: true },
  normal: { jamMultiplier: 1.0, isWaterlogged: false, isProtestBlocked: false, isConstruction: false, isClosed: false, crimeRisk: 0.05 }
};

const TROUBLE_MESSAGES = {
  jam: ["🚗 Heavy jam (3.0x) on", "warn"],
  water: ["🌧️ Flooded & impassable:", "warn"],
  protest: ["📢 Rally barricade on", "warn"],
  construction: ["🚧 Construction work on", "warn"],
  closed: ["⛔ Road blocked:", "error"],
  normal: ["🧹 Back to normal:", "ok"]
};

function edgeStatusText(e) {
  const parts = [];
  if (e.isClosed) parts.push("⛔ closed");
  if (e.isWaterlogged) parts.push("🌧️ flooded");
  if (e.isProtestBlocked) parts.push("📢 rally");
  if (e.isConstruction) parts.push("🚧 construction");
  if (e.jamMultiplier > 1.01) parts.push(`🚗 jam ${e.jamMultiplier.toFixed(1)}x`);
  return parts.length ? parts.join(", ") : "normal";
}

// edge = a road piece from the backend (/api/snap or /api/edges/troubled), with its coordinates
export function openQuickTroubleCard(edge) {
  activeEditingEdge = edge;
  qtRoadName.textContent = edge.roadName;
  qtRoadNodes.textContent =
    `${edge.fromName} ⟷ ${edge.toName} · ${(edge.baseDistance * 1000).toFixed(0)} m · ` +
    `${edge.baseSpeed} km/h · now: ${edgeStatusText(edge)}`;

  sliderJam.value = edge.jamMultiplier;
  sliderSpeed.value = edge.baseSpeed;
  sliderCrime.value = edge.crimeRisk;
  document.getElementById("val-jam-factor").textContent = `${Number(edge.jamMultiplier).toFixed(1)}x`;
  document.getElementById("val-speed-limit").textContent = `${edge.baseSpeed} km/h`;
  document.getElementById("val-crime-risk").textContent = `${Number(edge.crimeRisk).toFixed(2)}`;
  sliderStart = { jam: sliderJam.value, speed: sliderSpeed.value, crime: sliderCrime.value };

  quickTroubleCard.classList.remove("hidden");

  // Highlight the selected road in orange
  if (activeHoverPolyline) map.removeLayer(activeHoverPolyline);
  activeHoverPolyline = L.polyline(edge.coordinates, {
    color: "#f59e0b", weight: 7, opacity: 0.95, interactive: false
  }).addTo(map);
}

function closeTroubleCard() {
  quickTroubleCard.classList.add("hidden");
  activeEditingEdge = null;
  if (activeHoverPolyline) {
    map.removeLayer(activeHoverPolyline);
    activeHoverPolyline = null;
  }
}

async function applyRoadChange(changes, message, type) {
  const edge = activeEditingEdge;
  if (!edge) return;
  const extentM = selExtent ? parseInt(selExtent.value, 10) : 0;
  const bothDirections = chkBothDirections ? chkBothDirections.checked : true;
  try {
    const res = await apiClient.updateEdge(edge.id, changes, extentM, bothDirections);
    const pieces = res.edgeIds.length;
    const twins = res.twinEdgeIds && res.twinEdgeIds.length ? `, incl. ${res.twinEdgeIds.length} on the other carriageway` : "";
    showToast(`${message} "${edge.roadName}" — ${(res.lengthKm * 1000).toFixed(0)} m, ${pieces} road piece${pieces > 1 ? "s" : ""}${twins}`, type, 5000);
  } catch (err) {
    showToast(`❌ ${err.message}`, "error");
    return;
  }
  closeTroubleCard();
  await refreshTroubleRoads();
  window.dispatchEvent(new Event("roads-changed"));   // the emergency dispatcher plans again
  if (state.currentResult && state.start && state.dest) runAlgorithm(false);   // re-route around it
}

// ---------- Changed roads drawn on the map ----------
function troubleStyle(e) {
  if (e.isClosed) return { color: "#374151", weight: 6, dashArray: "4,6", opacity: 0.95 };
  if (e.isWaterlogged) return { color: "#06b6d4", weight: 7, dashArray: "6,6", opacity: 0.95 };
  if (e.isProtestBlocked) return { color: "#ec4899", weight: 7, dashArray: "5,5", opacity: 0.95 };
  if (e.isConstruction) return { color: "#eab308", weight: 6, dashArray: "4,4", opacity: 0.9 };
  if (e.jamMultiplier >= 1.5) return { color: "#ef4444", weight: 6, opacity: 0.85 };
  return { color: "#8b5cf6", weight: 5, opacity: 0.8 };   // custom speed / crime only
}

export async function refreshTroubleRoads() {
  let edges = [];
  try {
    edges = await apiClient.troubledEdges();
  } catch (err) {
    return;
  }
  troubleDisplayLayer.clearLayers();
  edges.forEach(edge => {
    const pl = L.polyline(edge.coordinates, troubleStyle(edge));
    pl.bindTooltip(
      `<b>${esc(edge.roadName)}</b><br>` +
      `${esc(edgeStatusText(edge))} · ${(edge.baseDistance * 1000).toFixed(0)} m<br>` +
      `<span style="font-size:10px; color:#cbd5e1">Click to edit or clear</span>`,
      { sticky: true }
    );
    pl.on("click", (ev) => {
      L.DomEvent.stopPropagation(ev);
      openQuickTroubleCard(edge);
    });
    troubleDisplayLayer.addLayer(pl);
  });
  if (troubleCountEl) {
    troubleCountEl.textContent = `${edges.length} road piece${edges.length === 1 ? "" : "s"} changed`;
    troubleCountEl.classList.toggle("has-trouble", edges.length > 0);
  }
}

export function initIncidents() {
  document.getElementById("qt-close").addEventListener("click", closeTroubleCard);

  // 1-click incident buttons
  document.querySelectorAll(".qt-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const kind = btn.getAttribute("data-trouble");
      const changes = { ...TROUBLE_CHANGES[kind] };
      if (kind === "normal" && activeEditingEdge) changes.baseSpeed = activeEditingEdge.defaultSpeed;
      const [message, type] = TROUBLE_MESSAGES[kind];
      soundClick();
      applyRoadChange(changes, message, type);
    });
  });

  // Fine-tuning sliders
  document.getElementById("btn-toggle-custom-sliders").addEventListener("click", () => {
    document.getElementById("qt-custom-controls").classList.toggle("hidden");
  });
  sliderJam.addEventListener("input", (e) => {
    document.getElementById("val-jam-factor").textContent = `${parseFloat(e.target.value).toFixed(1)}x`;
  });
  sliderSpeed.addEventListener("input", (e) => {
    document.getElementById("val-speed-limit").textContent = `${e.target.value} km/h`;
  });
  sliderCrime.addEventListener("input", (e) => {
    document.getElementById("val-crime-risk").textContent = `${parseFloat(e.target.value).toFixed(2)}`;
  });
  document.getElementById("btn-apply-custom-trouble").addEventListener("click", () => {
    soundClick();
    // Send only the sliders the user moved (a slider rounds values, e.g. 18.5 km/h -> 19)
    const changes = {};
    if (sliderJam.value !== sliderStart.jam) changes.jamMultiplier = parseFloat(sliderJam.value);
    if (sliderSpeed.value !== sliderStart.speed) changes.baseSpeed = parseFloat(sliderSpeed.value);
    if (sliderCrime.value !== sliderStart.crime) changes.crimeRisk = parseFloat(sliderCrime.value);
    if (!Object.keys(changes).length) {
      showToast("Move a slider first to change this road", "info");
      return;
    }
    applyRoadChange(changes, "🎚️ Custom conditions set on", "ok");
  });

  // Clear every road change
  document.getElementById("btn-reset-roads").addEventListener("click", async () => {
    soundClick();
    try {
      await apiClient.resetRoads();
    } catch (err) {
      showToast(`❌ ${err.message}`, "error");
      return;
    }
    await refreshTroubleRoads();
    showToast("🧹 All road blocks, floods and jams cleared", "ok");
    window.dispatchEvent(new Event("roads-changed"));
    if (state.currentResult && state.start && state.dest) runAlgorithm(false);
  });

  // "Block Roads" mode: map clicks open this card instead of setting Start/Destination
  const btnToggleTrouble = document.getElementById("btn-toggle-trouble-mode");
  btnToggleTrouble.addEventListener("click", () => {
    state.troubleMode = !state.troubleMode;
    if (state.troubleMode) {
      btnToggleTrouble.textContent = "🚧 Mode: Block Roads";
      btnToggleTrouble.classList.add("active-trouble");
      showToast("🚧 Block Roads mode: click any road to block, flood or jam it", "warn");
    } else {
      btnToggleTrouble.textContent = "🖱️ Mode: Set Start/Dest";
      btnToggleTrouble.classList.remove("active-trouble");
      showToast("🖱️ Start/Dest mode: click the map to set Start and Destination", "info");
    }
  });
}
