"""
LAB 3 unit tests on a tiny hand-made road graph (run:  python3 -m unittest discover -s tests -v)

        1 ------- 3          start = 0, goal = 5
       / \\         \\         top route 0-1-3-5 is clear; the bottom route 0-2-4-5 is jammed and flooded;
      0   \\         5        the rungs 1-2 and 3-4 give detours when the adversary blocks a road
       \\   \\       /
        2 ------- 4
"""
import heapq
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from backend.algorithms import alphabeta, mcts, minimax              # noqa: E402
from backend.adversarial import (CONFIG, INF, Action, EdgeAttributes, RoadNetwork, RoutingGame, World,  # noqa: E402
                                 edge_cost)

COORDS = [(23.700, 90.400), (23.702, 90.402), (23.698, 90.402), (23.702, 90.406), (23.698, 90.406),
          (23.700, 90.408)]
ROADS = [(0, 1), (1, 3), (3, 5), (0, 2), (2, 4), (4, 5), (1, 2), (3, 4)]


def straight_km(a, b):
    (la1, lo1), (la2, lo2) = COORDS[a], COORDS[b]
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def tiny_world(cfg):
    net = RoadNetwork("tiny", list(range(6)), [c[0] for c in COORDS], [c[1] for c in COORDS],
                      [u for u, _ in ROADS], [v for _, v in ROADS],
                      [straight_km(u, v) * 1.05 for u, v in ROADS],          # roads a bit longer than straight
                      ["residential"] * len(ROADS), [1] * len(ROADS), [30.0] * len(ROADS), [""] * len(ROADS),
                      [[list(COORDS[u]), list(COORDS[v])] for u, v in ROADS], list(range(len(ROADS))))
    # the bottom route is jammed and flooded: the top route is clearly the better first move
    attrs = EdgeAttributes(congestion=[0.2, 0.2, 0.2, 1.0, 1.0, 1.0, 0.1, 0.1],
                           waterlogging=[0.0, 0.1, 0.0, 0.9, 0.9, 0.9, 0.0, 0.0],
                           damage=[0.0, 0.0, 0.0, 0.5, 0.5, 0.5, 0.0, 0.0], safety=[0.9] * 8, blocked=[False] * 8)
    return World(net, attrs, goal=5, cfg=cfg)


def dijkstra_cost(world, start, ov):
    """Reference shortest path under an overlay, from scratch (no heuristic, no cache)."""
    dist, heap = {start: 0.0}, [(0.0, start)]
    while heap:
        d, x = heapq.heappop(heap)
        if x == world.goal:
            return d
        if d > dist[x]:
            continue
        for y, r in world.net.adj[x]:
            c = world.cost(r, ov)
            if d + c < dist.get(y, INF):
                dist[y] = d + c
                heapq.heappush(heap, (d + c, y))
    return INF


class TinyGraphTests(unittest.TestCase):
    def setUp(self):
        # no cooldown and budget 2, so the adversary is busy even in a shallow tree
        self.cfg = dict(CONFIG, budget=2, disruption_cooldown=1, top_k=4)
        self.world = tiny_world(self.cfg)
        self.game = RoutingGame(self.world, self.cfg)
        self.root = self.game.initial_state(0)

    def test_cost_function_formula(self):
        cfg = self.cfg
        self.assertAlmostEqual(edge_cost(2.0, (0.5, 0.25, 0.1, 0.6, False), cfg),
                               2.0 * (1 + 1.5 * 0.5 + 2.0 * 0.25 + 3.0 * 0.1 + 1.0 * 0.4))
        self.assertAlmostEqual(edge_cost(1.0, (0, 0, 0, 0.1, False), cfg), 1.0 * (1 + 0.9 + 2.0))  # hard penalty
        self.assertEqual(edge_cost(1.0, (0, 0, 0, 1.0, True), cfg), INF)

    def test_minimax_equals_alphabeta(self):
        for depth in range(1, 7):
            mm = minimax(self.game, self.root, depth)
            ab = alphabeta(self.game, self.root, depth)
            self.assertEqual(mm.value, ab.value, f"depth {depth}")
            self.assertEqual(mm.best_action, ab.best_action, f"depth {depth}")
            self.assertLessEqual(ab.nodes_visited, mm.nodes_visited)

    def test_alphabeta_prunes_at_depth_3_and_more(self):
        for depth in (3, 4, 5):
            ab = alphabeta(self.game, self.root, depth)
            self.assertGreater(ab.nodes_pruned, 0, f"depth {depth}")

    def test_mcts_finds_the_optimal_first_move(self):
        best = alphabeta(self.game, self.root, 8).best_action      # deep enough to solve the tiny game
        result = mcts(self.game, self.root, n_simulations=3000, seed=7)
        self.assertEqual(result.best_action, best)
        self.assertEqual(result.n_simulations, 3000)
        self.assertGreater(result.max_tree_depth, 2)
        self.assertEqual(sum(result.nodes_per_depth.values()), result.tree_size)

    def test_heuristic_is_exact_under_overlays(self):
        w = self.world
        lie = w.changed(w.empty, 4, (0.0, 0.0, 0.0, 1.0, False))          # false info: road 2-4 looks perfect
        block = w.changed(w.empty, 1, (0.2, 0.1, 0.0, 0.9, True))          # road 1-3 blocked
        for ov in (w.empty, lie, block, w.changed(lie, 1, (0.2, 0.1, 0.0, 0.9, True))):
            for node in range(6):
                self.assertAlmostEqual(w.plan(node, ov).cost, dijkstra_cost(w, node, ov))

    def test_false_info_changes_only_the_perceived_layer(self):
        state = self.game.apply(self.root, Action("move", 3, 2))          # MAX drives 0 -> 2, MIN to move
        after = self.game.apply(state, Action("false_info", 4))
        self.assertIn(4, after.perceived.data)
        self.assertNotIn(4, after.true.data)
        self.assertEqual(after.budget, state.budget - 1)
        revealed = self.game.reveal(after)                                 # at node 2 the truth about 2-4 shows
        self.assertNotIn(4, revealed.perceived.data)

    def test_block_only_when_goal_stays_reachable(self):
        state = self.game.apply(self.root, Action("move", 0, 1))          # at node 1, MIN to move
        for a in self.game.min_actions(state):
            if a.kind == "block":
                after = self.game.apply(state, a)
                self.assertLess(self.game.remaining(after).cost, INF)


if __name__ == "__main__":
    unittest.main()
