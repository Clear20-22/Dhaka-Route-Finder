# Dhaka Smart Route Finder

Context-aware, profile-based route finding on Dhaka's real road network, comparing seven search algorithms (BFS, DFS, IDS, UCS, Bidirectional, Greedy, A\*) under traffic, rain, blockade and safety conditions.

## Documents

| File | What it contains |
| --- | --- |
| [docs/PROBLEM_STATEMENT.md](docs/PROBLEM_STATEMENT.md) | The formal problem, cost model, research questions and experiment design |
| [docs/CONCEPT.md](docs/CONCEPT.md) | Background research, real-world data behind each weight, sources (Bangla) |
| [docs/SPEC.md](docs/SPEC.md) | Implementation spec: stack, structure, API, frontend, testing, build phases (Bangla) |
| [CLAUDE.md](CLAUDE.md) | Standing rules for Claude Code |

## Running locally

Backend (Python 3.12, first run downloads the Dhaka road graph from OpenStreetMap, a few minutes):

```bash
cd backend
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m scripts.prepare_graph     # once: download graph
.venv/bin/python -m scripts.map_hotspots      # once, and after editing data/hotspots.json
.venv/bin/uvicorn app.main:app --reload       # http://localhost:8000/docs
```

Frontend (Node.js), in a second terminal:

```bash
cd frontend
npm install
npm run dev                                   # http://localhost:5173
```

Tests: `cd backend && .venv/bin/python -m pytest` and `cd frontend && npm test`.

## Experiments and calibration

```bash
cd backend
.venv/bin/python -m scripts.run_experiments   # ~8 min → results/runs.csv, results/summary.csv
.venv/bin/python -m scripts.calibrate         # → results/calibration.csv
```

Scenarios, profiles, routes and the random-pair seed live in `backend/data/experiments.yaml`. For calibration, put the Google Maps travel time for each route at its day and time into `calibration.routes[].google_min`, then rerun `calibrate`. If the mean difference is above 30%, adjust `traffic_bands` in `weights.yaml`.

Headline results (7 algorithms × 4 scenarios × 5 profiles × 55 routes, medians):

| Algorithm | Cost ÷ optimal | Nodes expanded | Success |
| --- | --- | --- | --- |
| A\* | 1.00 | 8.0k–9.6k | 98–100% |
| UCS | 1.00 | 16.1k–16.5k | 98–100% |
| Bidirectional | 1.00 | 10.0k–10.6k | 98–100% |
| Greedy | 1.49–1.52 | 234–250 | 98–100% |
| BFS | 1.24–1.28 | 19.3k–19.8k | 98–100% |
| DFS | 38–41 | 16.2k–21.2k | 98–100% |
| IDS | – | 300k (limit) | 0% |

The 2% misses are one route in heavy rain (Jatrabari → Farmgate), whose destination sits behind flooded Green Road edges.

## Status

All five phases of `docs/SPEC.md` §13 are built. Remaining: fill in Google Maps times for calibration.
