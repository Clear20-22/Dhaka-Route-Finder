/**
 * ROAD GRAPH OVERLAY: shows the graph's nodes (intersections) and edges (roads)
 * in the visible map area, so you can see what the algorithms search over.
 */
import { state } from "./state.js";
import { apiClient } from "./api_client.js";
import { map, overlayRenderer, graphOverlayLayer } from "./map.js";
import { showToast } from "./ui.js";
import { fmt } from "./utils.js";

const GRAPH_MIN_ZOOM = 15;   // below this the view holds too many nodes to draw
let graphVisible = false;
let graphFetchTimer = null;
let graphRequestId = 0;

async function loadGraphOverlay() {
  if (!graphVisible) return;
  if (map.getZoom() < GRAPH_MIN_ZOOM) {
    graphOverlayLayer.clearLayers();
    showToast(`🕸️ Zoom in (level ${GRAPH_MIN_ZOOM}+) to see the graph's nodes and edges`, "info");
    return;
  }
  const reqId = ++graphRequestId;
  let data;
  try {
    data = await apiClient.graphEdges(map.getBounds().pad(0.15));
  } catch (err) {
    return;
  }
  if (reqId !== graphRequestId || !graphVisible) return;   // the map moved again meanwhile

  graphOverlayLayer.clearLayers();
  graphOverlayLayer.addLayer(L.polyline(data.edges.map(e => e.c), {
    renderer: overlayRenderer, color: "#7c3aed", weight: 2, opacity: 0.55, interactive: false
  }));
  data.nodes.forEach(([id, lat, lng]) => {
    graphOverlayLayer.addLayer(L.circleMarker([lat, lng], {
      renderer: overlayRenderer, radius: 3, color: "#4c1d95", weight: 1,
      fillColor: "#a78bfa", fillOpacity: 0.95, interactive: false
    }));
  });
  showToast(`🕸️ In view: ${fmt(data.nodes.length)} nodes, ${fmt(data.edges.length)} edges` +
    (state.graphInfo ? ` (whole graph: ${fmt(state.graphInfo.nodeCount)} nodes)` : "") +
    (data.truncated ? " — zoom in to see all" : ""), "info");
}

export function initGraphOverlay() {
  const btnToggleGraph = document.getElementById("btn-toggle-graph");

  map.on("moveend", () => {
    if (!graphVisible) return;
    clearTimeout(graphFetchTimer);
    graphFetchTimer = setTimeout(loadGraphOverlay, 250);
  });

  btnToggleGraph.addEventListener("click", () => {
    graphVisible = !graphVisible;
    btnToggleGraph.textContent = graphVisible ? "🕸️ Road Graph: ON" : "🕸️ Road Graph: OFF";
    btnToggleGraph.classList.toggle("active-50m", graphVisible);
    if (graphVisible) {
      graphOverlayLayer.addTo(map);
      loadGraphOverlay();
    } else {
      graphOverlayLayer.clearLayers();
      map.removeLayer(graphOverlayLayer);
    }
  });
}
