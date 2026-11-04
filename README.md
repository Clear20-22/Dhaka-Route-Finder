# 🚗 Dhaka City AI Smart Router — 7 Search Algorithms on the Real Road Network

An interactive routing lab for Dhaka. A **Python FastAPI backend** runs **7 classical AI search
algorithms** on the **real OpenStreetMap road graph of Dhaka (40,831 nodes, 53,604 road pieces,
~4,586 km of road)**. A **Leaflet web frontend** lets you pick the start and destination by clicking
the map, and block, flood or jam any road by clicking it. Nothing is hard-coded: there are no fixed
hubs, preset areas or scripted scenarios.

---

## 🌟 Architecture

```
Dhaka-Route-Finder/
├── backend/                          # 🐍 Python FastAPI AI engine
│   ├── build_osm_graph.py            # One-time: downloads OSM roads (Overpass API) and builds the graph
│   ├── data/dhaka_osm_graph.json     # The built road graph (loaded at start-up, no internet needed)
│   ├── graph_data.py                 # Loads the graph, grid index for click-snapping, Haversine
│   ├── route_geometry.py             # Virtual start/target nodes, route polyline, turn-by-turn
│   ├── cost_engine.py                # Edge cost: travel time, jams, floods, rallies, crime, vehicles
│   ├── algorithms.py                 # The 7 search algorithms
│   └── main.py                       # REST API + serves the frontend
├── frontend/                         # 🌐 Leaflet map UI (no graph data in the browser)
│   ├── index.html
│   ├── css/styles.css
│   └── js/                           # ES modules (app.js imports the rest)
│       ├── app.js                    # Entry point: map clicks -> Start/Destination, buttons, startup
│       ├── search.js                 # Run an algorithm, search animation, Step Mode, Route Analytics
│       ├── incidents.js              # Click a road: jam / flood / rally / block it, Clear All
│       ├── compare.js                # Compare all 7 algorithms (table)
│       ├── drive.js                  # Vehicle driving animation along the route
│       ├── graph_overlay.js          # Show the graph's nodes & edges on the map
│       ├── map.js                    # Leaflet map, tile styles, drawing layers
│       ├── ui.js                     # Toasts, sound, "⋯" menu
│       ├── api_client.js             # Calls the Python backend
│       ├── state.js                  # Shared app state
│       └── utils.js                  # Haversine, HTML escaping, number format
├── run.py                            # Single-command launcher (FastAPI + browser)
└── README.md
```

---

## 🗺️ The Road Graph (OpenStreetMap)

- **Source:** OpenStreetMap contributors (ODbL), downloaded once with the Overpass API.
  Area: lat 23.69–23.90, lng 90.33–90.48 (Tongi/Abdullahpur → Sadarghat, Gabtoli → Purbachal).
- **Roads used:** motorway, trunk, primary, secondary, tertiary (and their links), unclassified,
  residential, living_street. Service roads, driveways, parking aisles and private roads are left out.
- **Node** = a road intersection or a dead end (an OSM point shared by 2+ roads, or a road's end).
- **Edge** = the stretch of road between two nodes. It keeps the full road curve, so its length is the
  real road length (sum of Haversine distances along the curve), not a straight line.
- **Speed** = the OSM `maxspeed` tag, or a default per road class (e.g. main road 35 km/h, lane 18 km/h).
- Only the **largest connected part** is kept, so any two clicked points can be connected.
- Roads are treated as **two-way** (OSM one-way tags are stored but not used for routing).
  Divided roads are two one-way roads side by side in OSM, so a route may use either carriageway;
  that is why blocking a road also blocks the parallel carriageway of the same name ("Both directions").

Rebuild the graph (optional, needs internet):
```bash
python3 -m backend.build_osm_graph
```

---

## 🧠 7 AI Search Algorithms (backend/algorithms.py)

| Algorithm | Frontier | Optimal for | Notes |
|---|---|---|---|
| **A\*** | priority queue on f(n) = g(n) + h(n) | least cost | h(n) = Haversine distance ÷ fastest road speed → admissible |
| **Uniform Cost (Dijkstra)** | priority queue on g(n) | least cost | same cost as A\*, explores more nodes |
| **Greedy Best-First** | priority queue on h(n) | — | very fast, often a worse route |
| **Bidirectional** | two BFS waves (start & destination) | fewest intersections | waves meet in the middle |
| **Iterative Deepening (IDS)** | depth-limited DFS, limit L = 0, 1, 2, … | fewest intersections | repeats shallow levels at every L; has a time budget |
| **BFS** | FIFO queue | fewest intersections | |
| **DFS** | LIFO stack | — | finds *a* path, usually a very long one |

Details that matter on a 40k-node graph:
- Each algorithm stores `parent[node] = (previous node, edge id)`, because two intersections can be
  joined by more than one road.
- IDS keeps, inside each depth-limited round, the shallowest depth at which each node was reached.
  Textbook IDS (only the current path, O(bd) memory) would try exponentially many paths on a city grid;
  the depth table makes memory O(V) but keeps the fewest-hops result. Time budget: 30 s (6 s in Compare).
- The browser receives the first 2,000 search steps in full detail (Step Mode) and an evenly
  thinned trace of all expansions (search animation).

---

## ⚡ Live Road Incidents (click to set)

Right-click any road (or switch to **🚧 Block Roads** mode and click it) to open the Road Incident card:

- 🚗 Heavy jam (3.0×) · 🌧️ Flooded (closed) · 📢 Rally barricade (closed) · 🚧 Construction · ⛔ Road blocked · 🧹 Normal
- **Apply to:** this road piece only, or 200 m / 500 m / 1 km of the same road around the click
- **Both directions** (on by default): on a divided road, also changes the other one-way carriageway
- Custom sliders: jam factor, speed limit, crime risk
- **🧹 Clear All Road Blocks** resets everything

Edge cost (minutes) = road length ÷ effective speed + queue/construction delay per km
+ crime risk × safety weight per km. Flooded, rally-blocked and closed roads cost ∞ (impassable).
Vehicles (car, motorcycle, bus, ambulance) change speed and how much jams affect them.

---

## 🖱️ How to Use

1. Click the map → **Start** (snapped to the nearest road). Click again → **Destination**; the route runs.
2. Change the algorithm, objective (balanced / fastest / safest / shortest) or vehicle in the **⋯** menu.
3. **📊 Compare** runs all 7 algorithms on the same points.
4. **⏭ Step Mode** walks through the search one node at a time with g(n), h(n), f(n).
5. **🕸️ Road Graph** (⋯ menu) shows the graph's nodes and edges in the visible area (zoom 15+).
6. **🚗 Drive** animates a vehicle along the found route.

---

## 🔌 API (Swagger UI at `http://localhost:8000/docs`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/graph/info` | node/edge counts, source, bounding box |
| GET | `/api/graph/edges?south&west&north&east` | nodes & edges in a map area |
| POST | `/api/snap` | nearest road to a clicked point |
| POST | `/api/route` | run one algorithm between two points |
| POST | `/api/benchmark` | run all 7 algorithms |
| POST | `/api/edge/update` | set jam / flood / rally / construction / closure on a road |
| GET | `/api/edges/troubled` | roads the user changed |
| POST | `/api/reset` | clear all road changes |

---

## 🚀 How to Run

```bash
git clone https://github.com/Clear20-22/Dhaka-Route-Finder.git
cd Dhaka-Route-Finder
pip3 install fastapi uvicorn requests
python3 run.py
```

It opens **http://localhost:8000** (map) and **http://localhost:8000/docs** (API docs).
The road graph (`backend/data/dhaka_osm_graph.json`) is included, so no download is needed.
Map tiles load from the internet; the road graph and all algorithms work offline.
`requests` is only needed to rebuild the graph with `python3 -m backend.build_osm_graph`.
