/**
 * EMERGENCY DISPATCH: fire stations, hospitals and police stations on the map; you place
 * incidents (fire / medical / accident / robbery) by clicking, and the backend decides which
 * station sends how many units to which incident.
 *
 * An incident's life:
 *   planned  - just placed. The plan is a preview (dashed routes); all planned incidents are
 *              planned together, so you can compare Greedy, Optimal and CSP.
 *   sent     - "🚨 Send units" was pressed. Its units are LOCKED to it: a later incident never
 *              takes them away. If some units were missing, it waits in the queue and gets the
 *              next free unit automatically (when an incident is resolved, a station gets more
 *              units, a station is added, or a blocked road opens again).
 *   resolved - "✓ Resolve": it is removed and its units are free again.
 *
 * What the map shows: the search wave, the routes (red = fire, green = ambulance,
 * blue = police; dashed = planned, solid = sent), and the sent units driving; their speed on
 * screen follows their real arrival time.
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { map, beamRenderer } from "./map.js";
import { showToast, soundClick, soundSuccess, soundWarn } from "./ui.js";
import { esc, fmt, toPairs } from "./utils.js";
import { setTroubleMode } from "./incidents.js";

const SERVICE = {
  fire: { icon: "🚒", color: "#ef4444", label: "Fire unit", needLabel: "Fire service", place: "Fire station" },
  ambulance: { icon: "🚑", color: "#10b981", label: "Ambulance", needLabel: "Ambulance", place: "Hospital", stationIcon: "🏥" },
  police: { icon: "🚓", color: "#3b82f6", label: "Police unit", needLabel: "Police", place: "Police station" }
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

const SCREEN_MS_PER_MIN = 1500;  // a unit 5 min away takes 7.5 s on screen
const DRIVE_MIN_MS = 3000;       // even a unit right next door is seen driving
const DRIVE_MAX_MS = 20000;

const d = {
  config: null,
  stations: [],
  // { id, lat, lng, type, severity, sent, units: [unit] }
  //   unit = { key, service, stationId, stationName, units, etaMin, distanceKm, route, arrived }
  incidents: [],
  plan: null,             // last answer of /api/dispatch/plan (only the open needs)
  planning: false,        // a plan request is on its way
  type: "fire",
  severity: 2,
  strategy: "optimal",
  needs: {},              // units per service the next incident asks for (starts as the rule table)
  addStationService: null,   // set while "Add station" waits for a map click
  nextId: 1,
  nextUnit: 1,
  token: 0                // a new plan / animation cancels the running one
};
const moving = new Map();   // unit key -> its drive animation (keeps running across new plans)
let onEnterMode = () => {};

const planOf = (id) => d.plan && d.plan.incidents.find(p => p.id === id);

// Units already sent (locked) and units in the current plan, per station
function stationLoad() {
  const busy = {}, planned = {};
  d.incidents.forEach(inc => {
    inc.units.forEach(u => { busy[u.stationId] = (busy[u.stationId] || 0) + u.units; });
    const p = !inc.sent && planOf(inc.id);
    if (p) p.assignments.forEach(a => { planned[a.stationId] = (planned[a.stationId] || 0) + a.units; });
  });
  return { busy, planned };
}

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
  const load = stationLoad();
  const busy = load.busy[st.id] || 0, planned = load.planned[st.id] || 0;
  const usage = [busy ? `${busy} out at incidents` : "", planned ? `${planned} in the plan` : ""].filter(Boolean).join(" · ");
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
    ${usage ? `<div class="st-popup-used">${usage}</div>` : ""}
    <button class="st-popup-remove" data-act="remove">Remove this station</button>`;
  box.addEventListener("click", async (e) => {
    const act = e.target.getAttribute("data-act");
    if (!act) return;
    // Units that are out at an incident stay there: the station cannot lose them
    if ((act === "remove" && busy > 0) || (act === "minus" && st.units - 1 < busy)) {
      showToast(`${busy} unit${busy > 1 ? "s" : ""} from here ${busy > 1 ? "are" : "is"} out at incidents — resolve those first`, "warn");
      return;
    }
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
  const load = stationLoad();
  d.stations.forEach(st => {
    const busy = load.busy[st.id] || 0, planned = load.planned[st.id] || 0;
    const used = busy + planned;
    const m = L.marker([st.lat, st.lng], { icon: stationIcon(st, used), zIndexOffset: used ? 600 : 0 });
    m.bindTooltip(`<b>${esc(st.name)}</b><br>${st.units} ${SERVICE[st.service].label.toLowerCase()}${st.units === 1 ? "" : "s"}` +
      (busy ? ` · ${busy} out` : "") + (planned ? ` · ${planned} planned` : ""), { direction: "top", offset: [0, -8] });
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

// The rule table's default: which services this kind of incident needs, and how many units
function ruleNeeds(type, severity) {
  const t = d.config && d.config.incidentTypes.find(x => x.key === type);
  const needs = {};
  if (t) {
    Object.entries(t.needs).forEach(([svc, bySeverity]) => {
      if (bySeverity[severity - 1] > 0) needs[svc] = bySeverity[severity - 1];
    });
  }
  return needs;
}

const sameNeeds = (a, b) => Object.keys(SERVICE).every(svc => (a[svc] || 0) === (b[svc] || 0));

// "Send to it": tick the services the new incident needs and choose how many units of each
function renderNeedsEditor() {
  const el = document.getElementById("dp-needs");
  if (!d.config) { el.innerHTML = ""; return; }
  const max = d.config.maxUnitsPerNeed || 10;
  const info = incidentInfo({ type: d.type, severity: d.severity });
  const isDefault = sameNeeds(d.needs, ruleNeeds(d.type, d.severity));
  const rows = Object.keys(SERVICE).map(svc => {
    const n = d.needs[svc] || 0;
    return `
      <div class="dp-need${n ? " on" : ""}">
        <label><input type="checkbox" data-need-toggle="${svc}" ${n ? "checked" : ""}> ${SERVICE[svc].icon} ${SERVICE[svc].needLabel}</label>
        <span class="st-stepper">
          <button data-need="${svc}" data-step="-1" title="One unit fewer" ${n ? "" : "disabled"}>−</button>
          <strong>${n}</strong>
          <button data-need="${svc}" data-step="1" title="One unit more" ${n >= max ? "disabled" : ""}>+</button>
        </span>
      </div>`;
  }).join("");
  el.innerHTML = `
    <div class="dp-needs-head">
      <span>Send to it</span>
      ${isDefault
        ? `<span class="dp-needs-note">default for ${esc(info.label)} (${SEVERITY_LABEL[d.severity]})</span>`
        : `<button class="dp-link" data-need-reset title="Back to the rule table">↺ default for ${esc(info.label)}</button>`}
    </div>
    ${rows}
    <div class="dp-needs-note">Priority ${info.priority} = weight × severity</div>`;
}

function refreshChooser() {
  document.querySelectorAll(".dp-type").forEach(b => b.classList.toggle("active", b.dataset.type === d.type));
  document.querySelectorAll(".dp-sev").forEach(b => b.classList.toggle("active", Number(b.dataset.sev) === d.severity));
  renderNeedsEditor();
  const hint = document.getElementById("dp-hint");
  hint.textContent = d.addStationService
    ? `Click the map where the new ${SERVICE[d.addStationService].place.toLowerCase()} stands`
    : "Then click the map where it happened";
  hint.classList.toggle("dp-hint-station", !!d.addStationService);
}

// A new type or severity starts again from the rule table
function chooseKind(type, severity) {
  d.type = type;
  d.severity = severity;
  d.needs = ruleNeeds(type, severity);
  refreshChooser();
}

function editNeeds(e) {
  const max = (d.config && d.config.maxUnitsPerNeed) || 10;
  const toggle = e.target.getAttribute("data-need-toggle");
  const svc = e.target.getAttribute("data-need");
  if (e.target.hasAttribute("data-need-reset")) {
    d.needs = ruleNeeds(d.type, d.severity);
  } else if (toggle) {
    // Ticking a service starts from its default count (or 1 if this kind normally does not need it)
    d.needs[toggle] = e.target.checked ? (ruleNeeds(d.type, d.severity)[toggle] || 1) : 0;
  } else if (svc) {
    d.needs[svc] = Math.max(0, Math.min(max, (d.needs[svc] || 0) + Number(e.target.getAttribute("data-step"))));
  } else {
    return;
  }
  renderNeedsEditor();
}

// Label, priority and needs of an incident (its own choice of services, else the rule table)
function incidentInfo(inc) {
  const t = d.config && d.config.incidentTypes.find(x => x.key === inc.type);
  return {
    label: t ? t.label : inc.type,
    priority: t ? t.weight * inc.severity : "?",
    needs: inc.needs || ruleNeeds(inc.type, inc.severity)
  };
}

// The units of an incident: the ones already sent, and (while it is only planned) the planned ones
function unitsOf(inc) {
  const p = !inc.sent && planOf(inc.id);
  return { sent: inc.units, planned: p ? p.assignments : [] };
}

function helpTimes(inc) {
  const { sent, planned } = unitsOf(inc);
  const etas = sent.concat(planned).map(u => u.etaMin);
  return etas.length ? { first: Math.min(...etas), last: Math.max(...etas) } : null;
}

const countMissing = (p) => Object.values(p.missing).reduce((a, b) => a + b, 0);

function waitingUnits() {
  return d.incidents.reduce((n, inc) => {
    const p = inc.sent && planOf(inc.id);
    return n + (p ? countMissing(p) : 0);
  }, 0);
}

function drawIncidents() {
  incidentLayer.clearLayers();
  d.incidents.forEach(inc => {
    const p = planOf(inc.id);
    const at = p ? [p.lat, p.lng] : [inc.lat, inc.lng];
    const m = L.marker(at, {
      icon: L.divIcon({
        html: `<div class="inc-marker inc-sev-${inc.severity}${inc.sent ? "" : " inc-planned"}">${INCIDENT_ICON[inc.type]}</div>`,
        className: "inc-wrap", iconSize: [36, 36], iconAnchor: [18, 18]
      }),
      zIndexOffset: 1200
    });
    const t = helpTimes(inc);
    m.bindTooltip(`<b>${esc(incidentInfo(inc).label)}</b> · ${SEVERITY_LABEL[inc.severity]}${inc.sent ? "" : " · planned"}` +
      (t ? `<br>First help in ${t.first.toFixed(1)} min` : ""),
      { direction: "top", offset: [0, -16] });
    incidentLayer.addLayer(m);
  });
}

function resolveIncident(id) {
  const inc = d.incidents.find(i => i.id === id);
  if (!inc) return;
  inc.units.forEach(stopDrive);
  d.incidents = d.incidents.filter(i => i !== inc);
  showToast(inc.sent ? "✓ Incident resolved — its units are free again" : "Planned incident removed", "ok");
  replan({ waves: false });   // waiting incidents can now get the freed units
}

// ==========================================
// LOCKED UNITS AND THE WAITING QUEUE
// ==========================================
function addUnit(inc, a) {
  inc.units.push({
    key: `u${d.nextUnit++}`, service: a.service, stationId: a.stationId, stationName: a.stationName,
    units: a.units, etaMin: a.etaMin, distanceKm: a.distanceKm, route: a.route, arrived: false
  });
}

// What the backend gets: each incident with its chosen services and the units locked to it
function requestIncidents() {
  return d.incidents.map(i => ({
    id: i.id, lat: i.lat, lng: i.lng, type: i.type, severity: i.severity, needs: i.needs,
    locked: i.units.map(u => ({ stationId: u.stationId, units: u.units }))
  }));
}

// The backend keeps a locked unit only while it still fits (its station may have been removed or
// given fewer units). Whatever it dropped is an open need again and is planned once more.
function keepLocked(plan) {
  d.incidents.forEach(inc => {
    const p = plan.incidents.find(x => x.id === inc.id);
    if (!p) return;
    const left = {};
    p.locked.forEach(k => { left[k.stationId] = (left[k.stationId] || 0) + k.units; });
    inc.units = inc.units.filter(u => {
      const take = Math.min(u.units, left[u.stationId] || 0);
      left[u.stationId] = (left[u.stationId] || 0) - take;
      if (!take) { stopDrive(u); return false; }
      u.units = take;
      return true;
    });
  });
}

// Waiting queue: an incident that was already sent takes the new units of a plan at once
function serveWaiting(plan) {
  let n = 0;
  d.incidents.forEach(inc => {
    const p = inc.sent && plan.incidents.find(x => x.id === inc.id);
    if (!p || !p.assignments.length) return;
    p.assignments.forEach(a => { addUnit(inc, a); n += a.units; });
    p.assignments = [];
  });
  return n;
}

// "🚨 Send units": every planned incident (or only `onlyId`) takes its planned units; from now on
// they are locked. The incidents that stay planned are planned again with the units still free.
function sendUnits(onlyId = null) {
  if (d.planning || !d.plan) return;
  let units = 0, count = 0;
  d.incidents.forEach(inc => {
    if (onlyId && inc.id !== onlyId) return;
    const p = !inc.sent && planOf(inc.id);
    if (!p) return;
    inc.sent = true;
    count++;
    p.assignments.forEach(a => { addUnit(inc, a); units += a.units; });
    p.assignments = [];
  });
  if (!count) return;
  soundClick();
  // Keep the units that now start driving in view (with their incidents)
  const scene = [];
  d.incidents.forEach(inc => inc.units.forEach(u => {
    if (!u.arrived && !moving.has(u.key) && u.route) scene.push([inc.lat, inc.lng], ...u.route);
  }));
  focusOn(scene);
  showToast(`🚨 ${units} unit${units === 1 ? "" : "s"} sent to ${count} incident${count === 1 ? "" : "s"} — ` +
    `they stay there until it is resolved`, "ok");
  startPendingDrives();
  replan({ waves: false });   // the next plan only has what is still missing
}

function updateSendButton() {
  const btn = document.getElementById("dp-send");
  const n = d.incidents.filter(i => !i.sent).length;
  btn.disabled = d.planning || !n;
  document.querySelectorAll(".dp-send-one").forEach(b => { b.disabled = d.planning; });
  btn.textContent = n ? `🚨 Send units to ${n} planned incident${n === 1 ? "" : "s"}` : "🚨 Send units";
}

// ==========================================
// THE PLAN: ask the backend, then show it
// ==========================================
let showing = false;   // the search / route animation is on screen and owns the phase text

function redraw() {
  drawIncidents();
  drawStations();
  renderPanel();
}

async function replan({ waves = true } = {}) {
  const token = ++d.token;
  showing = false;
  waveLayer.clearLayers();
  if (!d.incidents.length) {
    d.plan = null;
    d.planning = false;
    routeLayer.clearLayers();
    redraw();
    idlePhase();
    map.getContainer().classList.remove("search-focus");
    return;
  }
  d.planning = true;
  updateSendButton();
  let plan;
  try {
    plan = await apiClient.dispatchPlan(requestIncidents(), d.strategy, waves);
  } catch (err) {
    if (token === d.token) {
      d.planning = false;
      updateSendButton();
      showToast(`❌ ${err.message}`, "error");
      drawIncidents();   // still show where the incidents are; the next plan will include them
      setPhase(`⚠️ Could not plan: ${err.message}`);
    }
    return;
  }
  if (token !== d.token) return;
  d.planning = false;
  d.plan = plan;
  keepLocked(plan);
  const served = serveWaiting(plan);
  if (served) showToast(`⏳ → 🚨 ${served} free unit${served === 1 ? "" : "s"} sent to waiting incidents`, "ok");
  redraw();
  map.getContainer().classList.add("search-focus");

  // Routes already on the map are drawn at once; new ones (planned, or just sent) grow from the station
  const growing = drawRoutes(x => x.planned || (!x.u.arrived && !moving.has(x.u.key)));
  showing = true;
  if (waves) {
    await focusOn(sceneOf(plan));   // zoom in first, otherwise the wave is a dot on the city map
    if (token !== d.token) return;
    await animateWaves(plan, token);
  }
  if (token !== d.token) return;
  startPendingDrives();
  await revealRoutes(growing, token);
  if (token !== d.token) return;
  showing = false;
  if (waves && plan.totals.unitsMissing > 0) soundWarn();
  idlePhase();
}

// The map follows the action: the incidents, the roads the search touched and the routes found
function sceneOf(plan) {
  const pts = d.incidents.map(i => [i.lat, i.lng]);
  plan.incidents.forEach(p => (p.trace || []).forEach(t => pts.push([t[0][0], t[0][1]], [t[0][2], t[0][3]])));
  routeItems().forEach(x => pts.push(...x.u.route));
  return pts;
}

// Zoom / pan so that `pts` fill the part of the map the panel does not cover. Resolves when the
// map has stopped moving (or at once, when the scene is already well in view).
function focusOn(pts) {
  return new Promise(resolve => {
    if (!pts.length) return resolve();
    const bounds = L.latLngBounds(pts);
    const box = map.getContainer().getBoundingClientRect();
    const pr = panel.getBoundingClientRect();
    const panelLeft = !panel.classList.contains("hidden") && pr.width > 0 && pr.right < box.left + box.width / 2;
    const tl = L.point(panelLeft ? pr.right - box.left + 30 : 50, 70);
    const br = L.point(50, 50);
    const zoom = Math.min(16, map.getBoundsZoom(bounds, false, tl.add(br)));
    const visible = L.latLngBounds(
      map.containerPointToLatLng(tl),
      map.containerPointToLatLng(L.point(box.width, box.height).subtract(br)));
    if (visible.contains(bounds) && zoom - map.getZoom() < 1.5) return resolve();
    let done = false;
    const finish = () => { if (!done) { done = true; resolve(); } };
    map.once("moveend", finish);
    setTimeout(finish, 1500);
    map.fitBounds(bounds, { paddingTopLeft: tl, paddingBottomRight: br, maxZoom: 16, animate: true, duration: 0.8 });
  });
}

// 1. The search: a wave from every incident (or, when units are short, from every free station)
function animateWaves(plan, token) {
  return new Promise(resolve => {
    const waveSets = plan.incidents
      .map((inc, i) => ({ lines: (inc.trace || []).map(t => toPairs(t[0])), color: WAVE_COLORS[i % WAVE_COLORS.length] }))
      .concat((plan.stationTraces || []).map(st => ({ lines: st.trace.map(t => toPairs(t[0])), color: SERVICE[st.service].color })))
      .filter(w => w.lines.length);
    if (!waveSets.length) return resolve();
    setPhase(plan.stationTraces
      ? "🔎 Fewer free units than needed: the search also starts from every free station…"
      : "🔎 Searching outwards from each incident for the nearest free stations…");
    // Bigger searches get a little more time, so the wave can be followed by eye
    const biggest = Math.max(...waveSets.map(w => w.lines.length));
    const durationMs = Math.min(4500, Math.max(2500, biggest * 3));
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
            color: w.color, weight: 3.5, opacity: 0.75, lineCap: "round"
          }));
          drawn[k] = upTo;
        }
      });
      if (p < 1) requestAnimationFrame(frame); else setTimeout(resolve, 150);
    };
    requestAnimationFrame(frame);
  });
}

// 2. The routes: solid = sent, dashed = planned
function routeItems() {
  const items = [];
  d.incidents.forEach(inc => {
    const { sent, planned } = unitsOf(inc);
    sent.forEach(u => items.push({ inc, u, planned: false }));
    planned.forEach(u => items.push({ inc, u, planned: true }));
  });
  return items.filter(x => x.u.route && x.u.route.length > 1);
}

function drawRoutes(grows) {
  routeLayer.clearLayers();
  const growing = [];
  routeItems().forEach(x => {
    const { inc, u, planned } = x;
    const style = { lineCap: "round", lineJoin: "round" };
    const casing = L.polyline([], { ...style, color: "#ffffff", weight: 8, opacity: planned ? 0.6 : 0.9, interactive: false });
    const line = L.polyline([], {
      ...style, color: SERVICE[u.service].color, weight: 4.5, opacity: planned ? 0.85 : 1, dashArray: planned ? "8 9" : null
    });
    line.bindTooltip(`${SERVICE[u.service].icon} <b>${esc(u.stationName)}</b>${u.units > 1 ? ` ×${u.units}` : ""}` +
      `${planned ? " · planned" : ""}<br>→ ${esc(incidentInfo(inc).label)} · ${u.etaMin.toFixed(1)} min · ${u.distanceKm} km`,
      { sticky: true });
    routeLayer.addLayer(casing);
    routeLayer.addLayer(line);
    if (grows(x)) growing.push({ casing, line, route: u.route });
    else { casing.setLatLngs(u.route); line.setLatLngs(u.route); }
  });
  return growing;
}

function revealRoutes(growing, token) {
  return new Promise(resolve => {
    if (!growing.length) return resolve();
    setPhase("🛣️ Routes of the units");
    const durationMs = 900;
    const t0 = performance.now();
    const frame = (now) => {
      if (token !== d.token) return resolve();
      const p = Math.min(1, (now - t0) / durationMs);
      growing.forEach(({ casing, line, route }) => {
        const part = route.slice(0, Math.max(2, Math.ceil(p * route.length)));
        casing.setLatLngs(part);
        line.setLatLngs(part);
      });
      if (p < 1) requestAnimationFrame(frame); else resolve();
    };
    requestAnimationFrame(frame);
  });
}

// 3. The sent units drive. Screen time is proportional to the real arrival time, so the order is
//    real. Each unit keeps driving when a new plan comes (new incidents do not stop it).
let driving = false;

function startDrive(u) {
  const pts = u.route || [];
  if (pts.length <= 1) { u.arrived = true; return; }   // the station stands at the incident
  const cum = [0];
  for (let i = 1; i < pts.length; i++) {
    cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  }
  const marker = L.marker(pts[0], {
    icon: L.divIcon({
      html: `<div class="unit-marker unit-${u.service}">${SERVICE[u.service].icon}${u.units > 1 ? `<sup>×${u.units}</sup>` : ""}</div>`,
      className: "unit-wrap", iconSize: [30, 30], iconAnchor: [15, 15]
    }),
    zIndexOffset: 2000, interactive: false
  });
  unitLayer.addLayer(marker);
  const ms = Math.min(DRIVE_MAX_MS, Math.max(DRIVE_MIN_MS, u.etaMin * SCREEN_MS_PER_MIN));
  moving.set(u.key, { u, pts, cum, marker, t0: performance.now(), ms, seg: 0 });
  if (!driving) { driving = true; requestAnimationFrame(driveFrame); }
}

function startPendingDrives() {
  d.incidents.forEach(inc => inc.units.forEach(u => { if (!u.arrived && !moving.has(u.key)) startDrive(u); }));
  renderPanel();
  idlePhase();
}

function stopDrive(u) {
  const m = moving.get(u.key);
  if (!m) return;
  unitLayer.removeLayer(m.marker);
  moving.delete(u.key);
}

// Leaving the mode: every unit on its way is simply there
function finishDrives() {
  moving.forEach(m => unitLayer.removeLayer(m.marker));
  moving.clear();
  d.incidents.forEach(inc => inc.units.forEach(u => { u.arrived = true; }));
}

function driveFrame(now) {
  let arrived = false;
  moving.forEach((m, key) => {
    const p = Math.max(0, Math.min(1, (now - m.t0) / m.ms));
    const dist = p * m.cum[m.cum.length - 1];
    while (m.seg < m.cum.length - 2 && m.cum[m.seg + 1] < dist) m.seg++;
    const len = m.cum[m.seg + 1] - m.cum[m.seg];
    const f = len > 0 ? (dist - m.cum[m.seg]) / len : 1;
    const a = m.pts[m.seg], b = m.pts[m.seg + 1];
    m.marker.setLatLng([a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])]);
    if (p >= 1) {
      m.u.arrived = true;
      unitLayer.removeLayer(m.marker);
      moving.delete(key);
      arrived = true;
    }
  });
  if (arrived) renderPanel();
  if (moving.size) {
    if (!showing) drivePhase(now);
    requestAnimationFrame(driveFrame);
  } else {
    driving = false;
    if (arrived) { soundSuccess(); idlePhase(); }
  }
}

// ==========================================
// THE PANEL
// ==========================================
function setPhase(text) {
  const el = document.getElementById("dp-phase");
  el.textContent = text;
  el.classList.toggle("hidden", !text);
}

// While units drive: a live countdown in real (simulated) minutes to the next arrival
function drivePhase(now) {
  let next = Infinity, n = 0;
  moving.forEach(m => {
    const p = Math.max(0, Math.min(1, (now - m.t0) / m.ms));
    next = Math.min(next, m.u.etaMin * (1 - p));
    n += m.u.units;
  });
  setPhase(`🚨 ${n} unit${n === 1 ? "" : "s"} on the way · next arrives in ${next.toFixed(1)} min ` +
    `(simulated time)`);
}

// What is going on, when no animation is talking
function idlePhase() {
  if (showing) return;
  const waiting = waitingUnits();
  if (moving.size) drivePhase(performance.now());
  else if (d.incidents.some(i => !i.sent)) setPhase("📝 Dashed routes are only a plan — press 🚨 Send units to send them");
  else if (waiting) setPhase(`⏳ ${waiting} unit${waiting === 1 ? "" : "s"} waiting — sent automatically as soon as one is free`);
  else if (d.incidents.length) setPhase("✅ Every unit that was sent has arrived");
  else setPhase("");
}

function totalsLine(t) {
  return `${t.weightedMin.toFixed(1)} · avg ${t.averageEtaMin.toFixed(1)} min` +
    (t.unitsMissing ? ` · ${t.unitsMissing} missing` : "");
}

// The CSP solvers (all solve the same assignment problem) - key, name in the panel, what it uses
const CSP_ROWS = [
  ["csp_plain", "Plain backtracking", "Baseline: fixed variable order, no heuristics, no inference, no bound"],
  ["csp", "Backtracking + FC", "MRV + degree heuristic + LCV + forward checking + branch & bound"],
  ["csp_mac", "Backtracking + MAC", "MRV + degree heuristic + LCV + MAC (AC-3 after every assignment) + branch & bound"],
  ["min_conflicts", "Min-conflicts", "Local search: repair conflicts, random walk, random restarts"],
];

function sameTotals(a, b) {
  return Math.abs(a.missingPriority - b.missingPriority) < 1e-9 && Math.abs(a.weightedMin - b.weightedMin) <= 0.05;
}

// What one CSP solver did: values tried, cuts, removals, and whether it matched min-cost flow
function cspWork(key, st, total, opt) {
  if (!st || !st.variables) return "";
  const same = sameTotals(total, opt);
  let work;
  if (key === "min_conflicts") {
    work = `${fmt(st.steps)} moves · ${fmt(st.restarts)} restarts · ${fmt(st.solutions)} valid plans found`;
  } else {
    const parts = [`${fmt(st.nodes)} values tried`];
    if (key === "csp_plain") parts.push(`${fmt(st.rejected)} rejected by a constraint check`);
    else {
      parts.push(`${fmt(st.boundPrunes)} bound cuts`);
      parts.push(key === "csp_mac" ? `${fmt(st.removals)} values removed by AC-3 (${fmt(st.arcRevisions)} arc revisions)`
        : `${fmt(st.removals)} values removed by forward checking`);
      parts.push(`${fmt(st.wipeouts)} dead ends`);
      if (st.degreeTieBreaks) parts.push(`degree heuristic broke ${fmt(st.degreeTieBreaks)} MRV ties`);
    }
    work = parts.join(" · ");
  }
  const result = key === "min_conflicts"
    ? (same ? `<span class="dp-better">found the optimum (no proof: local search)</span>`
      : `<span class="dp-worse">worse than min-cost flow — local search can get stuck</span>`)
    : !st.complete ? `<span class="dp-worse">stopped at its limit — the search space is exponential, min-cost flow is not</span>`
      : same ? `<span class="dp-better">proved the same optimum as min-cost flow</span>`
        : `<span class="dp-worse">differs from min-cost flow</span>`;
  return `<div class="dp-meta">${work} · ${st.ms} ms — ${result}</div>`;
}

function compareBox(plan) {
  const opt = plan.comparison.optimal, gr = plan.comparison.greedy;
  const short = Object.values(plan.searchedFrom || {}).includes("stations");
  const meta = `Searched ${fmt(plan.nodesExpanded)} nodes in ${plan.computeMs} ms` +
    (short ? " · units were short, so the search also started from the free stations" : "");
  if (opt.unitsSent + opt.unitsMissing === 0) {
    return `<div class="dp-compare"><div class="dp-meta">Nothing left to decide: every incident has all its units.</div></div>`;
  }
  if (opt.unitsSent === 0) {
    return `<div class="dp-compare"><div class="dp-meta">No free unit can cover the open needs right now, ` +
      `so they wait in the queue (highest priority first). ${meta}</div></div>`;
  }
  let verdict;
  if (opt.missingPriority < gr.missingPriority - 1e-9) {
    verdict = `<span class="dp-better">Optimal covers more urgent needs than Greedy</span>`;
  } else if (gr.weightedMin - opt.weightedMin > 0.05) {
    const pct = (gr.weightedMin - opt.weightedMin) / gr.weightedMin * 100;
    verdict = `<span class="dp-better">Optimal is ${pct.toFixed(1)}% better than Greedy</span>`;
  } else {
    verdict = `<span class="dp-same">Here both strategies give the same plan</span>`;
  }
  return `
    <div class="dp-compare">
      <div class="dp-compare-head">Units decided now (sent units stay put) — priority × arrival minutes, lower is better</div>
      <div class="dp-compare-row ${plan.strategy === "optimal" ? "chosen" : ""}"><span>Optimal (min-cost flow)</span><b>${totalsLine(opt)}</b></div>
      <div class="dp-compare-row ${plan.strategy === "greedy" ? "chosen" : ""}"><span>Greedy (nearest first)</span><b>${totalsLine(gr)}</b></div>
      <div class="dp-verdict">${verdict}</div>
      <div class="dp-compare-head dp-csp-head">CSP solvers — ${fmt((plan.csp.csp || {}).variables || 0)} unit variables, domain = stations + “nobody”</div>
      ${CSP_ROWS.map(([key, name, uses]) => `
      <div class="dp-compare-row ${plan.strategy === key ? "chosen" : ""}" title="${uses}"><span>${name}</span><b>${totalsLine(plan.comparison[key])}</b></div>
      ${cspWork(key, plan.csp[key], plan.comparison[key], opt)}`).join("")}
      <div class="dp-meta">${meta}</div>
    </div>`;
}

function incidentCard(inc) {
  const info = incidentInfo(inc);
  const p = planOf(inc.id);
  const { sent, planned } = unitsOf(inc);
  const missing = p ? Object.entries(p.missing) : [];
  let status;
  if (!inc.sent) status = `<span class="dp-status dp-status-planned">📝 Planned</span>`;
  else if (missing.length) status = `<span class="dp-status dp-status-waiting">⏳ Waiting</span>`;
  else if (sent.some(u => !u.arrived)) status = `<span class="dp-status dp-status-moving">🚨 On the way</span>`;
  else status = `<span class="dp-status dp-status-done">✅ On scene</span>`;

  const row = (u, isPlanned) => `
    <div class="dp-unit${u.arrived ? " arrived" : ""}${isPlanned ? " dp-unit-planned" : ""}">
      <span class="dp-dot" style="background:${SERVICE[u.service].color}"></span>
      <span class="dp-unit-name">${SERVICE[u.service].icon} ${esc(u.stationName)}${u.units > 1 ? ` ×${u.units}` : ""}</span>
      <span class="dp-unit-eta">${u.etaMin.toFixed(1)} min · ${u.distanceKm} km</span>
    </div>`;
  const rows = sent.map(u => row(u, false)).join("") + planned.map(u => row(u, true)).join("");
  const missingRows = missing.map(([svc, n]) => {
    const what = `${n} ${SERVICE[svc].label.toLowerCase()}${n > 1 ? "s" : ""}`;
    return inc.sent
      ? `<div class="dp-missing dp-waiting">⏳ ${what} waiting — sent automatically when one is free</div>`
      : `<div class="dp-missing">⚠ ${what} missing — no free unit can reach it now</div>`;
  }).join("");
  const t = helpTimes(inc);
  return `
    <div class="dp-incident inc-border-${inc.severity}${inc.sent ? "" : " dp-incident-planned"}">
      <div class="dp-incident-head">
        <div>
          <div class="dp-incident-title">${INCIDENT_ICON[inc.type]} ${esc(info.label)} · ${SEVERITY_LABEL[inc.severity]} ${status}</div>
          <div class="dp-incident-sub">${esc(p ? p.roadName : "…")} · priority ${info.priority} · needs ${needsText(info.needs)}</div>
        </div>
        <div class="dp-card-actions">
          ${inc.sent ? "" : `<button class="dp-send-one" data-send="${esc(inc.id)}" title="Send only this incident's units now"
            ${d.planning ? "disabled" : ""}>🚨 Send</button>`}
          <button class="dp-resolve" data-resolve="${esc(inc.id)}"
            title="${inc.sent ? "The incident is over: its units are free again" : "Remove this planned incident"}">${inc.sent ? "✓ Resolve" : "✕ Remove"}</button>
        </div>
      </div>
      ${rows}${missingRows}
      ${t ? `<div class="dp-incident-foot">First help ${t.first.toFixed(1)} min · everyone there after ${t.last.toFixed(1)} min</div>` : ""}
    </div>`;
}

function renderPanel() {
  const summary = document.getElementById("dp-summary");
  const list = document.getElementById("dp-incidents");
  updateSendButton();
  if (!d.incidents.length) {
    summary.innerHTML = "";
    list.innerHTML = `<div class="dp-empty">No active incident. Choose what happened above and click the map.<br>` +
      `Place two or three close together, compare Greedy, Optimal and CSP, then press 🚨 Send units.</div>`;
    return;
  }
  let out = 0, planned = 0, slowest = 0;
  d.incidents.forEach(inc => {
    const u = unitsOf(inc);
    u.sent.forEach(x => { out += x.units; slowest = Math.max(slowest, x.etaMin); });
    u.planned.forEach(x => { planned += x.units; slowest = Math.max(slowest, x.etaMin); });
  });
  const missing = d.plan ? d.plan.incidents.reduce((n, p) => n + countMissing(p), 0) : 0;
  summary.innerHTML = `
    <div class="dp-kpis">
      <div class="dp-kpi"><b>${out}</b><span>units out</span></div>
      <div class="dp-kpi"><b>${planned}</b><span>planned</span></div>
      <div class="dp-kpi ${missing ? "dp-kpi-bad" : ""}"><b>${missing}</b><span>missing</span></div>
      <div class="dp-kpi"><b>${slowest.toFixed(1)}</b><span>slowest min</span></div>
    </div>
    ${d.plan ? compareBox(d.plan) : ""}`;
  list.innerHTML = d.incidents.map(incidentCard).join("");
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
  // The services ticked in "Send to it" (e.g. only an ambulance, or a robbery with a fire unit too)
  const needs = {};
  Object.entries(d.needs).forEach(([svc, n]) => { if (n > 0) needs[svc] = n; });
  if (!Object.keys(needs).length) {
    showToast("Tick at least one service to send (fire service, ambulance or police)", "warn");
    soundWarn();
    return;
  }
  soundClick();
  d.incidents.push({ id: `inc${d.nextId++}`, lat, lng, type: d.type, severity: d.severity, needs, sent: false, units: [] });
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
    d.planning = false;
    showing = false;
    finishDrives();
    waveLayer.clearLayers();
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
    d.addStationService = null;
    chooseKind(b.dataset.type, d.severity);
  }));
  document.querySelectorAll(".dp-sev").forEach(b => b.addEventListener("click", () => chooseKind(d.type, Number(b.dataset.sev))));
  const needsEl = document.getElementById("dp-needs");
  needsEl.addEventListener("click", (e) => { if (!e.target.hasAttribute("data-need-toggle")) editNeeds(e); });
  needsEl.addEventListener("change", (e) => { if (e.target.hasAttribute("data-need-toggle")) editNeeds(e); });
  document.getElementById("dp-strategy").addEventListener("change", (e) => {
    d.strategy = e.target.value;
    replan({ waves: false });
  });
  document.getElementById("dp-incidents").addEventListener("click", (e) => {
    const id = e.target.getAttribute("data-resolve");
    if (id) resolveIncident(id);
    const sendId = e.target.getAttribute("data-send");
    if (sendId) sendUnits(sendId);
  });
  document.getElementById("dp-send").addEventListener("click", () => sendUnits());
  document.getElementById("dp-clear").addEventListener("click", () => {
    d.incidents.forEach(inc => inc.units.forEach(stopDrive));
    d.incidents = [];
    replan();
    showToast("All incidents cleared", "info");
  });
  // Replay: the search of the open needs again, and every sent unit's trip again (nothing is re-planned)
  document.getElementById("dp-replay").addEventListener("click", () => {
    d.incidents.forEach(inc => inc.units.forEach(u => { stopDrive(u); u.arrived = false; }));
    replan();
  });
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
  chooseKind(d.type, d.severity);   // "Send to it" starts with the rule table's default
  renderPanel();
  await loadStations();
}
