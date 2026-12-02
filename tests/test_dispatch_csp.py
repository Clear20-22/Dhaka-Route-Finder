"""
LAB 2 unit tests: the ways to decide who goes where (run:  python3 -m unittest discover -s tests -v)

    greedy        : most urgent incident first, nearest free units
    optimal       : minimum-cost flow
    csp_plain     : plain backtracking (no heuristics, no inference, no bound)
    csp           : backtracking + MRV + degree + LCV + forward checking + branch & bound
    csp_mac       : the same with MAC (AC-3 after every assignment)
    min_conflicts : local search

The backtracking CSP solvers and the min-cost flow must find the same smallest total (priority x
minutes, plus priority x UNMET_PENALTY_MIN for every needed unit nobody covers). Small random cases
are also checked against brute force (every possible plan). Min-conflicts must always return a
valid plan, never better than the optimum (it proves nothing, so it may be worse).
"""
import itertools
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from backend.dispatch import (UNMET_PENALTY_MIN, assign_csp, assign_csp_mac, assign_csp_plain,  # noqa: E402
                              assign_greedy, assign_min_conflicts, assign_optimal)

EXACT_SOLVERS = {"csp_plain": assign_csp_plain, "csp": assign_csp, "csp_mac": assign_csp_mac}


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
        self.assertGreater(stats["removals"], 0)

    def test_nothing_to_decide(self):
        stats = {}
        self.assertEqual(assign_csp([2], [0, 0], [3.0, 1.0], [{0: 1.0}, {0: 2.0}], stats), [{}, {}])
        self.assertEqual(stats["variables"], 0)

    def test_plain_backtracking_is_the_baseline(self):
        # Same answer as the full CSP, but no heuristics, no inference, no bound: more values tried
        caps, demands, weights = [2, 3], [2, 1], [6.0, 9.0]
        cost = [{0: 2.0, 1: 9.0}, {0: 1.0, 1: 4.0}]
        plain, full = {}, {}
        flow = assign_csp_plain(caps, demands, weights, cost, plain)
        assign_csp(caps, demands, weights, cost, full)
        self.assertAlmostEqual(plan_cost(flow, demands, weights, cost), brute_force(caps, demands, weights, cost))
        self.assertTrue(plain["complete"])
        self.assertEqual(plain["boundPrunes"], 0)
        self.assertEqual(plain["removals"], 0)
        self.assertGreater(plain["rejected"], 0)          # broken constraints found only when reached
        self.assertGreater(plain["nodes"], full["nodes"])

    def test_degree_heuristic_breaks_mrv_ties(self):
        # Both incidents' units have 3 values left (MRV tie). Incident B has 2 units, so its units
        # are in more constraints (the symmetry constraint with each other) -> degree decides.
        caps, demands, weights = [1, 1, 1], [1, 2], [1.0, 1.0]
        cost = [{0: 3.0, 1: 9.0}, {0: 4.0, 2: 9.0}]
        stats = {}
        flow = assign_csp(caps, demands, weights, cost, stats)
        self.assertGreater(stats["degreeTieBreaks"], 0)
        self.assertAlmostEqual(plan_cost(flow, demands, weights, cost), brute_force(caps, demands, weights, cost))

    def test_mac_prunes_more_than_forward_checking(self):
        # AC-3 keeps propagating after the neighbours of the assigned variable: fewer values tried
        caps, demands, weights = [1, 1], [1, 2], [1.0, 3.0]
        cost = [{0: 17.0, 1: 6.0}, {0: 12.0, 1: 13.0}]
        fc, mac = {}, {}
        a = assign_csp(caps, demands, weights, cost, fc)
        b = assign_csp_mac(caps, demands, weights, cost, mac)
        best = brute_force(caps, demands, weights, cost)
        self.assertAlmostEqual(plan_cost(a, demands, weights, cost), best)
        self.assertAlmostEqual(plan_cost(b, demands, weights, cost), best)
        self.assertGreater(mac["arcRevisions"], 0)
        self.assertLess(mac["nodes"], fc["nodes"])

    def test_min_conflicts_repairs_the_greedy_trap(self):
        # The case greedy gets wrong (35): random restarts let min-conflicts find 13
        caps, demands, weights = [1, 1], [1, 1], [1.0, 1.0]
        cost = [{0: 5.0, 1: 6.0}, {0: 7.0, 1: 30.0}]
        stats = {}
        flow = assign_min_conflicts(caps, demands, weights, cost, stats)
        self.assertEqual(plan_cost(flow, demands, weights, cost), 13.0)
        self.assertGreater(stats["steps"], 0)
        self.assertGreater(stats["solutions"], 0)
        self.assertFalse(stats["complete"])               # local search proves nothing

    def test_random_cases_match_brute_force_and_min_cost_flow(self):
        rng = random.Random(7)
        for _ in range(300):
            n_st, n_inc = rng.randint(1, 4), rng.randint(1, 3)
            caps = [rng.randint(0, 2) for _ in range(n_st)]
            demands = [rng.randint(0, 2) for _ in range(n_inc)]
            weights = [float(rng.choice([1, 2, 3, 4, 6, 9])) for _ in range(n_inc)]
            cost = [{s: float(rng.randint(1, 40)) for s in range(n_st) if rng.random() < 0.8}
                    for _ in range(n_inc)]
            opt = assign_optimal(caps, demands, weights, cost)
            best = brute_force(caps, demands, weights, cost)
            self.assertAlmostEqual(plan_cost(opt, demands, weights, cost), best, places=6)
            for name, solver in EXACT_SOLVERS.items():
                stats = {}
                flow = solver(caps, demands, weights, cost, stats)
                self.assertTrue(stats["complete"], name)
                self.assertTrue(valid(flow, caps, demands, cost), name)
                self.assertAlmostEqual(plan_cost(flow, demands, weights, cost), best, places=6, msg=name)
            local = assign_min_conflicts(caps, demands, weights, cost)
            self.assertTrue(valid(local, caps, demands, cost))
            self.assertGreaterEqual(plan_cost(local, demands, weights, cost), best - 1e-6)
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
            opt_cost = plan_cost(assign_optimal(caps, demands, weights, cost), demands, weights, cost)
            for name, solver in {**EXACT_SOLVERS, "min_conflicts": assign_min_conflicts}.items():
                stats = {}
                flow = solver(caps, demands, weights, cost, stats)
                self.assertTrue(valid(flow, caps, demands, cost), name)
                self.assertGreaterEqual(plan_cost(flow, demands, weights, cost), opt_cost - 1e-4, name)
                if stats["complete"]:
                    self.assertAlmostEqual(plan_cost(flow, demands, weights, cost), opt_cost, places=4, msg=name)

if __name__ == "__main__":
    unittest.main()
