"""
AI SEARCH & ROUTING ALGORITHMS (PYTHON BACKEND)
Run on the real OpenStreetMap road graph of Dhaka (~40k intersections):
1. Breadth-First Search (BFS)
2. Depth-First Search (DFS)
3. Uniform Cost Search (UCS / Dijkstra)
4. Greedy Best-First Search (GBFS)
5. A* Search (A-Star)
6. Bidirectional Search
7. Iterative Deepening Search (IDS / IDDFS)

Notes for the big graph:
- parent[n] = (previous node, edge id). Two intersections can be joined by more than one
  road, so the path remembers WHICH road was used, not just which node came before.
- Edge costs are computed once per request and cached (_cost).
- The browser cannot animate 40k steps one by one, so a search keeps
  (a) the first MAX_DETAIL_STEPS steps in full detail for Step Mode, and
  (b) an evenly thinned "searchTrace" of all node expansions for the map animation.
"""

import heapq
import time
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

INF = float("inf")
MAX_DETAIL_STEPS = 2000      # full-detail steps sent for Step Mode
MAX_TRACE_POINTS = 6000      # expansions drawn by the search animation
IDS_TIME_BUDGET_S = 30.0     # IDS repeats its work at every depth; stop it if it runs too long


class SearchRecorder:
    """Collects what the frontend needs to show the search, without storing millions of events."""

    def __init__(self):
        self.steps: List[Dict[str, Any]] = []
        self.trace: List[Tuple[Any, Any, int]] = []   # (node, parent node, side 0=forward 1=backward)
        self.stride = 1
        self.expansions = 0

    def visit(self, node, parent, side: int = 0, step_type: str = "visit", **values):
        self.expansions += 1
        if self.expansions % self.stride == 0:
            self.trace.append((node, parent, side))
            if len(self.trace) > MAX_TRACE_POINTS:   # too many: keep every 2nd one from now on
                self.trace = self.trace[::2]
                self.stride *= 2
        if len(self.steps) < MAX_DETAIL_STEPS:
            self.steps.append({"type": step_type, "nodeId": node, "parentId": parent, **values})

    def discover(self, node, parent, edge_id: str, step_type: str = "discover", **values):
        if len(self.steps) < MAX_DETAIL_STEPS:
            self.steps.append({"type": step_type, "nodeId": node, "parentId": parent, "edgeId": edge_id, **values})


class RoutingAlgorithms:
    def __init__(self, cost_engine, graph, light: bool = False):
        """
        graph: route_geometry.SearchGraph (real roads + the virtual start/target points)
        light: True for the benchmark - skips the animation data, only measures the search
        """
        self.cost_engine = cost_engine
        self.g = graph
        self.light = light
        self._cost_cache: Dict[str, float] = {}
        self._h_cache: Dict[Any, float] = {}
        self._h_target = None

    # ---------- helpers ----------
    def _cost(self, edge_id: str) -> float:
        c = self._cost_cache.get(edge_id)
        if c is None:
            c = self.cost_engine.calculate_edge_cost(self.g.edge(edge_id))
            self._cost_cache[edge_id] = c
        return c

    def _h(self, node, target) -> float:
        if self._h_target != target:
            self._h_target = target
            self._h_cache = {}
        h = self._h_cache.get(node)
        if h is None:
            h = self.cost_engine.calculate_heuristic_coords(self.g.coord(node), self.g.coord(target))
            self._h_cache[node] = h
        return h

    def _recorder(self) -> Optional[SearchRecorder]:
        return None if self.light else SearchRecorder()

    def _reachable_nodes(self, start) -> set:
        """All nodes reachable from start over passable (non-blocked) roads."""
        seen = {start}
        queue = deque([start])
        while queue:
            current = queue.popleft()
            for nxt, edge_id in self.g.neighbors(current):
                if nxt not in seen and self._cost(edge_id) != INF:
                    seen.add(nxt)
                    queue.append(nxt)
        return seen

    @staticmethod
    def _reconstruct(target, parent: Dict[Any, Optional[Tuple[Any, str]]]) -> Tuple[List[Any], List[str]]:
        """Follow parent links back from the target. Node 0 is a real node, so test 'is not None'."""
        nodes, edges = [target], []
        link = parent.get(target)
        while link is not None:
            prev, edge_id = link
            nodes.append(prev)
            edges.append(edge_id)
            link = parent.get(prev)
        nodes.reverse()
        edges.reverse()
        return nodes, edges

    def _finish(self, name: str, key: str, found: bool, path: List[Any], edge_path: List[str],
                visited_count: int, t0: float, rec: Optional[SearchRecorder], **extra) -> Dict[str, Any]:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        total_dist = sum(self.g.edge(e)["baseDistance"] for e in edge_path)
        total_cost = sum(self._cost(e) for e in edge_path)
        result = {
            "algorithmName": name,
            "algorithmKey": key,
            "pathFound": found,
            "path": path if found else [],
            "edgePath": edge_path if found else [],
            "totalCost": round(total_cost, 2) if found else 0.0,
            "totalCostExact": total_cost if found else 0.0,
            "totalDistanceKm": round(total_dist, 2) if found else 0.0,
            "pathNodeCount": len(path) if found else 0,
            "nodesVisitedCount": visited_count,
            "executionTimeMs": round(elapsed_ms, 2),
        }
        result.update(extra)
        if rec is not None:
            result["totalExpansions"] = rec.expansions
            result["explorationSteps"] = self._detail_steps(rec)
            result["searchTrace"] = self._trace_lines(rec)
            result["stepsTruncated"] = len(rec.steps) >= MAX_DETAIL_STEPS
        return result

    def _detail_steps(self, rec: SearchRecorder) -> List[Dict[str, Any]]:
        for s in rec.steps:
            lat, lng = self.g.coord(s["nodeId"])
            s["lat"], s["lng"] = round(lat, 7), round(lng, 7)
            s["name"] = self.g.name(s["nodeId"])
            if s["parentId"] is not None:
                plat, plng = self.g.coord(s["parentId"])
                s["plat"], s["plng"] = round(plat, 7), round(plng, 7)
            for k in ("gCost", "fCost", "heuristic", "costSoFar"):
                if k in s:
                    s[k] = round(s[k], 3)
        return rec.steps

    def _trace_lines(self, rec: SearchRecorder) -> List[List[float]]:
        """[parentLat, parentLng, lat, lng, side] for every kept expansion (straight line parent -> node)."""
        lines = []
        for node, parent, side in rec.trace:
            lat, lng = self.g.coord(node)
            plat, plng = self.g.coord(parent) if parent is not None else (lat, lng)
            lines.append([round(plat, 6), round(plng, 6), round(lat, 6), round(lng, 6), side])
        return lines

    # ==========================================
    # 1. BREADTH-FIRST SEARCH (BFS)
    # ==========================================
    def run_bfs(self, start, target) -> Dict[str, Any]:
        t0 = time.perf_counter()
        rec = self._recorder()
        queue = deque([start])
        parent: Dict[Any, Optional[Tuple[Any, str]]] = {start: None}   # also the 'visited' set
        expanded = 0
        found = False

        while queue:
            current = queue.popleft()
            expanded += 1
            if rec:
                link = parent[current]
                rec.visit(current, link[0] if link else None)
            if current == target:
                found = True
                break

            for nxt, edge_id in self.g.neighbors(current):
                if nxt in parent or self._cost(edge_id) == INF:
                    continue
                parent[nxt] = (current, edge_id)
                queue.append(nxt)
                if rec:
                    rec.discover(nxt, current, edge_id)

        path, edge_path = self._reconstruct(target, parent) if found else ([], [])
        return self._finish("Breadth-First Search (BFS)", "bfs", found, path, edge_path,
                            expanded, t0, rec, nodesDiscoveredCount=len(parent))

    # ==========================================
    # 2. DEPTH-FIRST SEARCH (DFS)
    # ==========================================
    def run_dfs(self, start, target) -> Dict[str, Any]:
        t0 = time.perf_counter()
        rec = self._recorder()
        stack: List[Tuple[Any, Any, Optional[str]]] = [(start, None, None)]   # (node, came from, edge)
        visited = set()
        parent: Dict[Any, Optional[Tuple[Any, str]]] = {}
        found = False

        while stack:
            current, came_from, via_edge = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            parent[current] = (came_from, via_edge) if came_from is not None else None
            if rec:
                rec.visit(current, came_from)
            if current == target:
                found = True
                break

            # Reversed so the first listed road is explored first
            for nxt, edge_id in reversed(self.g.neighbors(current)):
                if nxt in visited or self._cost(edge_id) == INF:
                    continue
                stack.append((nxt, current, edge_id))
                if rec:
                    rec.discover(nxt, current, edge_id)

        path, edge_path = self._reconstruct(target, parent) if found else ([], [])
        return self._finish("Depth-First Search (DFS)", "dfs", found, path, edge_path, len(visited), t0, rec)

    # ==========================================
    # 3. UNIFORM COST SEARCH (UCS / DIJKSTRA)
    # ==========================================
    def run_dijkstra(self, start, target) -> Dict[str, Any]:
        t0 = time.perf_counter()
        rec = self._recorder()
        pq = [(0.0, 0, start)]   # (g_cost, counter, node) - counter breaks ties
        counter = 0
        g_costs = {start: 0.0}
        parent: Dict[Any, Optional[Tuple[Any, str]]] = {start: None}
        visited = set()
        found = False

        while pq:
            curr_g, _, current = heapq.heappop(pq)
            if current in visited:
                continue
            visited.add(current)
            if rec:
                link = parent[current]
                rec.visit(current, link[0] if link else None, costSoFar=curr_g)
            if current == target:
                found = True
                break

            for nxt, edge_id in self.g.neighbors(current):
                if nxt in visited:
                    continue
                c = self._cost(edge_id)
                if c == INF:
                    continue
                tentative_g = curr_g + c
                if tentative_g < g_costs.get(nxt, INF):
                    g_costs[nxt] = tentative_g
                    parent[nxt] = (current, edge_id)
                    counter += 1
                    heapq.heappush(pq, (tentative_g, counter, nxt))
                    if rec:
                        rec.discover(nxt, current, edge_id, costSoFar=tentative_g)

        path, edge_path = self._reconstruct(target, parent) if found else ([], [])
        return self._finish("Uniform Cost Search (Dijkstra)", "ucs", found, path, edge_path, len(visited), t0, rec)

    # ==========================================
    # 4. GREEDY BEST-FIRST SEARCH (GBFS)
    # ==========================================
    def run_gbfs(self, start, target) -> Dict[str, Any]:
        t0 = time.perf_counter()
        rec = self._recorder()
        pq = [(self._h(start, target), 0, start)]   # ordered by h(n) only
        counter = 0
        parent: Dict[Any, Optional[Tuple[Any, str]]] = {start: None}
        visited = set()
        found = False

        while pq:
            curr_h, _, current = heapq.heappop(pq)
            if current in visited:
                continue
            visited.add(current)
            if rec:
                link = parent[current]
                rec.visit(current, link[0] if link else None, heuristic=curr_h)
            if current == target:
                found = True
                break

            for nxt, edge_id in self.g.neighbors(current):
                if nxt in parent or self._cost(edge_id) == INF:
                    continue
                parent[nxt] = (current, edge_id)   # first discovery wins (greedy)
                h = self._h(nxt, target)
                counter += 1
                heapq.heappush(pq, (h, counter, nxt))
                if rec:
                    rec.discover(nxt, current, edge_id, heuristic=h)

        path, edge_path = self._reconstruct(target, parent) if found else ([], [])
        return self._finish("Greedy Best-First Search (GBFS)", "gbfs", found, path, edge_path, len(visited), t0, rec)

    # ==========================================
    # 5. A* SEARCH (A-STAR)
    # ==========================================
    def run_astar(self, start, target) -> Dict[str, Any]:
        t0 = time.perf_counter()
        rec = self._recorder()
        pq = [(self._h(start, target), 0, start)]   # ordered by f(n) = g(n) + h(n)
        counter = 0
        g_costs = {start: 0.0}
        parent: Dict[Any, Optional[Tuple[Any, str]]] = {start: None}
        visited = set()
        found = False

        while pq:
            curr_f, _, current = heapq.heappop(pq)
            if current in visited:
                continue
            visited.add(current)
            if rec:
                link = parent[current]
                rec.visit(current, link[0] if link else None, gCost=g_costs[current], fCost=curr_f)
            if current == target:
                found = True
                break

            for nxt, edge_id in self.g.neighbors(current):
                if nxt in visited:
                    continue
                c = self._cost(edge_id)
                if c == INF:
                    continue
                tentative_g = g_costs[current] + c
                if tentative_g < g_costs.get(nxt, INF):
                    g_costs[nxt] = tentative_g
                    parent[nxt] = (current, edge_id)
                    f = tentative_g + self._h(nxt, target)
                    counter += 1
                    heapq.heappush(pq, (f, counter, nxt))
                    if rec:
                        rec.discover(nxt, current, edge_id, gCost=tentative_g, fCost=f)

        path, edge_path = self._reconstruct(target, parent) if found else ([], [])
        return self._finish("A* (A-Star) Search", "astar", found, path, edge_path, len(visited), t0, rec)

    # ==========================================
    # 6. BIDIRECTIONAL SEARCH (two BFS waves that meet in the middle)
    # ==========================================
    def run_bidirectional(self, start, target) -> Dict[str, Any]:
        t0 = time.perf_counter()
        rec = self._recorder()
        f_queue, b_queue = deque([start]), deque([target])
        f_parent: Dict[Any, Optional[Tuple[Any, str]]] = {start: None}
        b_parent: Dict[Any, Optional[Tuple[Any, str]]] = {target: None}
        meet = start if start == target else None

        def expand(queue, parent, other_parent, side):
            current = queue.popleft()
            if rec:
                link = parent[current]
                rec.visit(current, link[0] if link else None, side=side,
                          step_type="visit_backward" if side else "visit_forward")
            for nxt, edge_id in self.g.neighbors(current):
                if nxt in parent or self._cost(edge_id) == INF:
                    continue
                parent[nxt] = (current, edge_id)
                queue.append(nxt)
                if rec:
                    rec.discover(nxt, current, edge_id,
                                 step_type="discover_backward" if side else "discover_forward")
                if nxt in other_parent:
                    return nxt   # the two waves touched
            return None

        while meet is None and f_queue and b_queue:
            meet = expand(f_queue, f_parent, b_parent, 0)
            if meet is None and b_queue:
                meet = expand(b_queue, b_parent, f_parent, 1)

        found = meet is not None
        path, edge_path = [], []
        if found:
            path, edge_path = self._reconstruct(meet, f_parent)        # start -> meet
            link = b_parent.get(meet)
            while link is not None:                                      # meet -> target
                nxt, edge_id = link
                path.append(nxt)
                edge_path.append(edge_id)
                link = b_parent.get(nxt)

        return self._finish("Bidirectional Search", "bidirectional", found, path, edge_path,
                            len(f_parent) + len(b_parent), t0, rec)

    # ==========================================
    # 7. ITERATIVE DEEPENING SEARCH (IDS / IDDFS / DLS)
    # ==========================================
    def run_ids(self, start, target, time_budget_s: float = IDS_TIME_BUDGET_S) -> Dict[str, Any]:
        """
        Runs Depth-Limited Search (DLS) with limit L = 0, 1, 2, ... until the target is found.
        The first L that works is the fewest-hops route, like BFS. The price: all shallower
        levels are searched again at every new L.

        Textbook IDS keeps only the current path (O(bd) memory), but on a 40k-node city grid
        that tries exponentially many paths. So each DLS round keeps a depth table: the
        shallowest depth it has reached every node with, and it skips a node reached again at
        the same or a deeper level. That makes memory O(V) instead of O(bd), but each round
        is fast and the result is still the fewest-hops route.
        """
        t0 = time.perf_counter()
        rec = self._recorder()
        expanded_nodes = set()
        found_path: Optional[Tuple[List[Any], List[str]]] = None
        target_depth = 0
        budget_exceeded = False
        total_expansions = 0

        # Without this check, an unreachable target makes IDS deepen up to the graph size.
        reachable = self._reachable_nodes(start)
        max_depth = len(reachable) - 1 if target in reachable else -1
        limit = 0

        # Passable roads of each node, worked out once and reused by every DLS round
        open_roads: Dict[Any, List[Tuple[Any, str]]] = {}

        def roads_from(node):
            roads = open_roads.get(node)
            if roads is None:
                # reversed: the first listed road ends up on top of the stack -> explored first
                roads = [(n, e) for n, e in reversed(self.g.neighbors(node)) if self._cost(e) != INF]
                open_roads[node] = roads
            return roads

        for limit in range(max_depth + 1):
            best_depth = {start: 0}
            parent: Dict[Any, Optional[Tuple[Any, str]]] = {start: None}
            stack = [(start, 0)]

            while stack:
                current, depth = stack.pop()
                if depth > best_depth[current]:
                    continue   # a shallower way to this node was found after it was pushed
                total_expansions += 1
                if rec:
                    # IDS can expand millions of times: only build a record when one will be kept
                    if (rec.expansions + 1) % rec.stride == 0 or len(rec.steps) < MAX_DETAIL_STEPS:
                        link = parent[current]
                        rec.visit(current, link[0] if link else None, depth=depth, limit=limit)
                    else:
                        rec.expansions += 1

                if current == target:
                    found_path = self._reconstruct(target, parent)
                    target_depth = limit
                    break

                if depth < limit:
                    child_depth = depth + 1
                    for nxt, edge_id in roads_from(current):
                        if child_depth < best_depth.get(nxt, INF):
                            best_depth[nxt] = child_depth
                            parent[nxt] = (current, edge_id)
                            stack.append((nxt, child_depth))
                            if rec and len(rec.steps) < MAX_DETAIL_STEPS:
                                rec.discover(nxt, current, edge_id, depth=child_depth, limit=limit)

                if total_expansions % 4096 == 0 and time.perf_counter() - t0 > time_budget_s:
                    budget_exceeded = True
                    break

            # Each round reaches every node the earlier rounds reached, so this is the unique count
            expanded_nodes.update(best_depth)

            if found_path is not None or budget_exceeded:
                break

        found = found_path is not None
        path, edge_path = found_path if found else ([], [])
        return self._finish("Iterative Deepening (IDS / IDDFS)", "ids", found, path, edge_path,
                            len(expanded_nodes), t0, rec,
                            depthReached=target_depth if found else limit,
                            totalExpansionsAllDepths=total_expansions,
                            budgetExceeded=budget_exceeded,
                            timeBudgetS=time_budget_s)

    def run_benchmark(self, start, target, ids_budget_s: float = 6.0) -> List[Dict[str, Any]]:
        return [
            self.run_astar(start, target),
            self.run_dijkstra(start, target),
            self.run_gbfs(start, target),
            self.run_bidirectional(start, target),
            self.run_ids(start, target, time_budget_s=ids_budget_s),
            self.run_bfs(start, target),
            self.run_dfs(start, target),
        ]
