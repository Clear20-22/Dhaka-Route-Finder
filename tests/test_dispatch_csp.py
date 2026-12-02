"""
LAB 2 unit tests: the three ways to decide who goes where (run:  python3 -m unittest discover -s tests -v)

    greedy  : most urgent incident first, nearest free units
    optimal : minimum-cost flow
    csp     : backtracking + MRV + LCV + forward checking + branch & bound

The CSP and the min-cost flow must find the same smallest total (priority x minutes, plus
priority x UNMET_PENALTY_MIN for every needed unit nobody covers). Small random cases are also
checked against brute force (every possible plan).
"""
import itertools
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from backend.dispatch import UNMET_PENALTY_MIN, assign_csp, assign_greedy, assign_optimal  # noqa: E402


def plan_cost(flow, demands, weights, cost):
    total = 0.0
    for i, row in enumerate(flow):
        got = 0
        for s, units in row.items():
            total += weights[i] * cost[i][s] * units
            got += units
        total += weights[i] * UNMET_PENALTY_MIN * (demands[i] - got)
    return total


def valid(flow, caps, demands, cost):
    used = [0] * len(caps)
    for i, row in enumerate(flow):
        if sum(row.values()) > demands[i]:
            return False
        for s, units in row.items():
            if s not in cost[i]:
                return False
            used[s] += units
    return all(u <= c for u, c in zip(used, caps))


def brute_force(caps, demands, weights, cost):
    """Every station (or nobody) for every needed unit - the smallest total of the valid plans."""
    none = len(caps)
    slots = [i for i, d in enumerate(demands) for _ in range(d)]
    best = float("inf")
    for choice in itertools.product(*[list(cost[i]) + [none] for i in slots]):
        used = [0] * len(caps)
        total = 0.0
        for i, s in zip(slots, choice):
            if s == none:
                total += weights[i] * UNMET_PENALTY_MIN
            else:
                used[s] += 1
                total += weights[i] * cost[i][s]
        if all(u <= c for u, c in zip(used, caps)):
            best = min(best, total)
    return best


class CspDispatchTest(unittest.TestCase):
    def test_csp_undoes_greedy_choice(self):
        # Two robberies (priority 1), one police unit at each station.
        #        S1  S2
        #   A     5   6
        #   B     7  30      greedy: A-S1, B-S2 = 35     best: A-S2, B-S1 = 13
        caps, demands, weights = [1, 1], [1, 1], [1.0, 1.0]
        cost = [{0: 5.0, 1: 6.0}, {0: 7.0, 1: 30.0}]
        self.assertEqual(plan_cost(assign_greedy(caps, demands, weights, cost), demands, weights, cost), 35.0)
        stats = {}
        flow = assign_csp(caps, demands, weights, cost, stats)
        self.assertEqual(flow, [{1: 1}, {0: 1}])
        self.assertEqual(plan_cost(flow, demands, weights, cost), 13.0)
        self.assertTrue(stats["complete"])
        self.assertGreater(stats["boundPrunes"], 0)

    def test_short_of_units_the_urgent_incident_gets_it(self):
        # One fire unit. A: big fire, priority 9, 10 min away. B: small fire, priority 3, 5 min away.
        caps, demands, weights = [1], [1, 1], [9.0, 3.0]
        cost = [{0: 10.0}, {0: 5.0}]
        flow = assign_csp(caps, demands, weights, cost)
        self.assertEqual(flow, [{0: 1}, {}])            # A gets the unit, B waits
        self.assertEqual(flow, assign_optimal(caps, demands, weights, cost))

    def test_capacity_and_forward_checking(self):
        # Station 0 is near both incidents but has 2 units for 3 needs
        caps, demands, weights = [2, 3], [2, 1], [6.0, 9.0]
        cost = [{0: 2.0, 1: 9.0}, {0: 1.0, 1: 4.0}]
        stats = {}
        flow = assign_csp(caps, demands, weights, cost, stats)
        self.assertTrue(valid(flow, caps, demands, cost))
        self.assertAlmostEqual(plan_cost(flow, demands, weights, cost), brute_force(caps, demands, weights, cost))
        self.assertGreater(stats["fcRemovals"], 0)

    def test_nothing_to_decide(self):
        stats = {}
        self.assertEqual(assign_csp([2], [0, 0], [3.0, 1.0], [{0: 1.0}, {0: 2.0}], stats), [{}, {}])
        self.assertEqual(stats["variables"], 0)

    def test_random_cases_match_brute_force_and_min_cost_flow(self):
        rng = random.Random(7)
        for _ in range(300):
            n_st, n_inc = rng.randint(1, 4), rng.randint(1, 3)
            caps = [rng.randint(0, 2) for _ in range(n_st)]
            demands = [rng.randint(0, 2) for _ in range(n_inc)]
            weights = [float(rng.choice([1, 2, 3, 4, 6, 9])) for _ in range(n_inc)]
            cost = [{s: float(rng.randint(1, 40)) for s in range(n_st) if rng.random() < 0.8}
                    for _ in range(n_inc)]
            stats = {}
            csp = assign_csp(caps, demands, weights, cost, stats)
            opt = assign_optimal(caps, demands, weights, cost)
            best = brute_force(caps, demands, weights, cost)
            self.assertTrue(stats["complete"])
            self.assertTrue(valid(csp, caps, demands, cost))
            self.assertAlmostEqual(plan_cost(csp, demands, weights, cost), best, places=6)
            self.assertAlmostEqual(plan_cost(opt, demands, weights, cost), best, places=6)
            self.assertLessEqual(best, plan_cost(assign_greedy(caps, demands, weights, cost),
                                                 demands, weights, cost) + 1e-6)

    def test_larger_cases_match_min_cost_flow(self):
        rng = random.Random(11)
        for _ in range(40):
            n_st, n_inc = rng.randint(3, 8), rng.randint(2, 5)
            caps = [rng.randint(0, 3) for _ in range(n_st)]
            demands = [rng.randint(1, 3) for _ in range(n_inc)]
            weights = [float(rng.choice([1, 2, 3, 4, 6, 9])) for _ in range(n_inc)]
            cost = [{s: round(rng.uniform(1, 30), 2) for s in range(n_st)} for _ in range(n_inc)]
            stats = {}
            csp = assign_csp(caps, demands, weights, cost, stats)
            opt = assign_optimal(caps, demands, weights, cost)
            self.assertTrue(valid(csp, caps, demands, cost))
            if stats["complete"]:
                self.assertAlmostEqual(plan_cost(csp, demands, weights, cost),
                                       plan_cost(opt, demands, weights, cost), places=4)


if __name__ == "__main__":
    unittest.main()
