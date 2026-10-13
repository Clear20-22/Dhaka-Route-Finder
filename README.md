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

## Status

Phases 1–4 of `docs/SPEC.md` §13 are done (data, cost and search engine, API, frontend). Phase 5 (trip simulation with live replanning, experiment runner, calibration) is next.
