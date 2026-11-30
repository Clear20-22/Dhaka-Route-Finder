/**
 * EMERGENCY DISPATCH: fire stations, hospitals and police stations on the map; you place
 * incidents (fire / medical / accident / robbery) by clicking, and the backend decides which
 * station sends how many units to which incident.
 *
 * What the map shows after every change:
 *   1. the search wave spreading from each incident until it has found enough stations,
 *   2. the route of every unit that is sent (red = fire, green = ambulance, blue = police),
 *   3. the units driving; their speed on screen follows their real arrival time.
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { map, beamRenderer } from "./map.js";
import { showToast, soundClick, soundSuccess, soundWarn } from "./ui.js";
import { esc, fmt, toPairs } from "./utils.js";
import { setTroubleMode } from "./incidents.js";

const SERVICE = {
  fire: { icon: "🚒", color: "#ef4444", label: "Fire unit", place: "Fire station" },
  ambulance: { icon: "🚑", color: "#10b981", label: "Ambulance", place: "Hospital", stationIcon: "🏥" },
  police: { icon: "🚓", color: "#3b82f6", label: "Police unit", place: "Police station" }
};
const INCIDENT_ICON = { fire: "🔥", medical: "🩺", accident: "💥", crime: "🚨" };
const SEVERITY_LABEL = { 1: "Low", 2: "Medium", 3: "High" };
const WAVE_COLORS = ["#f59e0b", "#a855f7", "#06b6d4", "#84cc16", "#f472b6", "#fb923c"];

const panel = document.getElementById("dispatch-panel");
const stationLayer = L.layerGroup();
const waveLayer = L.layerGroup();
const routeLayer = L.layerGroup();
const incidentLayer = L.layerGroup();
const unitLayer = L.layerGroup();

const d = {
  config: null,
  stations: [],
  incidents: [],          // { id, lat, lng, type, severity } - what is sent to the backend
  plan: null,             // last answer of /api/dispatch/plan
  type: "fire",
  severity: 2,
  strategy: "optimal",
  addStationService: null,   // set while "Add station" waits for a map click
  nextId: 1,
  token: 0                // a new plan / animation cancels the running one
};
let onEnterMode = () => {};

// ==========================================
// STATIONS
// ==========================================
function stationIcon(st, used) {
  const s = SERVICE[st.service];
  const empty = st.units === 0;
  return L.divIcon({
    html: `<div class="st-badge st-${st.service}${used ? " st-active" : ""}${empty ? " st-empty" : ""}">${s.stationIcon || s.icon}</div>`,
    className: "st-wrap", iconSize: [22, 22], iconAnchor: [11, 11]
  });
}

function stationPopup(st) {
  const s = SERVICE[st.service];
  const used = (d.plan && d.plan.stationUse[st.id]) || 0;
  const box = document.createElement("div");
  box.className = "st-popup";
  box.innerHTML = `
    <div class="st-popup-title">${s.stationIcon || s.icon} ${esc(st.name)}</div>
    <div class="st-popup-sub">${s.place}${st.custom ? " · added by you" : " · OpenStreetMap"}</div>
    <div class="st-popup-row">
      <span>${s.label}s here</span>
      <span class="st-stepper">
        <button data-act="minus" title="One unit fewer">−</button>
        <strong>${st.units}</strong>
        <button data-act="plus" title="One unit more">+</button>
      </span>
    </div>
    ${used ? `<div class="st-popup-used">Sending ${used} of ${st.units} now</div>` : ""}
    <button class="st-popup-remove" data-act="remove">Remove this station</button>`;
  box.addEventListener("click", async (e) => {
    const act = e.target.getAttribute("data-act");
    if (!act) return;
    try {
      if (act === "remove") {
        await apiClient.deleteStation(st.id);
        showToast(`Removed: ${st.name}`, "info");
      } else {
        const units = Math.max(0, Math.min(20, st.units + (act === "plus" ? 1 : -1)));
        if (units === st.units) return;
        await apiClient.setStationUnits(st.id, units);
      }
    } catch (err) {
      showToast(`❌ ${err.message}`, "error");
      return;
    }
    map.closePopup();
    await loadStations();
    // + / −: open the popup again with the new number, so several clicks in a row work
    const fresh = act === "remove" ? null : d.stations.find(s => s.id === st.id);
    if (fresh) openStationPopup(fresh);
    replan({ waves: false });
  });
  return box;
}

function openStationPopup(st) {
  L.popup({ offset: [0, -6] }).setLatLng([st.lat, st.lng]).setContent(stationPopup(st)).openOn(map);
}

function drawStations() {
  stationLayer.clearLayers();
  const use = (d.plan && d.plan.stationUse) || {};
  d.stations.forEach(st => {
    const used = use[st.id] || 0;
    const m = L.marker([st.lat, st.lng], { icon: stationIcon(st, used), zIndexOffset: used ? 600 : 0 });
    m.bindTooltip(`<b>${esc(st.name)}</b><br>${st.units} ${SERVICE[st.service].label.toLowerCase()}${st.units === 1 ? "" : "s"}` +
      (used ? ` · sending ${used}` : ""), { direction: "top", offset: [0, -8] });
    m.on("click", (ev) => {
      L.DomEvent.stopPropagation(ev);
      openStationPopup(st);
    });
    stationLayer.addLayer(m);
  });
  const count = (svc) => d.stations.filter(s => s.service === svc).length;
  document.getElementById("dp-station-count").textContent =
    `🚒 ${count("fire")} fire stations · 🏥 ${count("ambulance")} hospitals · 🚓 ${count("police")} police stations`;
}

async function loadStations() {
  try {
    d.stations = await apiClient.dispatchStations();
  } catch (err) {
    showToast(`❌ ${err.message}`, "error");
  }
  drawStations();
}

// ==========================================
// INCIDENTS
// ==========================================
function needsText(needs) {
  return Object.entries(needs).map(([svc, n]) => `${n} ${SERVICE[svc].icon}`).join("  ");
}

function selectedNeeds() {
  const t = d.config && d.config.incidentTypes.find(x => x.key === d.type);
  if (!t) return {};
  const needs = {};
  Object.entries(t.needs).forEach(([svc, bySeverity]) => {
    if (bySeverity[d.severity - 1] > 0) needs[svc] = bySeverity[d.severity - 1];
  });
  return needs;
}

function refreshChooser() {
  document.querySelectorAll(".dp-type").forEach(b => b.classList.toggle("active", b.dataset.type === d.type));
  document.querySelectorAll(".dp-sev").forEach(b => b.classList.toggle("active", Number(b.dataset.sev) === d.severity));
  const t = d.config && d.config.incidentTypes.find(x => x.key === d.type);
  document.getElementById("dp-needs").innerHTML = t
    ? `<b>${esc(t.label)}</b> (${SEVERITY_LABEL[d.severity]}) needs: ${needsText(selectedNeeds())} · priority ${t.weight * d.severity}`
    : "";
  const hint = document.getElementById("dp-hint");
  hint.textContent = d.addStationService
    ? `Click the map where the new ${SERVICE[d.addStationService].place.toLowerCase()} stands`
    : "Then click the map where it happened";
  hint.classList.toggle("dp-hint-station", !!d.addStationService);
}

function drawIncidents() {
  incidentLayer.clearLayers();
  d.incidents.forEach(inc => {
    const planned = d.plan && d.plan.incidents.find(p => p.id === inc.id);
    const at = planned ? [planned.lat, planned.lng] : [inc.lat, inc.lng];
    const m = L.marker(at, {
      icon: L.divIcon({
        html: `<div class="inc-marker inc-sev-${inc.severity}">${INCIDENT_ICON[inc.type]}</div>`,
        className: "inc-wrap", iconSize: [36, 36], iconAnchor: [18, 18]
      }),
      zIndexOffset: 1200
    });
    const label = planned ? planned.label : inc.type;
    m.bindTooltip(`<b>${esc(label)}</b> · ${SEVERITY_LABEL[inc.severity]}` +
      (planned && planned.firstArrivalMin != null ? `<br>First help in ${planned.firstArrivalMin.toFixed(1)} min` : ""),
      { direction: "top", offset: [0, -16] });
    incidentLayer.addLayer(m);
  });
}

function resolveIncident(id) {
  d.incidents = d.incidents.filter(i => i.id !== id);
  showToast("✓ Incident resolved — its units are free again", "ok");
  replan({ waves: false });
}

// ==========================================
// THE PLAN: ask the backend, then show it
// ==========================================
async function replan({ waves = true } = {}) {
  const token = ++d.token;
  [waveLayer, routeLayer, unitLayer].forEach(l => l.clearLayers());
  if (!d.incidents.length) {
    d.plan = null;
    drawIncidents();
    drawStations();
    renderPanel();
    map.getContainer().classList.remove("search-focus");
    return;
  }
  let plan;
  try {
    plan = await apiClient.dispatchPlan(d.incidents, d.strategy, waves);
  } catch (err) {
    if (token === d.token) {
      showToast(`❌ ${err.message}`, "error");
      drawIncidents();   // still show where the incidents are; the next plan will include them
      setPhase(`⚠️ Could not plan: ${err.message}`);
    }
    return;
  }
  if (token !== d.token) return;
  d.plan = plan;
  drawIncidents();
  drawStations();
  renderPanel();
  map.getContainer().classList.add("search-focus");

  if (waves) await animateWaves(plan, token);
  if (token !== d.token) return;
  await revealRoutes(plan, token);
  if (token !== d.token) return;
  await driveUnits(plan, token);
  if (token !== d.token) return;
  if (plan.totals.unitsMissing > 0) soundWarn(); else soundSuccess();
}

// 1. The search: a wave from every incident, until it has found enough stations
function animateWaves(plan, token) {
  return new Promise(resolve => {
    const waveSets = plan.incidents
      .map((inc, i) => ({ lines: (inc.trace || []).map(t => toPairs(t[0])), color: WAVE_COLORS[i % WAVE_COLORS.length] }))
      .filter(w => w.lines.length);
    if (!waveSets.length) return resolve();
    setPhase("🔎 Searching outwards from each incident for the nearest stations…");
    const durationMs = 1800;
    const t0 = performance.now();
    const drawn = waveSets.map(() => 0);

    const frame = (now) => {
      if (token !== d.token) return resolve();
      const p = Math.min(1, (now - t0) / durationMs);
      waveSets.forEach((w, k) => {
        const upTo = Math.ceil(p * w.lines.length);
        if (upTo > drawn[k]) {
          waveLayer.addLayer(L.polyline(w.lines.slice(drawn[k], upTo), {
            pane: "searchPane", renderer: beamRenderer, interactive: false,
            color: w.color, weight: 2, opacity: 0.5
          }));
          drawn[k] = upTo;
        }
      });
      if (p < 1) requestAnimationFrame(frame); else setTimeout(resolve, 150);
    };
    requestAnimationFrame(frame);
  });
}

function allAssignments(plan) {
  const list = [];
  plan.incidents.forEach(inc => inc.assignments.forEach(a => list.push({ inc, a })));
  return list;
}

// 2. The routes, drawn from each station towards its incident
function revealRoutes(plan, token) {
  return new Promise(resolve => {
    routeLayer.clearLayers();
    const items = allAssignments(plan).filter(x => x.a.route.length > 1).map(({ inc, a }) => {
      const style = { lineCap: "round", lineJoin: "round" };
      const casing = L.polyline([], { ...style, color: "#ffffff", weight: 8, opacity: 0.9, interactive: false });
      const line = L.polyline([], { ...style, color: SERVICE[a.service].color, weight: 4.5, opacity: 1 });
      line.bindTooltip(`${SERVICE[a.service].icon} <b>${esc(a.stationName)}</b>${a.units > 1 ? ` ×${a.units}` : ""}<br>` +
        `→ ${esc(inc.label)} · ${a.etaMin.toFixed(1)} min · ${a.distanceKm} km`, { sticky: true });
      routeLayer.addLayer(casing);
      routeLayer.addLayer(line);
      return { a, casing, line };
    });
    if (!items.length) return resolve();
    setPhase("🛣️ Routes of the units that are sent");
    const durationMs = 900;
    const t0 = performance.now();
    const frame = (now) => {
      if (token !== d.token) return resolve();
      const p = Math.min(1, (now - t0) / durationMs);
      items.forEach(({ a, casing, line }) => {
        const part = a.route.slice(0, Math.max(2, Math.ceil(p * a.route.length)));
        casing.setLatLngs(part);
        line.setLatLngs(part);
      });
      if (p < 1) requestAnimationFrame(frame); else resolve();
    };
    requestAnimationFrame(frame);
  });
}

// 3. The units drive. Screen time is proportional to the real arrival time, so the order is real.
function markArrived(inc, a) {
  const row = panel.querySelector(`[data-row="${inc.id}|${a.service}|${a.stationId}"]`);
  if (row) row.classList.add("arrived");
}

function driveUnits(plan, token) {
  return new Promise(resolve => {
    unitLayer.clearLayers();
    // A station on the incident's own road node has no route to drive: it is there already
    allAssignments(plan).filter(x => x.a.route.length <= 1).forEach(({ inc, a }) => markArrived(inc, a));
    const items = allAssignments(plan).filter(x => x.a.route.length > 1);
    if (!items.length) { setPhase(""); return resolve(); }
    const worst = Math.max(...items.map(x => x.a.etaMin), 0.1);
    const totalMs = Math.min(9000, Math.max(3000, worst * 350));
    setPhase("🚨 Units on the way — screen speed follows the real arrival times");

    const units = items.map(({ inc, a }) => {
      const pts = a.route;
      const cum = [0];
      for (let i = 1; i < pts.length; i++) {
        cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
      }
      const marker = L.marker(pts[0], {
        icon: L.divIcon({
          html: `<div class="unit-marker unit-${a.service}">${SERVICE[a.service].icon}${a.units > 1 ? `<sup>×${a.units}</sup>` : ""}</div>`,
          className: "unit-wrap", iconSize: [30, 30], iconAnchor: [15, 15]
        }),
        zIndexOffset: 2000, interactive: false
      });
      unitLayer.addLayer(marker);
      return { inc, a, pts, cum, marker, ms: (a.etaMin / worst) * totalMs, seg: 0, arrived: false };
    });

    const t0 = performance.now();
    const frame = (now) => {
      if (token !== d.token) return resolve();
      let moving = false;
      units.forEach(u => {
        if (u.arrived) return;
        const p = Math.min(1, (now - t0) / Math.max(1, u.ms));
        const dist = p * u.cum[u.cum.length - 1];
        while (u.seg < u.cum.length - 2 && u.cum[u.seg + 1] < dist) u.seg++;
        const len = u.cum[u.seg + 1] - u.cum[u.seg];
        const f = len > 0 ? (dist - u.cum[u.seg]) / len : 1;
        const a = u.pts[u.seg], b = u.pts[u.seg + 1];
        u.marker.setLatLng([a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])]);
        if (p >= 1) {
          u.arrived = true;
          unitLayer.removeLayer(u.marker);
          markArrived(u.inc, u.a);
        } else {
          moving = true;
        }
      });
      if (moving) requestAnimationFrame(frame); else { setPhase("✅ Every unit that was sent has arrived"); resolve(); }
    };
    requestAnimationFrame(frame);
  });
}

// ==========================================
// THE PANEL
// ==========================================
function setPhase(text) {
  const el = document.getElementById("dp-phase");
  el.textContent = text;
  el.classList.toggle("hidden", !text);
}

function totalsLine(t) {
  return `${t.weightedMin.toFixed(1)} · avg ${t.averageEtaMin.toFixed(1)} min` +
    (t.unitsMissing ? ` · ${t.unitsMissing} missing` : "");
}

function renderPanel() {
  const summary = document.getElementById("dp-summary");
  const list = document.getElementById("dp-incidents");
  const plan = d.plan;
  if (!plan) {
    summary.innerHTML = "";
    list.innerHTML = `<div class="dp-empty">No active incident. Choose what happened above and click the map.<br>` +
      `Add two or three close together to see how the units are shared.</div>`;
    setPhase("");
    return;
  }

  const t = plan.totals;
  const opt = plan.comparison.optimal, gr = plan.comparison.greedy;
  let verdict;
  if (opt.missingPriority < gr.missingPriority - 1e-9) {
    verdict = `<span class="dp-better">Optimal covers more urgent needs than Greedy</span>`;
  } else if (gr.weightedMin - opt.weightedMin > 0.05) {
    const pct = (gr.weightedMin - opt.weightedMin) / gr.weightedMin * 100;
    verdict = `<span class="dp-better">Optimal is ${pct.toFixed(1)}% better than Greedy</span>`;
  } else {
    verdict = `<span class="dp-same">Here both strategies give the same plan</span>`;
  }
  summary.innerHTML = `
    <div class="dp-kpis">
      <div class="dp-kpi"><b>${t.unitsSent}</b><span>units sent</span></div>
      <div class="dp-kpi"><b>${t.averageEtaMin.toFixed(1)}</b><span>avg min</span></div>
      <div class="dp-kpi"><b>${t.worstEtaMin.toFixed(1)}</b><span>slowest min</span></div>
      <div class="dp-kpi ${t.unitsMissing ? "dp-kpi-bad" : ""}"><b>${t.unitsMissing}</b><span>missing</span></div>
    </div>
    <div class="dp-compare">
      <div class="dp-compare-head">Total of priority × arrival minutes (lower is better)</div>
      <div class="dp-compare-row ${plan.strategy === "optimal" ? "chosen" : ""}"><span>Optimal (min-cost flow)</span><b>${totalsLine(opt)}</b></div>
      <div class="dp-compare-row ${plan.strategy === "greedy" ? "chosen" : ""}"><span>Greedy (nearest first)</span><b>${totalsLine(gr)}</b></div>
      <div class="dp-verdict">${verdict}</div>
      <div class="dp-meta">Searched ${fmt(plan.nodesExpanded)} nodes in ${plan.computeMs} ms</div>
    </div>`;

  list.innerHTML = plan.incidents.map(inc => {
    const rows = inc.assignments.map(a => `
      <div class="dp-unit" data-row="${esc(inc.id)}|${a.service}|${esc(a.stationId)}">
        <span class="dp-dot" style="background:${SERVICE[a.service].color}"></span>
        <span class="dp-unit-name">${SERVICE[a.service].icon} ${esc(a.stationName)}${a.units > 1 ? ` ×${a.units}` : ""}</span>
        <span class="dp-unit-eta">${a.etaMin.toFixed(1)} min · ${a.distanceKm} km</span>
      </div>`).join("");
    const missing = Object.entries(inc.missing).map(([svc, n]) =>
      `<div class="dp-missing">⚠ ${n} ${SERVICE[svc].label.toLowerCase()}${n > 1 ? "s" : ""} missing — no free unit can reach it</div>`).join("");
    return `
      <div class="dp-incident inc-border-${inc.severity}">
        <div class="dp-incident-head">
          <div>
            <div class="dp-incident-title">${INCIDENT_ICON[inc.type]} ${esc(inc.label)} · ${SEVERITY_LABEL[inc.severity]}</div>
            <div class="dp-incident-sub">${esc(inc.roadName)} · priority ${inc.priority} · needs ${needsText(inc.needs)}</div>
          </div>
          <button class="dp-resolve" data-resolve="${esc(inc.id)}" title="The incident is over: its units are free again">✓ Resolve</button>
        </div>
        ${rows}${missing}
        ${inc.firstArrivalMin != null ? `<div class="dp-incident-foot">First help ${inc.firstArrivalMin.toFixed(1)} min · everyone there after ${inc.allArrivedMin.toFixed(1)} min</div>` : ""}
      </div>`;
  }).join("");
}

// ==========================================
// MAP CLICKS IN EMERGENCY MODE
// ==========================================
export async function handleDispatchClick(lat, lng) {
  if (d.addStationService) {
    const service = d.addStationService;
    d.addStationService = null;
    refreshChooser();
    try {
      const st = await apiClient.addStation({ lat, lng, service });
      showToast(`${SERVICE[service].stationIcon || SERVICE[service].icon} Station added with ${st.units} units — click it to change`, "ok");
    } catch (err) {
      showToast(`❌ ${err.message}`, "error");
      return;
    }
    await loadStations();
    replan({ waves: false });
    return;
  }
  soundClick();
  d.incidents.push({ id: `inc${d.nextId++}`, lat, lng, type: d.type, severity: d.severity });
  replan();
}

function setMode(on) {
  state.emergencyMode = on;
  const btn = document.getElementById("btn-toggle-emergency");
  btn.classList.toggle("active-emergency", on);
  btn.textContent = on ? "🚨 Emergency Dispatch: ON" : "🚨 Emergency Dispatch";
  document.body.classList.toggle("emergency-mode", on);
  panel.classList.toggle("hidden", !on);
  const layers = [stationLayer, waveLayer, routeLayer, incidentLayer, unitLayer];
  if (on) {
    onEnterMode();   // clears the normal Start -> Destination route
    if (state.troubleMode) setTroubleMode(false, true);   // map clicks place incidents again
    layers.forEach(l => l.addTo(map));
    showToast("🚨 Emergency mode: choose what happened, then click the map", "info", 5000);
    // Plan again: an animation stopped by leaving the mode, or roads changed meanwhile
    if (d.incidents.length) replan({ waves: false });
  } else {
    d.token++;
    [waveLayer, unitLayer].forEach(l => l.clearLayers());
    setPhase("");
    layers.forEach(l => map.removeLayer(l));
    map.closePopup();
    map.getContainer().classList.remove("search-focus");
  }
}

export async function initDispatch({ onEnter } = {}) {
  if (onEnter) onEnterMode = onEnter;

  document.getElementById("btn-toggle-emergency").addEventListener("click", () => { soundClick(); setMode(!state.emergencyMode); });
  document.getElementById("dp-close").addEventListener("click", () => setMode(false));

  document.querySelectorAll(".dp-type").forEach(b => b.addEventListener("click", () => {
    d.type = b.dataset.type;
    d.addStationService = null;
    refreshChooser();
  }));
  document.querySelectorAll(".dp-sev").forEach(b => b.addEventListener("click", () => {
    d.severity = Number(b.dataset.sev);
    refreshChooser();
  }));
  document.getElementById("dp-strategy").addEventListener("change", (e) => {
    d.strategy = e.target.value;
    replan({ waves: false });
  });
  document.getElementById("dp-incidents").addEventListener("click", (e) => {
    const id = e.target.getAttribute("data-resolve");
    if (id) resolveIncident(id);
  });
  document.getElementById("dp-clear").addEventListener("click", () => {
    d.incidents = [];
    replan();
    showToast("All incidents cleared", "info");
  });
  document.getElementById("dp-replay").addEventListener("click", () => replan());
  document.getElementById("dp-add-station").addEventListener("change", (e) => {
    d.addStationService = e.target.value || null;
    e.target.value = "";
    refreshChooser();
  });
  document.getElementById("dp-reset-stations").addEventListener("click", async () => {
    try {
      d.stations = await apiClient.resetStations();
    } catch (err) {
      showToast(`❌ ${err.message}`, "error");
      return;
    }
    map.closePopup();   // an open popup may belong to a station that no longer exists
    showToast("Stations are back to the OpenStreetMap list with default units", "info");
    replan({ waves: false });
    drawStations();
  });

  // A blocked or jammed road changes who is nearest: plan again
  window.addEventListener("roads-changed", () => { if (state.emergencyMode && d.incidents.length) replan({ waves: false }); });

  // Far out, stations shrink to dots so hundreds of them do not hide the map
  const zoomClass = () => map.getContainer().classList.toggle("zoom-far", map.getZoom() < 14);
  map.on("zoomend", zoomClass);
  zoomClass();

  try {
    d.config = await apiClient.dispatchConfig();
  } catch (err) {
    return;   // backend offline: app.js already tells the user
  }
  refreshChooser();
  renderPanel();
  await loadStations();
}
