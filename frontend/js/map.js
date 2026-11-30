/**
 * LEAFLET MAP: the map itself, base tiles (Google / Satellite / OSM / Dark),
 * and the layers the other modules draw on.
 */

L.Icon.Default.imagePath = "vendor/leaflet/images/";

export const map = L.map("map", {
  center: [23.778, 90.399],
  zoom: 13,
  minZoom: 11,
  maxZoom: 19,
  zoomControl: false
});

L.control.zoom({ position: "bottomright" }).addTo(map);
map.attributionControl.addAttribution("Road graph &copy; OpenStreetMap contributors (ODbL)");

const tileLayers = {
  google_streets: L.tileLayer("https://{s}.google.com/vt/lyrs=m&x={x}&y={y}&z={z}", {
    maxZoom: 20, subdomains: ["mt0", "mt1", "mt2", "mt3"], attribution: "&copy; Google Maps"
  }),
  satellite: L.tileLayer("https://{s}.google.com/vt/lyrs=y&x={x}&y={y}&z={z}", {
    maxZoom: 20, subdomains: ["mt0", "mt1", "mt2", "mt3"], attribution: "&copy; Google Satellite"
  }),
  osm: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "&copy; OpenStreetMap contributors"
  }),
  dark: L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", {
    maxZoom: 19, subdomains: "abcd", attribution: "&copy; CARTO"
  })
};
tileLayers.google_streets.addTo(map);

// Leaflet needs a size refresh after the page layout settles (avoids grey tiles)
const triggerMapResize = () => map.invalidateSize();
setTimeout(triggerMapResize, 50);
setTimeout(triggerMapResize, 200);
setTimeout(triggerMapResize, 600);
window.addEventListener("resize", triggerMapResize);

// Canvas renderers: thousands of search lines would be too slow as SVG
// The search animation gets its own pane BELOW the route, markers and blocked roads
map.createPane("searchPane").style.zIndex = 350;
export const beamRenderer = L.canvas({ padding: 0.5, pane: "searchPane" });
export const overlayRenderer = L.canvas({ padding: 0.3 });

export const graphOverlayLayer = L.layerGroup();               // "Road Graph" nodes & edges
export const troubleDisplayLayer = L.layerGroup().addTo(map);  // blocked / jammed roads
export const searchBeamLayer = L.layerGroup().addTo(map);      // search animation

// Map style buttons in the "⋯" menu
export function initTileSwitcher() {
  document.querySelectorAll(".tile-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tile-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      const key = btn.getAttribute("data-tile");
      Object.values(tileLayers).forEach(layer => { if (map.hasLayer(layer)) map.removeLayer(layer); });
      if (tileLayers[key]) tileLayers[key].addTo(map);
      map.getContainer().dataset.tile = key;   // CSS: the dark style needs no extra dimming
      map.invalidateSize();
    });
  });
}
