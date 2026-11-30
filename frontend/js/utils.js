/**
 * SMALL HELPERS used by several modules.
 */

// Great-circle distance between two GPS points, in km (same formula as the Python backend)
export function haversineKm(lat1, lon1, lat2, lon2) {
  const R = 6371.0;
  const dLat = (lat2 - lat1) * Math.PI / 180;
  const dLon = (lon2 - lon1) * Math.PI / 180;
  const a = Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) * Math.sin(dLon / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

// Road names come from OpenStreetMap: escape them before putting them into HTML
export function esc(text) {
  return String(text == null ? "" : text)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

// 40831 -> "40,831"
export const fmt = (n) => Number(n).toLocaleString("en-US");

// [lat, lng, lat, lng, ...] from the backend -> [[lat, lng], ...] for Leaflet
export function toPairs(flat) {
  const pts = [];
  for (let i = 0; i < flat.length; i += 2) pts.push([flat[i], flat[i + 1]]);
  return pts;
}

// A snapped Start/Destination point in the form the backend expects
export const pointPayload = (p) => ({ lat: p.lat, lng: p.lng, edgeId: p.edgeId });
