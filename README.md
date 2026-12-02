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
│   ├── data/dhaka_osm_graph.json     # The built road graph (loaded at start-up, no internet needed)
│   ├── graph_data.py                 # Loads the graph, grid index for click-snapping, Haversine
│   ├── route_geometry.py             # Virtual start/target nodes, route polyline, turn-by-turn
│   ├── cost_engine.py                # Edge cost: travel time, jams, floods, rallies, crime, vehicles
│   ├── algorithms.py                 # The 7 search algorithms + Lab 3: Minimax, Alpha-Beta, MCTS
│   ├── adversarial.py                # Lab 3: attributes, scenarios, cost, TRUE/PERCEIVED overlays, game, simulation
│   ├── dispatch.py                   # Emergency dispatch: search from the incident + unit assignment
│   ├── data/dhaka_facilities.json    # Fire stations, hospitals, police stations (OpenStreetMap)
│   └── main.py                       # REST API + serves the frontend
├── frontend/                         # 🌐 Leaflet map UI (no graph data in the browser)
│   ├── index.html
│   ├── css/styles.css
│   ├── vendor/leaflet/               # Leaflet map library (local copy, no CDN)
│   └── js/                           # ES modules (app.js imports the rest)
│       ├── app.js                    # Entry point: map clicks -> Start/Destination, buttons, startup
│       ├── search.js                 # Run an algorithm, search animation + live panel, Step Mode, Route Analytics
│       ├── incidents.js              # Click a road: jam / flood / rally / block it, Clear All
│       ├── compare.js                # Compare all 7 algorithms (table)
│       ├── drive.js                  # Vehicle driving animation along the route
│       ├── graph_overlay.js          # Show the graph's nodes & edges on the map
│       ├── dispatch.js               # Emergency Dispatch mode: incidents, stations, unit animation
│       ├── adversarial.js            # Lab 3 mode: plays an adversarial episode on the map
│       ├── map.js                    # Leaflet map, tile styles, drawing layers
│       ├── ui.js                     # Toasts, sound, "⋯" menu
│       ├── api_client.js             # Calls the Python backend
│       ├── state.js                  # Shared app state
│       └── utils.js                  # Haversine, HTML escaping, number format
├── scripts/                          # 🛠️ One-time tools (not used while the app runs)
│   ├── build_osm_graph.py            # Downloads OSM roads (Overpass API) and builds the graph file
│   ├── build_facilities.py           # Downloads + cleans fire stations, hospitals, police stations
│   ├── dispatch_experiment.py        # Greedy vs optimal vs CSP dispatch on random cases (offline)
│   ├── lab3_experiments.py           # Lab 3 experiments + CLI (tables, CSV)
│   ├── lab3_figures.py               # Lab 3 screenshots, GIF, folium map
│   └── lab3_report.py                # Lab 3 report PDF
├── tests/test_adversarial.py         # Lab 3 unit tests (tiny hand-made graph)
├── tests/test_dispatch_csp.py        # Lab 2 unit tests: CSP = min-cost flow = brute force
├── results/                          # Lab 3 output: CSVs, figures, GIF, HTML map, report
├── start.sh                          # Lab 3: experiments + figures + report, then the web app
├── run.py                            # Single-command launcher (FastAPI + browser)
├── requirements.txt                  # Python packages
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
python3 scripts/build_osm_graph.py
```

---

## 🧠 7 AI Search Algorithms (backend/algorithms.py)

| Algorithm | Frontier | Optimal for | Notes |
|---|---|---|---|
| **A\*** | priority queue on f(n) = g(n) + h(n) | least cost | h(n) = Haversine distance ÷ fastest road speed → admissible |
| **Uniform Cost (Dijkstra)** | priority queue on g(n) | least cost | same cost as A\*, explores more nodes |
| **Greedy Best-First** | priority queue on h(n) | — | very fast, often a worse route |
| **Bidirectional** | two BFS waves (start & destination) | fewest intersections | the smaller wave expands one whole level per turn; stops when the waves touch |
| **Iterative Deepening (IDS)** | depth-limited DFS, limit L = 0, 1, 2, … | fewest intersections | repeats shallow levels at every L; has a time budget |
| **BFS** | FIFO queue | fewest intersections | |
| **DFS** | LIFO stack | — | finds *a* path, usually a very long one |

Details that matter on a 40k-node graph:
- Each algorithm stores `parent[node] = (previous node, edge id)`, because two intersections can be
  joined by more than one road.
- IDS keeps, inside each depth-limited round, the shallowest depth at which each node was reached.
  Textbook IDS (only the current path, O(bd) memory) would try exponentially many paths on a city grid;
  the depth table makes memory O(V) but keeps the fewest-hops result. Time budget: 30 s (6 s in Compare).
- Bidirectional search expands a whole BFS level per turn. Taking turns one node at a time can
  return a route one road longer than the fewest-intersections route.
- Road lengths are measured along the road curve at start-up, so the straight-line heuristic
  never over-estimates (A\* stays admissible; A\* and Dijkstra always return the same cost).
- The browser receives the first 2,000 search steps in full detail (Step Mode) and, for the
  search animation, the road by which every expanded node was reached, in expansion order.
  IDS expands millions of times, so it sends only the new ring of nodes each depth limit adds.

---

## 🎬 Search Animation (how each algorithm picks roads)

After a search, the map replays it on the real road curves:

- **Colour** = when a road was explored (purple first → orange last), so the shape of the search
  shows: rings for BFS/Dijkstra, a pull towards the goal for A\*, a thin line for Greedy, one long
  winding branch for DFS, two waves (blue from Start, pink from Destination) for Bidirectional.
- **White** = the roads being expanded right now (the frontier).
- The **live panel** at the bottom names the frontier rule (queue / stack / priority by g, h or f),
  counts expanded nodes and shows the current g(n), h(n), depth or depth limit. ⏸ pause · ⏭ skip · ↻ replay.
- The final route is drawn from the Destination back to the Start, because that is how the
  algorithm builds it: it follows the stored parent links backwards.
- **⏭ Step Mode** zooms in and shows one step at a time (solid = node expanded, dashed = neighbour
  added to the frontier); **▶ Auto** plays the steps.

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

## 🚨 Emergency Dispatch (backend/dispatch.py)

Click **🚨 Emergency Dispatch**, choose what happened and how severe it is, and click the map.
The dispatcher decides which station sends how many units, also for several incidents at once.

**Stations** are real: 17 fire stations, 224 hospitals and 95 police stations from OpenStreetMap
(`python3 scripts/build_facilities.py` rebuilds the list). The raw OpenStreetMap list had 585
entries and is cleaned by two rules on the name:
- **Does it send vehicles?** Kept: hospitals / medical colleges, fire stations, police stations,
  thanas, outposts, boxes, RAB. Removed (206): pharmacies, doctors' chambers, eye / dental / ENT
  clinics, diagnostic centres, homeopathy, a veterinary hospital, one building or ward of a bigger
  hospital, police offices and a mess, and a mosque and a shop tagged as fire stations.
- **Is it the same place twice?** Removed (43): e.g. "Square Hospital" and "Square Hospitals" 8 m
  apart, "Sabujbag Police Station" and "Sobujbag Thana", or a plain "Police Box" right next to
  "Jahangir Gate Police Box". Nearby places with different names are never merged.

`python3 scripts/build_facilities.py --clean-only` applies the cleaning again without internet.
OpenStreetMap has no vehicle counts, so each station starts with a default (fire 3, hospital 2
ambulances, police 3). Click a station to change its units or remove it; **＋ Add station** puts
your own on the map.

**Step 1 – what is needed** (low / medium / high severity):

| Incident | Fire units | Ambulances | Police units | Priority weight |
|---|---|---|---|---|
| 🔥 Fire | 1 / 2 / 3 | 1 / 1 / 2 | 1 / 1 / 2 | 3 |
| 🩺 Medical emergency | – | 1 / 1 / 2 | – | 3 |
| 💥 Road accident | 0 / 0 / 1 | 1 / 1 / 2 | 1 / 1 / 1 | 2 |
| 🚨 Robbery / mugging | – | 0 / 0 / 1 | 1 / 2 / 3 | 1 |

Incident priority = weight × severity (1–3).

The table is only the **default**. Under **Send to it** you tick which services the incident
really needs and how many units of each (0–10): e.g. a medical emergency that also needs police,
a fire with no police, or only an ambulance. The incident type and severity still set the priority.

**Step 2 – how far is every station.** One Uniform Cost Search (Dijkstra) per incident and
service, started **at the incident** and spreading outwards. It stops when the stations it has
passed hold as many **free** units as all open needs together: a farther station can never be in
the best plan. One search from the incident replaces one search from each of hundreds of stations
(roads are two-way, so the travel time is the same in both directions). Each service drives its
own vehicle (fire truck, ambulance, police car), and jams, floods and blocked roads count.

When the city has **fewer free units than the open needs**, every free unit will be sent, so each
incident needs its distance to every free station. Two things keep that cheap:
- a search never looks for more units than exist (and with no free unit at all, nothing is searched);
- if there are fewer free station locations than incidents, the same UCS runs **from each free
  station** until it has reached every incident (the incidents are its targets). The answer is the
  same, with fewer searches. 24 fires needing 57 fire units when the city has 51: before
  1,031,402 nodes / 1.4 s, now 281,213 nodes / 0.44 s, same plan.

**Step 3 – who goes where** (an assignment problem, solved per service):

- **Greedy:** incidents in priority order; each takes its nearest free units.
- **Optimal:** minimum-cost flow `source → station (units) → incident (priority × minutes) → sink`,
  solved with successive shortest augmenting paths. It minimises the total of priority × arrival
  minutes over all units. If units run out, the lowest-priority needs are the ones left uncovered.
- **CSP:** the same problem as a constraint satisfaction problem (with an objective, so a
  constraint *optimisation* problem), solved by backtracking search (`assign_csp`):

  | | |
  |---|---|
  | Variables | one per needed unit: X(i, k) = unit k of incident i |
  | Domains | the stations of that service the UCS reached from incident i, plus **NONE** (nobody comes, the incident waits: priority × 10000) |
  | Capacity constraint | a station is the value of at most as many variables as it has free units |
  | Symmetry constraint | the units of one incident are interchangeable, so unit k+1 takes a station number ≥ unit k's |
  | Objective | the smallest Σ priority × arrival minutes (the same as min-cost flow) |

  **MRV** picks the variable with the fewest values left (ties: higher priority first). Values are
  tried cheapest first, ties broken by **LCV**. **Forward checking** removes the values an
  assignment rules out (a full station, the symmetry order) from the other variables' domains; an
  empty domain is a dead end. **Branch & bound** cuts a branch when cost so far + the cheapest value
  left for every unassigned variable cannot beat the best plan found (the greedy plan is the first
  one, so the CSP is never worse than greedy). The search space grows exponentially, so it stops
  after 50,000 values or 0.3 s per service and then keeps its best plan so far.

The panel shows all three totals and what the CSP search did. With plenty of free units they are usually equal; they differ when
incidents compete for the same stations. `python3 scripts/dispatch_experiment.py` runs 40 random
cases of 4 fires within about 2 km: the optimal plan was better in 29 and equal in 11; when it was
better, its total was 2.6% lower on average and at most 14% lower (greedy is never better).
The CSP proved the same optimum as min-cost flow in all 40 cases (median 55 values tried, at most
4,415, under 31 ms). On a much bigger case (24 big fires at once: 161 unit variables for one
service) the CSP hits its limit with a plan between greedy and optimal, while min-cost flow still
finds the optimum quickly: the CSP shows the method, min-cost flow is what scales.
`tests/test_dispatch_csp.py` checks that CSP, min-cost flow and brute force agree on 300 small
random cases.

**Sent units are locked, and short incidents wait in a queue.** A new incident is first only a
**plan** (dashed routes), and all planned incidents are planned together, so Greedy, Optimal and CSP can
be compared. **🚨 Send units** sends all of them, and the **🚨 Send** button on a card sends only
that incident (the others are planned again with the units still free). Sent units drive on solid
routes at speeds that follow their real arrival times. From then on those units belong to their incident until **✓ Resolve**:
a later incident only gets units that are still free, and a station cannot be removed or given
fewer units than it has out. An incident that did not get every unit is **⏳ waiting**; whenever
units become free (an incident is resolved, a station gets more units, a station is added, a
blocked road opens) the next plan gives them to the waiting incidents, highest priority first,
and they are sent at once. Blocking a road re-plans everything that is not sent yet.

The map shows the search wave (from each incident, or from the free stations when units are
short) and the routes in red (fire), green (ambulance) and blue (police).

---

## ♟️ Lab 3: Adversarial Routing (backend/adversarial.py)

The ambulance (**Emergency Coordinator, MAX**) drives Start → Destination while a **Disruption
Agent (MIN)** jams, floods or blocks the road ahead, or spreads **false information** (a bad road
reported as clear). Every move is decided by **Minimax**, **Alpha-Beta pruning** or **MCTS (UCT)**
(Lab 3 section of `backend/algorithms.py`; the algorithms only see an abstract `Game` interface).

```
edge_cost = length_km × (1 + 1.5·congestion + 2.0·waterlogging + 3.0·damage + 1.0·(1 − safety))
          + length_km × 2.0    if safety < 0.2        (hard penalty)
          = ∞                  if blocked
utility(MAX) = −(cost already travelled + h(node)),  h = remaining cost under the PERCEIVED state
```

* **Two layers**: the Coordinator plans with the PERCEIVED attributes, pays the TRUE ones. Real
  disruptions change both; false information changes only the perceived layer. Arriving at a
  junction reveals the truth about its roads; a changed best plan is a **re-route**.
* **MAX** moves to one of the top-4 unvisited neighbours; **MIN** acts on the first 3 roads of
  MAX's plan (congestion, waterlogging, block if the hospital stays reachable, false info on a bad
  road next to the plan). Budget 3, cooldown 5 steps (the same rule in the search tree and the world).
* **h(n)**: one Dijkstra from the hospital per scenario, then A* with an admissible, consistent bound
  for every overlay, never through visited junctions; cached. The graph is never copied.
* **Scenarios**: normal, heavy traffic, heavy rainfall, false information. Attributes are seeded and
  spatially realistic (busy hubs, low-lying waterlogging hotspots, road-class safety rule).
* Roads you block, flood or jam in the normal map are part of the TRUE world in Lab 3 too.

**In the app**: click **♟️ Adversarial (Lab 3)**, click Start and Destination (or **🏥 Nearest
hospital**). The episode plays on the map: 🚑 drives, ⛔ 🚗 🌊 ❓ disruptions appear, yellow dots
are re-routes, orange dashes = the current plan. **📊 Compare all** runs 3 algorithms × 4 scenarios;
**✂️ Pruning test** compares Minimax and Alpha-Beta at depths 2–6 (same value and move is checked);
**Show congestion & waterlogging** colours the roads of the chosen scenario.

**Assignment deliverables** (same backend code): `./start.sh` installs the packages into a local
virtual environment `.venv` (Homebrew Python refuses system-wide installs, PEP 668), runs
`scripts/lab3_experiments.py` (all algorithms × scenarios, Alpha-Beta = Minimax check, pruning vs
depth, MCTS 50/100/200 rollouts × 5 seeds, scalability on 200/500/3,000-node pieces of the graph)
and writes `results/`: CSVs, `figures/01..04_*.png`, `rerouting_animation.gif`,
`interactive_map.html` and `Report_<roll>.pdf`; then it opens the web app (skip with `--no-gui`).
Options: `--mode {demo,full,scalability}`, `--algo`, `--scenario`, `--depth`, `--rollouts`, `--seed`,
`--disruption {adversarial,random}`. Put your roll number in `CONFIG["roll_number"]`
(`backend/adversarial.py`). Unit tests (Lab 2 and Lab 3): `python3 -m unittest discover -s tests -v`.

---

## 🖱️ How to Use

1. Click the map → **Start** (snapped to the nearest road). Click again → **Destination**; the route runs.
2. Change the algorithm, objective (balanced / fastest / safest / shortest) or vehicle in the **⋯** menu.
3. **📊 Compare** runs all 7 algorithms on the same points.
4. **⏭ Step Mode** walks through the search one node at a time with g(n), h(n), f(n) (**▶ Auto** plays it).
5. **🕸️ Road Graph** (⋯ menu) shows the graph's nodes and edges in the visible area (zoom 15+).
6. **🚗 Drive** animates a vehicle along the found route.
7. **🚨 Emergency Dispatch**: pick what happened, tick the services it needs (**Send to it**),
   click the map (several times for several incidents), compare Greedy, Optimal and CSP, then
   **🚨 Send units** (or **🚨 Send** on one card). **✓ Resolve** frees the units.
8. **♟️ Adversarial (Lab 3)**: click Start and Destination; watch Minimax / Alpha-Beta / MCTS
   play the trip against the Disruption Agent (see the Lab 3 section above).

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
| GET | `/api/dispatch/config` | incident types and the units they need |
| GET / POST | `/api/dispatch/stations` | list stations / add one at a map point |
| POST | `/api/dispatch/stations/{id}/units` | change a station's number of units |
| DELETE | `/api/dispatch/stations/{id}` | remove a station |
| POST | `/api/dispatch/stations/reset` | back to the OpenStreetMap stations |
| POST | `/api/dispatch/plan` | decide which free units go to the open needs (optional `needs` per incident; `locked` units stay) |
| GET | `/api/adversarial/config` | Lab 3 algorithms, scenarios, defaults, cost weights |
| POST | `/api/adversarial/run` | one adversarial episode (every step, plan, disruption, re-route, search stats) |
| POST | `/api/adversarial/compare` | every algorithm × every scenario, same seed |
| POST | `/api/adversarial/pruning` | Minimax vs Alpha-Beta at several depths |
| GET | `/api/adversarial/attributes?scenario&south&west&north&east` | congestion / waterlogging / safety of visible roads |
| GET | `/api/adversarial/nearest-hospital?lat&lng` | hospital nearest to a point |

FastAPI answers requests in parallel threads, but there is one cost engine whose settings (vehicle,
cost mode) change per request. Requests that use it therefore run one at a time (`ENGINE_LOCK` in
`backend/main.py`); otherwise a route could be priced with the dispatcher's fire truck.

---

## 🚀 How to Run

```bash
git clone https://github.com/Clear20-22/Dhaka-Route-Finder.git
cd Dhaka-Route-Finder
python3 -m pip install -r requirements.txt
python3 run.py
```

(`python3 -m pip` installs into the same Python that `python3 run.py` uses; a plain `pip3` can
belong to a different Python and then `run.py` stops with `ModuleNotFoundError: fastapi`.)

It opens **http://localhost:8000** (map) and **http://localhost:8000/docs** (API docs).
The road graph (`backend/data/dhaka_osm_graph.json`) is included, so no download is needed.
Map tiles load from the internet; the road graph and all algorithms work offline.
`requests` is only needed to rebuild the data with `python3 scripts/build_osm_graph.py` or
`python3 scripts/build_facilities.py`.
