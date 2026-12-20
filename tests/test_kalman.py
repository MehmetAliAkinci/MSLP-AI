import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from engineering import datasets, experiments, filters, providers, solutions, tools


def estimate(text, rows):
    return solutions.estimate(solutions.parse(text), rows, solutions.Now(9999))


class FilterTests(unittest.TestCase):
    def test_scalar_update_and_irregular_sampling(self):
        first = solutions.Row(0, (0., 2.))
        for t, gain in [(20, 2 / 3), (40, 3 / 4)]:
            rows = [first, solutions.Row(t, (1., 1.))]
            for method in ("kalman", "adaptive_kalman"):
                result = estimate(f"{method}(1, history)", rows)
                self.assertAlmostEqual(result[0], gain)
                self.assertAlmostEqual(result[1], 2 - gain)

    def test_adaptive_measurement_variance(self):
        rows = [solutions.Row(0, (0.,)), solutions.Row(20, (10.,), 10., 2)]
        self.assertAlmostEqual(estimate("adaptive_kalman(1, history)", rows)[0], 20 / 52)
        self.assertAlmostEqual(estimate("kalman(1, history)", rows)[0], 20 / 3)

    def test_limits_and_invalid_history(self):
        for text in ("kalman(0, history)", "adaptive_kalman(101, history)", "kalman(1, zero)"):
            with self.assertRaises(solutions.Invalid):
                solutions.parse(text)
        first = solutions.Row(0, (3.,), 0)
        for candidate in filters.candidates():
            text = candidate["solution"]
            self.assertEqual(estimate(text, [first]), (3.,))
            self.assertIsNone(estimate(text, [first, first]))
            self.assertIsNone(estimate(text, [solutions.Row(0, (1.,), n=0)]))


class SelectionTests(unittest.TestCase):
    def run_search(self, reply=None, change_final=False):
        rows = [solutions.Row(20 * i, (math.sin(i / 10),), 1 + i % 3, 100) for i in range(120)]
        if change_final:
            rows[90:] = [solutions.Row(r.t, (99999.,), 99999., 1, 99999.) for r in rows[90:]]
        data = datasets.Dataset("gyro_bias", "SYNTHETIC", "fixture", {}, rows)
        llm = SimpleNamespace(enabled=True, label="stub", ask_json=Mock(return_value=reply))
        pool = [providers.OnDemandPi(llm, lambda: "1.7")] if reply is not None else []
        ctx = SimpleNamespace(dataset=lambda q: data, router=providers.Router(pool),
                              goal={"constraints": {"horizon_s": 600}, "id": 1,
                                    "budget": {"solutions": 26, "used": 0}},
                              store=SimpleNamespace(final_used_until=lambda *a: None),
                              evidence=lambda key: {"known_good": []}, evaluator=experiments.Local,
                              progress=lambda msg: None)
        result = tools.develop(ctx, "gyro_bias")
        return result, llm.ask_json.call_args

    def test_grid_without_model(self):
        result, call = self.run_search()
        self.assertIsNone(call)
        self.assertEqual(result["source"], "SYNTHETIC")
        self.assertLessEqual(len(result["table"]), 26)
        self.assertEqual({r["solution"] for r in result["table"] if r["origin"] == "grid"},
                         {r["solution"] for r in filters.candidates()})

    def test_pi_hint_and_withheld_rows(self):
        first, call = self.run_search({"hint": "variable_noise"})
        second, other_call = self.run_search({"hint": "variable_noise"}, True)
        self.assertIsNotNone(call)
        self.assertEqual(call, other_call)
        self.assertEqual(first["winner"], second["winner"])
        self.assertIn("adaptive_kalman(0.03, history)",
                      [r["solution"] for r in first["table"] if r["origin"] == "model"])

    def test_invalid_hint_falls_back(self):
        result, _ = self.run_search({"hint": ["invalid"]})
        self.assertEqual(result["model"]["proposals"], 0)
        self.assertTrue(any(r["origin"] == "grid" for r in result["table"]))
