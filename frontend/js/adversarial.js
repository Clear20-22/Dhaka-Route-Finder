/**
 * LAB 3 — ADVERSARIAL ROUTING MODE
 * The ambulance (Emergency Coordinator, MAX) drives Start -> Destination while a Disruption Agent
 * (MIN) jams, floods or blocks the road ahead, or lies about a bad road. The backend decides every
 * move with Minimax, Alpha-Beta or MCTS (backend/algorithms.py) and sends back the whole episode;
 * this module replays it step by step on the map:
 *   faint blue dashes = the plan at step 0      orange dashes = the plan right now
 *   purple line       = the road really driven  ⛔ 🚗 🌊 ❓ = disruptions   yellow dot = re-route
 * Roads blocked / jammed in the normal Lab 2 map are part of the true world here too.
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { map, overlayRenderer } from "./map.js";
import { showToast, soundClick, soundSuccess, soundWarn } from "./ui.js";
import { esc, fmt } from "./utils.js";
import { setTroubleMode } from "./incidents.js";

const DISRUPTION = {
  block: { icon: "⛔", color: "#dc2626", label: "Road blocked" },
  congestion: { icon: "🚗", color: "#ea580c", label: "Congestion increased" },
  waterlogging: { icon: "🌊", color: "#0284c7", label: "Waterlogging increased" },
  false_info: { icon: "❓", color: "#c026d3", label: "False information (looks clear, is not)" }
};
const ALGO_LABEL = { minimax: "Minimax", alphabeta: "Alpha-Beta", mcts: "MCTS" };
const SCENARIO_LABEL = { normal: "Normal", heavy_traffic: "Heavy traffic", heavy_rain: "Heavy rain", false_info: "False info" };
const SCENARIO_SHORT = { normal: "Normal", heavy_traffic: "Traffic", heavy_rain: "Rain", false_info: "False info" };
const STEP_MS = 420;            // screen time of one move at "Normal" speed

const panel = document.getElementById("adversarial-panel");
const layers = {
  env: L.layerGroup(),          // congestion / waterlogging of the scenario
  plan0: L.layerGroup(),        // plan at step 0
  route: L.layerGroup(),        // travelled path + current plan
  events: L.layerGroup(),       // disruptions and re-route points
  car: L.layerGroup()           // the ambulance
};
const a = {
  episode: null,
  token: 0,                     // a new run / replay / leaving the mode stops the running animation
  busy: false,
  envOn: false
};
let callbacks = { onEnter: () => {}, setDestinationAt: async () => false };
const $ = (id) => document.getElementById(id);

// ==========================================
// MODE ON / OFF
// ==========================================
function setMode(on) {
  if (on === state.adversarialMode) return;
  state.adversarialMode = on;
  $("btn-toggle-adversarial").classList.toggle("active-adversarial", on);
  document.body.classList.toggle("adversarial-mode", on);
  panel.classList.toggle("hidden", !on);
  if (on) {
    if (state.emergencyMode) $("btn-toggle-emergency").click();   // one mode at a time
    if (state.troubleMode) setTroubleMode(false, true);
    callbacks.onEnter();                                          // removes the Lab 2 route drawing
    Object.values(layers).forEach(l => l.addTo(map));
    showToast("♟️ Adversarial mode: click Start, then Destination — the episode runs by itself", "info", 5000);
    refreshPoints();
    if (a.envOn) loadEnvironment();
  } else {
    a.token++;
    Object.values(layers).forEach(l => { l.clearLayers(); map.removeLayer(l); });
    a.episode = null;
    setStatus("");
    $("adv-live").innerHTML = "";
    $("adv-log").innerHTML = "";
  }
}

export function leaveAdversarial() { setMode(false); }

// Called by app.js when Start / Destination change in this mode
export function adversarialPointsChanged(runNow = false) {
  a.token++;
  ["plan0", "route", "events", "car"].forEach(k => layers[k].clearLayers());
  $("adv-live").innerHTML = "";
  $("adv-log").innerHTML = "";
  setStatus("");
  refreshPoints();
  if (runNow) runEpisode();
}

function refreshPoints() {
  const el = $("adv-points");
  if (state.start && state.dest) {
    el.innerHTML = `🟢 <b>${esc(state.start.roadName)}</b> → 🔴 <b>${esc(state.dest.roadName)}</b>`;
  } else if (state.start) {
    el.innerHTML = `🟢 <b>${esc(state.start.roadName)}</b> → now click the <b>Destination</b> (or use the nearest hospital)`;
  } else {
    el.innerHTML = "Click the map: <b>Start</b> (incident), then <b>Destination</b>.";
  }
  $("adv-run").disabled = a.busy || !(state.start && state.dest);
  $("adv-compare").disabled = a.busy || !(state.start && state.dest);
  $("adv-pruning").disabled = a.busy || !(state.start && state.dest);
  $("adv-hospital").disabled = a.busy || !state.start;
}

function setBusy(busy, text) {
  a.busy = busy;
  if (text !== undefined) setStatus(text);
  refreshPoints();
}

function setStatus(text) {
  const el = $("adv-status");
  el.textContent = text;
  el.classList.toggle("hidden", !text);
}

function request(extra = {}) {
  return {
    start: { lat: state.start.lat, lng: state.start.lng },
    goal: { lat: state.dest.lat, lng: state.dest.lng },
    algorithm: $("adv-algo").value,
    scenario: $("adv-scenario").value,
    depth: Number($("adv-depth").value),
    rollouts: Number($("adv-rollouts").value),
    disruption: $("adv-disruption").value,
    budget: Number($("adv-budget").value),
    seed: Math.max(0, Number($("adv-seed").value) || 0),
    ...extra
  };
}

function showSearchOptions() {
  const mcts = $("adv-algo").value === "mcts";
  $("adv-depth-wrap").classList.toggle("adv-dim", mcts);
  $("adv-rollouts-wrap").classList.toggle("adv-dim", !mcts);
}

// ==========================================
// ONE EPISODE: ask the backend, then replay it
// ==========================================
async function runEpisode() {
  if (!state.start || !state.dest || a.busy) return;
  const token = ++a.token;
  const req = request();
  setBusy(true, `🧠 ${ALGO_LABEL[req.algorithm]} is playing the whole trip against the Disruption Agent…`);
  let ep;
  try {
    ep = await apiClient.adversarialRun(req);
  } catch (err) {
    setBusy(false, "");
    showToast(`❌ ${err.message}`, "error");
    soundWarn();
    return;
  }
  setBusy(false);
  if (token !== a.token) return;
  a.episode = ep;
  $("adv-formula").textContent = `Edge cost = ${ep.summary.costFormula}; ∞ if blocked.`;
  play(token);
}

async function play(token) {
  const ep = a.episode;
  if (!ep) return;
  ["plan0", "route", "events", "car"].forEach(k => layers[k].clearLayers());
  $("adv-log").innerHTML = "";
  const speed = Number($("adv-speed").value);

  L.polyline(ep.initialPlan, { color: "#3b82f6", weight: 4, opacity: 0.45, dashArray: "3 8", interactive: false })
    .addTo(layers.plan0);
  const casing = L.polyline([], { color: "#ffffff", weight: 9, opacity: 0.9, lineCap: "round" }).addTo(layers.route);
  const driven = L.polyline([], { color: "#6d28d9", weight: 5.5, lineCap: "round", lineJoin: "round" }).addTo(layers.route);
  const plan = L.polyline([], { color: "#f97316", weight: 3.5, dashArray: "8 7", lineCap: "round" }).addTo(layers.route);
  const first = ep.frames[0];
  const car = L.marker([first.lat, first.lng], {
    icon: L.divIcon({ html: `<div class="adv-car">🚑</div>`, className: "adv-car-wrap", iconSize: [34, 34], iconAnchor: [17, 17] }),
    zIndexOffset: 3000, interactive: false
  }).addTo(layers.car);
  driven.setLatLngs([[first.lat, first.lng]]);
  casing.setLatLngs([[first.lat, first.lng]]);
  plan.setLatLngs(first.plan);
  map.fitBounds(L.latLngBounds(ep.initialPlan.concat([[first.lat, first.lng]])),
    { paddingTopLeft: [panel.offsetWidth + 40, 60], paddingBottomRight: [40, 40], maxZoom: 16 });
  log(`🚑 Start · plan cost ${ep.summary.optimal_cost.toFixed(2)} (undisturbed) · budget ${ep.settings.budget} disruptions`, "start");
  renderLive(first, ep);

  for (let i = 1; i < ep.frames.length; i++) {
    const f = ep.frames[i];
    setStatus(`Step ${f.step}: ${ALGO_LABEL[ep.summary.algorithm]} chose the next road`);
    await driveAlong(car, driven, casing, f.move, STEP_MS * speed, token);
    if (token !== a.token) return;
    plan.setLatLngs(f.plan);
    if (f.disruption) showDisruption(f);
    if (f.reroute) showReroute(f);
    renderLive(f, ep);
    if (f.disruption || f.reroute) await wait(STEP_MS * speed * 1.4);
    if (token !== a.token) return;
  }
  layers.route.removeLayer(plan);
  finish(ep);
}

// Move the ambulance along the real road curve of one step
function driveAlong(car, driven, casing, pts, ms, token) {
  return new Promise(resolve => {
    if (!pts || pts.length < 2) return resolve();
    const cum = [0];
    for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
    const total = cum[cum.length - 1] || 1;
    const base = driven.getLatLngs().map(p => [p.lat, p.lng]);
    const t0 = performance.now();
    const frame = (now) => {
      if (token !== a.token) return resolve();
      const p = Math.min(1, (now - t0) / ms);
      const dist = p * total;
      let k = 1;
      while (k < pts.length - 1 && cum[k] < dist) k++;
      const segLen = cum[k] - cum[k - 1] || 1;
      const f = Math.min(1, (dist - cum[k - 1]) / segLen);
      const here = [pts[k - 1][0] + f * (pts[k][0] - pts[k - 1][0]), pts[k - 1][1] + f * (pts[k][1] - pts[k - 1][1])];
      car.setLatLng(here);
      const line = base.concat(pts.slice(1, k), [here]);
      driven.setLatLngs(line);
      casing.setLatLngs(line);
      if (p < 1) requestAnimationFrame(frame); else resolve();
    };
    requestAnimationFrame(frame);
  });
}

const wait = (ms) => new Promise(r => setTimeout(r, ms));

function showDisruption(f) {
  const d = f.disruption;
  const s = DISRUPTION[d.type];
  L.polyline(d.coords, { color: s.color, weight: 9, opacity: 0.85, lineCap: "round",
    dashArray: d.type === "false_info" ? "2 9" : null }).addTo(layers.events)
    .bindTooltip(`${s.icon} <b>${s.label}</b><br>${esc(d.roadName)} · step ${f.step}`, { sticky: true });
  const mid = d.coords[Math.floor(d.coords.length / 2)];
  L.marker(mid, {
    icon: L.divIcon({ html: `<div class="adv-event" style="border-color:${s.color}">${s.icon}<span>${f.step}</span></div>`,
      className: "adv-event-wrap", iconSize: [34, 34], iconAnchor: [17, 17] }),
    zIndexOffset: 2500
  }).addTo(layers.events).bindTooltip(`${s.label} at step ${f.step}<br>${esc(d.roadName)}`);
  log(`${s.icon} Step ${f.step}: ${s.label} — ${esc(d.roadName)}`, d.type);
  soundWarn();
}

function showReroute(f) {
  L.circleMarker([f.lat, f.lng], { radius: 6, color: "#713f12", weight: 1.5, fillColor: "#facc15", fillOpacity: 1 })
    .addTo(layers.events).bindTooltip(`↻ Re-route at step ${f.step}<br>${esc(f.reroute.cause)}`);
  const why = f.reroute.cause === "revealed true state" ? "arrived at the junction and saw the truth (false info exposed)"
    : f.reroute.cause === "search look-ahead" ? "the search looked ahead and changed its mind"
    : f.reroute.cause.replace("disruption: ", "because of the ");
  log(`↻ Step ${f.step}: re-route — ${esc(why)}`, "reroute");
}

function log(html, kind) {
  const el = document.createElement("div");
  el.className = `adv-log-row adv-log-${kind}`;
  el.innerHTML = html;
  $("adv-log").prepend(el);
}

function renderLive(f, ep) {
  const s = f.search;
  const mcts = ep.summary.algorithm === "mcts";
  const searchLine = !s ? "" : mcts
    ? `${fmt(s.nodes)} states · tree ${fmt(s.treeSize)} nodes, depth ${s.treeDepth} · avg reward ${s.avgReward} · ${s.ms} ms`
    : `${fmt(s.nodes)} nodes visited${ep.summary.algorithm === "alphabeta" ? ` · ${fmt(s.pruned)} pruned` : ""} · depth ${s.depth} · value ${s.value} · ${s.ms} ms`;
  const reroutes = ep.frames.slice(0, ep.frames.indexOf(f) + 1).filter(x => x.reroute).length;
  $("adv-live").innerHTML = `
    <div class="dp-kpis">
      <div class="dp-kpi"><b>${f.step}</b><span>step</span></div>
      <div class="dp-kpi"><b>${f.cost.toFixed(2)}</b><span>true cost</span></div>
      <div class="dp-kpi ${f.budget === 0 ? "" : "dp-kpi-bad"}"><b>${f.budget}</b><span>disruptions left</span></div>
      <div class="dp-kpi"><b>${reroutes}</b><span>re-routes</span></div>
    </div>
    ${s ? `<div class="adv-search">🔍 Last decision: ${searchLine}</div>` : ""}`;
}

function finish(ep) {
  const s = ep.summary;
  const extra = s.optimal_cost > 0 ? ((s.path_cost / s.optimal_cost - 1) * 100).toFixed(1) : "0";
  const ok = s.status === "reached";
  setStatus(ok ? `✅ Reached the hospital in ${s.steps} moves` : `⚠️ Episode ended: ${s.status}`);
  log(ok ? `🏥 Arrived · TRUE cost ${s.path_cost.toFixed(2)} (+${extra}% over the undisturbed ${s.optimal_cost.toFixed(2)})`
    : `⚠️ ${esc(s.status)}`, "end");
  $("adv-live").insertAdjacentHTML("beforeend", `
    <div class="adv-summary">
      <b>${ALGO_LABEL[s.algorithm]} · ${SCENARIO_LABEL[s.scenario]}</b>
      <span>TRUE cost <b>${s.path_cost.toFixed(2)}</b> (optimum ${s.optimal_cost.toFixed(2)}) · ${s.length_km.toFixed(2)} km · ${s.steps} moves</span>
      <span>${s.disruptions} disruptions (${esc(s.disruption_types)}) · ${s.reroutes} re-routes</span>
      <span>Search: ${s.search_time_s.toFixed(2)} s in total · ${s.ms_per_decision} ms/decision · ${fmt(s.nodes_visited)} nodes${s.nodes_pruned ? ` · ${fmt(s.nodes_pruned)} pruned` : ""} · depth ${s.max_depth}</span>
    </div>`);
  if (ok) soundSuccess(); else soundWarn();
}

// ==========================================
// COMPARE ALL AND PRUNING TEST
// ==========================================
async function compareAll() {
  if (!state.start || !state.dest || a.busy) return;
  setBusy(true, "📊 Running 3 algorithms × 4 scenarios with the same seed… (a few seconds)");
  let data;
  try {
    data = await apiClient.adversarialCompare(request());
  } catch (err) {
    setBusy(false, "");
    showToast(`❌ ${err.message}`, "error");
    return;
  }
  setBusy(false, "");
  const best = {};
  data.rows.forEach(r => { best[r.scenario] = Math.min(best[r.scenario] ?? Infinity, r.path_cost); });
  const rows = data.rows.map(r => `
    <tr class="${r.path_cost === best[r.scenario] ? "adv-best" : ""}">
      <td>${SCENARIO_SHORT[r.scenario]}</td><td>${ALGO_LABEL[r.algorithm]}</td>
      <td>${r.path_cost.toFixed(2)}</td><td>${r.reroutes}</td>
      <td>${r.ms_per_decision}</td><td>${fmt(r.nodes_visited)}</td><td>${fmt(r.nodes_pruned)}</td>
    </tr>`).join("");
  $("adv-results").innerHTML = `
    <div class="section-title">📊 All algorithms × scenarios <span class="adv-note">depth ${data.depth}, ${data.rollouts} rollouts, seed ${data.seed}</span></div>
    <div class="adv-table-wrap"><table class="adv-table">
      <thead><tr><th>Scenario</th><th>Algo</th><th>Cost</th><th title="re-routes">↻</th><th>ms/dec</th><th>Nodes</th><th>Pruned</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    <p class="adv-note">Green = cheapest TRUE cost in that scenario. Minimax and Alpha-Beta always drive the same route; Alpha-Beta needs fewer nodes.</p>`;
  soundSuccess();
}

async function pruningTest() {
  if (!state.start || !state.dest || a.busy) return;
  setBusy(true, "✂️ Minimax vs Alpha-Beta at depths 2–6 on the start state…");
  let data;
  try {
    data = await apiClient.adversarialPruning(request({ depths: [2, 3, 4, 5, 6] }));
  } catch (err) {
    setBusy(false, "");
    showToast(`❌ ${err.message}`, "error");
    return;
  }
  setBusy(false, "");
  const rows = data.rows.map(r => `
    <tr><td>${r.depth}</td><td>${fmt(r.minimax_visited)}</td><td>${fmt(r.alphabeta_visited)}</td><td>${fmt(r.alphabeta_pruned)}</td>
      <td>−${Math.round((1 - r.alphabeta_visited / r.minimax_visited) * 100)}%</td><td>${fmt(r.random_order_visited)}</td>
      <td>${r.same_value_and_action ? "✓" : "✗"}</td></tr>`).join("");
  $("adv-results").innerHTML = `
    <div class="section-title">✂️ Pruning test <span class="adv-note">${SCENARIO_LABEL[$("adv-scenario").value]}</span></div>
    <div class="adv-table-wrap"><table class="adv-table">
      <thead><tr><th>Depth</th><th>Minimax nodes</th><th>Alpha-Beta nodes</th><th>Pruned</th><th>Saved</th><th>Random order</th><th>Same?</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    <p class="adv-note">${data.allEqual ? "✓ Alpha-Beta returned exactly Minimax's value and move at every depth." : "✗ Mismatch!"}
      "Random order" = Alpha-Beta with shuffled moves: same answer, more nodes — move ordering makes pruning strong.</p>`;
  soundSuccess();
}

// ==========================================
// SCENARIO LAYER: congestion and waterlogging of the visible roads
// ==========================================
let envTimer = null;
async function loadEnvironment() {
  layers.env.clearLayers();
  if (!a.envOn || !state.adversarialMode) return;
  if (map.getZoom() < 14) {
    setStatus("🔎 Zoom in (level 14+) to see congestion and waterlogging");
    return;
  }
  const b = map.getBounds();
  let data;
  try {
    data = await apiClient.adversarialAttributes($("adv-scenario").value, b);
  } catch (err) {
    showToast(`❌ ${err.message}`, "error");
    return;
  }
  layers.env.clearLayers();
  data.roads.forEach(([coords, c, w, , blocked]) => {
    if (w >= 0.5) L.polyline(coords, { renderer: overlayRenderer, color: "#2563eb", weight: 9, opacity: 0.18 + 0.25 * w, interactive: false }).addTo(layers.env);
    L.polyline(coords, { renderer: overlayRenderer, color: blocked ? "#111827" : congestionColor(c), weight: 3, opacity: 0.8, interactive: false }).addTo(layers.env);
  });
}

function congestionColor(c) {
  const stops = [[0, [22, 163, 74]], [0.5, [250, 204, 21]], [1, [220, 38, 38]]];
  for (let i = 1; i < stops.length; i++) {
    if (c <= stops[i][0]) {
      const [x0, c0] = stops[i - 1], [x1, c1] = stops[i];
      const t = (c - x0) / (x1 - x0);
      return `rgb(${c0.map((v, k) => Math.round(v + t * (c1[k] - v))).join(",")})`;
    }
  }
  return "rgb(220,38,38)";
}

// ==========================================
// INIT
// ==========================================
export function initAdversarial({ onEnter, setDestinationAt } = {}) {
  if (onEnter) callbacks.onEnter = onEnter;
  if (setDestinationAt) callbacks.setDestinationAt = setDestinationAt;
  $("btn-toggle-adversarial").addEventListener("click", () => { soundClick(); setMode(!state.adversarialMode); });
  $("adv-close").addEventListener("click", () => setMode(false));
  $("adv-run").addEventListener("click", () => { soundClick(); runEpisode(); });
  $("adv-replay").addEventListener("click", () => {
    if (!a.episode) return showToast("Run an episode first", "warn");
    soundClick();
    play(++a.token);
  });
  $("adv-compare").addEventListener("click", () => { soundClick(); compareAll(); });
  $("adv-pruning").addEventListener("click", () => { soundClick(); pruningTest(); });
  $("adv-algo").addEventListener("change", showSearchOptions);
  $("adv-scenario").addEventListener("change", () => { if (a.envOn) loadEnvironment(); });
  $("adv-env").addEventListener("change", (e) => {
    a.envOn = e.target.checked;
    $("adv-env-legend").classList.toggle("hidden", !a.envOn);
    if (a.envOn) loadEnvironment(); else { layers.env.clearLayers(); setStatus(""); }
  });
  map.on("moveend", () => {
    if (!a.envOn || !state.adversarialMode) return;
    clearTimeout(envTimer);
    envTimer = setTimeout(loadEnvironment, 250);
  });
  $("adv-hospital").addEventListener("click", async () => {
    if (!state.start) return;
    soundClick();
    try {
      const h = await apiClient.adversarialNearestHospital(state.start.lat, state.start.lng);
      showToast(`🏥 Nearest hospital: ${h.name}`, "ok");
      await callbacks.setDestinationAt(h.lat, h.lng);
    } catch (err) {
      showToast(`❌ ${err.message}`, "error");
    }
  });
  // Roads blocked / jammed in the map change the true world: the last episode is out of date
  window.addEventListener("roads-changed", () => {
    if (state.adversarialMode && a.episode) setStatus("🚧 Roads changed — press ▶ Run episode to play again with them");
    if (a.envOn) loadEnvironment();
  });
  showSearchOptions();
  refreshPoints();
}
