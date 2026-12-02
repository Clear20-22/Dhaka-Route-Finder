/**
 * API CLIENT FOR THE PYTHON FASTAPI BACKEND
 * The road graph (~40k OpenStreetMap intersections) and all 7 search algorithms
 * live in the backend; the browser only sends clicks and draws the results.
 */

export class BackendApiClient {
  constructor(baseUrl = "") {
    this.baseUrl = baseUrl;
    this.isBackendOnline = false;
  }

  async _request(method, path, body) {
    let res;
    try {
      res = await fetch(`${this.baseUrl}${path}`, {
        method,
        headers: body ? { "Content-Type": "application/json" } : undefined,
        body: body ? JSON.stringify(body) : undefined
      });
    } catch (e) {
      this.isBackendOnline = false;
      throw new Error("Python backend is not reachable. Start it with: python3 run.py");
    }
    let data = null;
    try {
      data = await res.json();
    } catch (e) {
      data = null;
    }
    if (!res.ok) {
      const detail = data && data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : `HTTP ${res.status}`;
      throw new Error(detail);
    }
    this.isBackendOnline = true;
    return data;
  }

  // Size and source of the road graph (also the health check)
  async graphInfo() {
    try {
      return await this._request("GET", "/api/graph/info");
    } catch (e) {
      return null;
    }
  }

  // Nearest road to a clicked point: { lat, lng, edgeId, distanceM, edge }
  snap(lat, lng) {
    return this._request("POST", "/api/snap", { lat, lng });
  }

  route(startPoint, targetPoint, algorithm, costMode = "balanced", vehicleType = "car") {
    return this._request("POST", "/api/route", { startPoint, targetPoint, algorithm, costMode, vehicleType });
  }

  async benchmark(startPoint, targetPoint, costMode = "balanced", vehicleType = "car") {
    const data = await this._request("POST", "/api/benchmark", { startPoint, targetPoint, costMode, vehicleType });
    return data.results;
  }

  // changes: any of jamMultiplier, isWaterlogged, isProtestBlocked, isConstruction, crimeRisk, isClosed, baseSpeed
  updateEdge(edgeId, changes, extentM = 0, bothDirections = true) {
    return this._request("POST", "/api/edge/update", { edgeId, extentM, bothDirections, ...changes });
  }

  async troubledEdges() {
    const data = await this._request("GET", "/api/edges/troubled");
    return data.edges;
  }

  resetRoads() {
    return this._request("POST", "/api/reset");
  }

  // ---------- Emergency dispatch ----------
  dispatchConfig() {
    return this._request("GET", "/api/dispatch/config");
  }

  async dispatchStations() {
    return (await this._request("GET", "/api/dispatch/stations")).stations;
  }

  // station: { lat, lng, service, name?, units? }
  addStation(station) {
    return this._request("POST", "/api/dispatch/stations", station);
  }

  setStationUnits(stationId, units) {
    return this._request("POST", `/api/dispatch/stations/${encodeURIComponent(stationId)}/units`, { units });
  }

  deleteStation(stationId) {
    return this._request("DELETE", `/api/dispatch/stations/${encodeURIComponent(stationId)}`);
  }

  async resetStations() {
    return (await this._request("POST", "/api/dispatch/stations/reset")).stations;
  }

  // incidents: [{ id, lat, lng, type, severity }], strategy: "optimal" | "greedy" | "csp_plain" | "csp" | "csp_mac" | "min_conflicts"
  dispatchPlan(incidents, strategy = "optimal", trace = true) {
    return this._request("POST", "/api/dispatch/plan", { incidents, strategy, trace });
  }

  // Graph nodes & edges inside the visible map area (for the "Road Graph" overlay)
  graphEdges(bounds, limit = 5000) {
    const q = new URLSearchParams({
      south: bounds.getSouth(), west: bounds.getWest(),
      north: bounds.getNorth(), east: bounds.getEast(), limit
    });
    return this._request("GET", `/api/graph/edges?${q.toString()}`);
  }

  // --- Lab 3: adversarial routing ---
  // req: { start, goal, algorithm, scenario, depth, rollouts, disruption, budget, seed }
  adversarialRun(req) {
    return this._request("POST", "/api/adversarial/run", req);
  }

  adversarialCompare(req) {
    return this._request("POST", "/api/adversarial/compare", req);
  }

  adversarialPruning(req) {
    return this._request("POST", "/api/adversarial/pruning", req);
  }

  adversarialAttributes(scenario, bounds) {
    const q = new URLSearchParams({
      scenario, south: bounds.getSouth(), west: bounds.getWest(), north: bounds.getNorth(), east: bounds.getEast()
    });
    return this._request("GET", `/api/adversarial/attributes?${q.toString()}`);
  }

  adversarialNearestHospital(lat, lng) {
    return this._request("GET", `/api/adversarial/nearest-hospital?${new URLSearchParams({ lat, lng }).toString()}`);
  }
}

// The one API client every module imports
export const apiClient = new BackendApiClient();
