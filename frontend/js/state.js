/**
 * SHARED APP STATE - one object that every module reads and updates.
 */
export const state = {
  start: null,          // { lat, lng, edgeId, edge, roadName, distanceM } snapped onto a road
  dest: null,
  emergencyMode: false, // true = map clicks place emergency incidents (dispatch.js)
  adversarialMode: false, // true = Lab 3: Start/Destination run an adversarial episode (adversarial.js)
  troubleMode: false,   // true = a map click opens the road incident card instead of setting a point
  currentResult: null,  // last /api/route response
  stepModeActive: false,
  stepIndex: 0,
  stepData: null,
  costMode: "balanced",
  vehicleType: "car",
  soundEnabled: true,
  lastBenchmarkResults: null,
  activeDrivingAnimation: null,
  graphInfo: null,      // node/edge counts from /api/graph/info
  runToken: 0           // increases on every new run; stale animations stop themselves
};
