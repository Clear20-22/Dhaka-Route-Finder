"""সাতটা search algorithm, একই interface: search(sg, start, goal, h, limits) -> SearchResult।"""
from app.search import astar, bfs, bidirectional, dfs, greedy, ids, ucs

ALGORITHMS = {m.NAME: m.search for m in (bfs, dfs, ids, ucs, bidirectional, greedy, astar)}
OPTIMAL = {"ucs", "bidirectional", "astar"}
