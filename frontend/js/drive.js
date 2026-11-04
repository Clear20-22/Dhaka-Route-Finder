/**
 * DRIVE: animates a vehicle along the found route at constant speed.
 */
import { state } from "./state.js";
import { map } from "./map.js";
import { showToast, soundClick, soundSuccess, soundWarn } from "./ui.js";
import { haversineKm } from "./utils.js";
import { getActivePath } from "./search.js";

let vehicleMarker = null;

export function initDrive() {
  const btnDriveRoute = document.getElementById("btn-drive-route");

  btnDriveRoute.addEventListener("click", () => {
    const route = getActivePath();
    if (!route) {
      showToast("⚠️ Find a route first before driving!", "warn");
      soundWarn();
      return;
    }
    const latlngs = route.getLatLngs();
    if (!latlngs || latlngs.length < 2) return;
    soundClick();

    if (state.activeDrivingAnimation) cancelAnimationFrame(state.activeDrivingAnimation);
    if (vehicleMarker) map.removeLayer(vehicleMarker);

    const vIcon = { car: "🚗", bike: "🏍️", bus: "🚌", ambulance: "🚑" }[state.vehicleType] || "🚗";
    vehicleMarker = L.marker([latlngs[0].lat, latlngs[0].lng], {
      icon: L.divIcon({ html: `<div class="custom-vehicle-marker">${vIcon}</div>`, className: "vehicle-drive-marker-wrap", iconSize: [36, 36], iconAnchor: [18, 18] }),
      zIndexOffset: 3000
    }).addTo(map);

    btnDriveRoute.textContent = "Driving...";
    btnDriveRoute.disabled = true;

    // Constant speed along the road: position interpolated by distance travelled
    const pts = latlngs.map(p => [p.lat, p.lng]);
    const cum = [0];
    for (let i = 0; i < pts.length - 1; i++) {
      cum.push(cum[i] + haversineKm(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]));
    }
    const totalKm = cum[cum.length - 1];
    const durationMs = Math.min(15000, Math.max(4000, totalKm * 600));
    let startTs = null;
    let seg = 0;

    const resetDriveButton = () => {
      state.activeDrivingAnimation = null;
      btnDriveRoute.textContent = "🚗 Drive";
      btnDriveRoute.disabled = false;
    };

    const frame = (ts) => {
      if (!vehicleMarker) { resetDriveButton(); return; }
      if (startTs === null) startTs = ts;
      const progress = Math.min(1, (ts - startTs) / durationMs);
      const d = progress * totalKm;
      while (seg < cum.length - 2 && cum[seg + 1] < d) seg++;
      const segLen = cum[seg + 1] - cum[seg];
      const f = segLen > 0 ? (d - cum[seg]) / segLen : 1;
      const a = pts[seg], b = pts[seg + 1];
      vehicleMarker.setLatLng([a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])]);

      if (progress < 1) {
        state.activeDrivingAnimation = requestAnimationFrame(frame);
      } else {
        resetDriveButton();
        showToast(`🏁 ${vIcon} Arrived at destination safely!`, "ok");
        soundSuccess();
        const arrived = vehicleMarker;
        setTimeout(() => {
          if (vehicleMarker && vehicleMarker === arrived) {
            map.removeLayer(vehicleMarker);
            vehicleMarker = null;
          }
        }, 2000);
      }
    };
    state.activeDrivingAnimation = requestAnimationFrame(frame);
  });
}
