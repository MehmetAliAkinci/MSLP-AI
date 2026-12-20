"""Engineering core tests. All sensor data here is SYNTHETIC, with a known true bias."""
import base64
import json
import math
import random
import sqlite3
import struct
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pc_compute
from rpi import pi_record
from rpi import pi_state
from engineering import datasets, experiments as ex, providers as pr, solutions as sol
from engineering.core import Core
from engineering.registry import Registry, Tool, Wait
from engineering.resources import Governor
from engineering.store import Store

NOW = 1_800_000_000


def rows(n=240, bias=lambda i, t: (1.0, .05, -1.1), noise=.023, seed=3, temp=lambda i: 26.0, start=NOW):
    rng = random.Random(seed)
    return [sol.Row(start + 20 * i, tuple(b + rng.gauss(0, noise / math.sqrt(3)) for b in bias(i, temp(i))), noise * 11, 122, temp(i)) for i in range(n)]


class Solutions(unittest.TestCase):
    def test_round_trip_and_values(self):
        data = rows(30, noise=0)
        for text in (*ex.SEEDS, ex.INCUMBENT, "blend(0.5, mean(history), ema(900, quiet(0.5, history)))"):
            tree = sol.parse(text)
            self.assertEqual(sol.canonical(sol.render(tree)), sol.render(tree))
            for a, b in zip(sol.estimate(tree, data, sol.Now(data[-1].t, 26.0)), (1.0, .05, -1.1)):
                self.assertAlmostEqual(a, b, 9)

    def test_untrusted_text_is_rejected(self):
        for bad in ("__import__('os').system('x')", "mean(history); exit", "mean", "history", "last(5, history)", "mean(last(0, history))",
                    "mean(last(2.5, history))", "mean(last(9999, history))", "eval(history)", "", None, 7, ["mean"], "mean(history) mean(history)",
                    "mean(" * 200, "ema(nan, history)", "ema(1e9, history)", "ema(-5, history)", "blend(0.5, history, history)",
                    "mean(" + "inlier(3, " * 12 + "history" + ")" * 13):
            with self.assertRaises(sol.Invalid, msg=str(bad)):
                sol.parse(bad)

    def test_mutations_stay_inside_the_language(self):
        rng, tree = random.Random(1), sol.parse(ex.INCUMBENT)
        seen = set()
        for _ in range(500):
            child = sol.mutate(tree, rng, sol.parse("mean(history)"))
            if child:
                self.assertEqual(sol.parse(sol.render(child)), child)
                seen.add(sol.render(child))
                tree = child
        self.assertGreater(len(seen), 200)

    def test_outliers_and_temperature(self):
        data = rows(60, bias=lambda i, t: (.1 * t, 0, 0), noise=.001, temp=lambda i: 20 + i / 10)
        out = sol.estimate(sol.parse("mean(temp_adjust(1, history))"), data, sol.Now(NOW, 30.0))
        self.assertAlmostEqual(out[0], 3.0, 2)
        data = rows(40, noise=.01)
        data[10] = sol.Row(data[10].t, (50, 50, 50), 5, 122, 26)
        self.assertLess(abs(sol.estimate(sol.parse("huber(1.5, history)"), data, sol.Now(NOW))[0] - 1), .02)
        self.assertLess(abs(sol.estimate(sol.parse("mean(inlier(4, history))"), data, sol.Now(NOW))[0] - 1), .02)
        self.assertGreater(abs(sol.estimate(sol.parse("mean(history)"), data, sol.Now(NOW))[0] - 1), 1)


class Experiments(unittest.TestCase):
    def develop(self, data, **kw):
        out = ex.develop(data, 120, kw.pop("budget", 40), **kw)
        return out, ex.confirm(data, out["winner"], out["incumbent"], 120, out["developed_until"])

    def test_constant_bias_prefers_averaging(self):
        out, test = self.develop(rows(400))
        self.assertEqual(test["verdict"], "IMPROVED")
        self.assertAlmostEqual(test["metrics"][test["winner"]]["rms"], .023, 2)
        self.assertAlmostEqual(test["window_noise_floor"], .023, 2)

    def test_temperature_effect_is_found(self):
        drift = lambda i: 26 + 4 * math.sin(i / 25)
        out, test = self.develop(rows(500, bias=lambda i, t: (1 + .1 * (t - 26), 0, 0), temp=drift))
        self.assertIn("temp_adjust", out["winner"])
        self.assertEqual(test["verdict"], "IMPROVED")
        self.assertLess(test["metrics"][out["winner"]]["rms"], .03)

    def test_equal_methods_are_not_called_an_improvement(self):
        """Incumbent already optimal: false improvement claims must be rare."""
        claims = 0
        for seed in range(12):
            data = rows(240, seed=seed)
            out = ex.develop(data, 120, 30, seed, incumbent="mean(history)")
            claims += ex.confirm(data, out["winner"], out["incumbent"], 120, out["developed_until"])["verdict"] == "IMPROVED"
        self.assertEqual(claims, 0)

    def test_no_future_or_final_data_reaches_development(self):
        data = rows(240)
        seen = []
        class Spy(ex.Local):
            def evaluate(self, visible, targets, horizon, texts):
                seen.append(visible[-1].t)
                return super().evaluate(visible, targets, horizon, texts)
        out = ex.develop(data, 120, 30, compute=Spy())
        self.assertLess(max(seen), out["periods"]["final"][0])
        self.assertLessEqual(max(seen), out["developed_until"])
        # Poisoned final rows must not change the choice.
        cut = next(i for i, r in enumerate(data) if r.t > out["developed_until"])
        bad = data[:cut] + [sol.Row(r.t, (99, 99, 99), r.s, r.n, 99) for r in data[cut:]]
        poisoned = ex.develop(bad, 120, 30)
        strip = lambda t: [{k: v for k, v in r.items() if k != "cpu_ms"} for r in t]
        self.assertEqual(strip(poisoned["table"]), strip(out["table"]))
        self.assertEqual(poisoned["winner"], out["winner"])
        for i in (50, 239):
            self.assertLessEqual(ex.history(data, i, 120)[-1].t, data[i].t - 120)

    def test_close_simple_solutions_reach_selection(self):
        for seed in (1, 2, 3):
            out = ex.develop(rows(400, seed=seed), 120, 60, seed)
            ranked = [r for r in out["table"] if r["development_rms"] is not None and r["solution"] != out["incumbent"]]
            close = [r for r in ranked if r["development_rms"] <= ranked[0]["development_rms"] * 1.02]
            simplest = min(close, key=lambda r: (r["size"], r["development_rms"]))
            self.assertIn("selection_rms", simplest)

    def test_final_test_always_has_a_challenger(self):
        data = rows(90, noise=.04)
        out = ex.develop(data, 120, 40)
        self.assertNotIn(out["winner"], (out["incumbent"], "zero"))
        self.assertIn(out["incumbent"], [r["solution"] for r in out["table"] if "selection_rms" in r])

    def test_final_period_is_used_once(self):
        data = rows(240)
        last = data[-1].t
        with self.assertRaises(ex.Insufficient):
            ex.split(data, 120, last)
        more = data + rows(30, start=last + 20, seed=9)
        parts = ex.split(more, 120, last)
        self.assertGreater(more[parts["final"][0]].t, last)

    def test_invalid_proposals_are_recorded_and_reproducible(self):
        bad = lambda board: [{"solution": "os.remove(history)", "why": "x"}, {"solution": None}, {"solution": "ema(700, history)", "origin": "model"}]
        a, b = (ex.develop(rows(240), 120, 30, 5, bad) for _ in range(2))
        self.assertEqual(len([r for r in a["rejected"] if r["origin"] == "model"]), 2)
        self.assertIn("ema(700, history)", [r["solution"] for r in a["table"]])
        strip = lambda t: [{k: v for k, v in r.items() if k != "cpu_ms"} for r in t]
        self.assertEqual(strip(a["table"]), strip(b["table"]))

    def test_too_little_or_disordered_data(self):
        for data in (rows(30), rows(90)[::-1], rows(85)):
            with self.assertRaises(ex.Insufficient):
                ex.split(data, 1200)


def recording(folder, count=40, config=(0, 0, 0, 0, 0, 1, 0), name="imu-1.jsonl", start=1_800_000_000, tilt=0, source="REAL_SENSOR"):
    rng = random.Random(2)
    lines = [json.dumps({"kind": "header", "source": source})]
    for w in range(count):
        raw = b"".join(pi_record.FRAME.pack(i * 200, 0, tilt, 16384, 3339, 131 + rng.randint(-20, 20), 0, -131) for i in range(50))
        lines.append(json.dumps({"kind": "window", "status": "RECORDED", "utc": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(start + 20 * w)), "elapsed_s": 1.0,
                                 "n": 50, "config": list(config), "accel_range_g": 2, "gyro_range_dps": 250, "raw": base64.b64encode(raw).decode()}))
    (Path(folder) / name).write_text("\n".join(lines) + "\n", encoding="ascii")


class Data(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_configuration_change_move_and_damage(self):
        recording(self.dir, 10)
        recording(self.dir, 12, (0, 3, 0, 0, 0, 1, 0), "imu-2.jsonl", 1_800_001_000)
        recording(self.dir, 14, (0, 3, 0, 0, 0, 1, 0), "imu-3.jsonl", 1_800_002_000, tilt=2000)
        with (self.dir / "imu-3.jsonl").open("a") as f:
            f.write('{"kind":"window","status":"RECORDED","utc":"2026')  # power loss during a write
        d = datasets.from_recordings(self.dir, "gyro_bias")
        self.assertEqual(len(d.rows), 14)
        self.assertEqual(d.rejected, {"older configuration": 10, "before the device moved": 12, "damaged line": 1})
        self.assertAlmostEqual(d.rows[0].v[2], -1)
        self.assertEqual(d.profile["registers"][1], 3)

    def test_empty_folder(self):
        self.assertEqual(datasets.best(self.dir, "gyro_bias").rows, [])

    def test_prefers_untouched_source(self):
        (self.dir / "recordings").mkdir()
        recording(self.dir / "recordings", 100)
        db = sqlite3.connect(self.dir / "missions.sqlite3")
        db.execute("CREATE TABLE observations(id INTEGER PRIMARY KEY,name,utc,state,result,session)")
        w = {"gyro_mean_dps": [1, 0, -1], "gyro_scatter_dps": .3, "reads": 50, "sensor": "MPU6500", "accel_range_g": 2, "gyro_range_dps": 250}
        with db:
            for i in range(85):
                db.execute("INSERT INTO observations(name,utc,state,result) VALUES('imu',?,'QUIET_WINDOW',?)",
                           (time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(1_800_000_000 + 20 * i)), json.dumps(w)))
        db.close()
        self.assertEqual(datasets.best(self.dir, "gyro_bias").label, "recorder files")
        used = lambda label: 1_900_000_000 if label == "recorder files" else None
        self.assertEqual(datasets.best(self.dir, "gyro_bias", used).label, "assistant monitor")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.inventory = {"i2c_nodes": ["i2c-1"], "usb": [{"vendor": "1366", "product_id": "0105"}]}
        self.readers = SimpleNamespace(inventory=lambda: self.inventory, uwb=Mock(return_value={"status": "T2_NO_VALID_RANGES", "t2_packets": 20}))
        self.data = datasets.Dataset("gyro_bias", "REAL_SENSOR", "test", {"sensor": "T"}, rows(400, start=time.time() - 8000))
        self.reading = (3000, 45, 10)
        self.cancel = lambda: None
        self.samples = Mock()

    def core(self, **kw):
        from rpi import pi_assistant
        c = Core(self.dir, self.readers, pi_state.Board(), emit=lambda t: None, read=lambda: self.reading, policy=pi_assistant.policy,
                 check_cancel=lambda: self.cancel(), request_samples=self.samples, **kw)
        c.dataset = lambda q: self.data
        self.addCleanup(c.close)
        return c


class Objectives(Base):
    def test_end_to_end_improvement(self):
        c = self.core()
        goal, message = c.create("Reduce the gyro bias error held for 2 minutes")
        self.assertEqual(goal["constraints"]["horizon_s"], 120)
        c.run()
        g = c.store.goal(goal["id"])
        self.assertEqual(g["state"], "COMPLETED", c.summary(g))
        self.assertTrue(all(x["met"] for x in g["success_criteria"]))
        self.readers.uwb.assert_not_called()
        self.assertIn("It has not been applied to any device", Path(g["report"]).read_text(encoding="utf8"))
        self.assertTrue(c.store.recall("gyro_bias", {"sensor": "T"}, "solution")[0]["validated"])
        self.assertFalse(c.store.recall("gyro_bias", {"sensor": "other"}, "solution")[0]["applies"])
        self.assertIn("COMPLETED", c.command("objectives"))

    def test_recheck_uses_only_later_data_and_can_withdraw(self):
        start = time.time() - 12000
        everything = rows(600, start=start)
        self.data.rows = everything[:400]
        c = self.core()
        c.create("improve gyro bias for 2 minutes")
        c.run()
        g = c.store.goals()[0]
        first, winner = g["evidence"]["validation:gyro_bias"]["value"], g["evidence"]["solution:gyro_bias"]["value"]["winner"]
        self.assertEqual(g["state"], "COMPLETED")
        c.command("recheck objective 1")
        c.run()
        self.assertEqual(c.store.goals()[0]["state"], "WAITING_FOR_DATA")
        # The bias jumps, so an estimator built on long history fails its later test.
        self.data.rows = everything[:400] + [sol.Row(r.t, (r.v[0] + .3, *r.v[1:]), r.s, r.n, r.temp) for r in everything[400:]]
        g = c.store.goals()[0]
        g["due"] = 0
        c.store.save(g)
        c.run()
        g = c.store.goals()[0]
        second = g["evidence"]["validation:gyro_bias"]["value"]
        self.assertEqual(second["winner"], winner)
        self.assertGreater(second["period"][0], first["period"][1])
        self.assertEqual(g["state"], "FAILED")
        self.assertFalse(c.store.recall("gyro_bias", kind="solution"))
        self.assertTrue(c.store.recall("gyro_bias", kind="withdrawn"))

    def test_synthetic_data_cannot_meet_the_real_data_criterion(self):
        self.data.source = "SYNTHETIC"
        c = self.core()
        c.create("Reduce the gyro bias error held for 2 minutes")
        c.run()
        g = c.store.goals()[0]
        self.assertNotEqual(g["state"], "COMPLETED")
        self.assertFalse(c.store.recall("gyro_bias")[0]["validated"])

    def test_localization_reports_blockers_and_does_not_loop(self):
        c = self.core()
        c.create("Improve the standalone localization performance of this device using the available hardware.")
        c.run()
        g = c.store.goals()[0]
        self.assertEqual(g["state"], "BLOCKED")
        self.assertIn("T2_PACKETS_NO_USABLE_RANGES", " ".join(g["blockers"]))
        self.assertEqual(self.readers.uwb.call_count, 1)
        self.assertIn("validation:gyro_bias", g["evidence"])
        self.assertIsNone(c.due(time.time() + 1e6))

    def test_missing_uwb_does_not_stop_imu_work(self):
        self.inventory = {"i2c_nodes": ["i2c-1"], "usb": []}
        c = self.core()
        c.create("improve localization")
        c.run()
        g = c.store.goals()[0]
        self.assertEqual(g["state"], "BLOCKED")
        self.assertIn("not available", g["blocked"]["uwb"])
        self.assertIn("validation:gyro_bias", g["evidence"])
        self.readers.uwb.assert_not_called()

    def test_missing_capability_and_refusals(self):
        c = self.core()
        goal, _ = c.create("evaluate wheel encoder odometry")
        c.run()
        self.assertEqual(c.store.goal(goal["id"])["state"], "BLOCKED")
        self.assertEqual(goal["missing_capabilities"], ["wheel_encoder"])
        for text in ("move the robot and calibrate the gyro", "apply the gyro bias", "write the gyro bias to the registers", "spin up the gyro", "write a poem about rivers", "tune it"):
            self.assertIsNone(c.create(text)[0], text)

    def test_not_enough_data_waits_and_asks_for_samples(self):
        self.data.rows = self.data.rows[:20]
        c = self.core()
        c.create("evaluate gyro bias")
        c.run()
        g = c.store.goals()[0]
        self.assertEqual(g["state"], "WAITING_FOR_DATA")
        self.assertIsNone(c.due())
        self.samples.assert_called()

    def test_second_round_needs_new_data(self):
        c, original = self.core(), ex.confirm
        try:
            ex.confirm = lambda *a, **k: {**original(*a, **k), "verdict": "NO_MEASURABLE_IMPROVEMENT", "recommended": ex.INCUMBENT}
            c.create("improve gyro bias for 2 minutes")
            c.run()
        finally:
            ex.confirm = original
        g = c.store.goals()[0]
        self.assertEqual(g["state"], "WAITING_FOR_DATA")
        self.assertEqual(g["budget"]["used"], 1)
        self.assertIn("untouched", g["waiting_for"])
        self.assertTrue(c.store.recall(kind="rejected"))

    def test_resource_pressure_and_recovery(self):
        c = self.core()
        c.create("evaluate gyro bias for 2 minutes")
        for self.reading in ((300, 45, 10), (3000, 85, 10), (3000, 45, 97)):
            c.governor.current = None
            g = c.step(c.store.goals()[0])
            self.assertEqual(g["state"], "WAITING_FOR_CONDITIONS")
            self.assertFalse(g["evidence"])
        self.reading = (3000, 45, 10)
        c.governor.current = None
        g = c.step(c.store.goals()[0])
        self.assertTrue(g["evidence"])

    def test_cancel_and_restart(self):
        c = self.core()
        c.create("evaluate gyro bias for 2 minutes")
        class Cancelled(RuntimeError):
            pass
        def stop():
            raise Cancelled()
        for _ in range(3):
            c.step()
        self.cancel = stop
        with self.assertRaises(Cancelled):
            c.step()
        self.assertEqual(c.store.experiments(1)[0]["status"], "CANCELLED")
        self.assertIsNone(c.due())
        self.cancel = lambda: None
        # Simulated power loss in the middle of an experiment.
        g = c.store.goals()[0]
        c.store.begin(g["id"], "develop_solution", "gyro_bias", {})
        g.update(running={"tool": "develop_solution", "evidence": "solution:gyro_bias", "utc": "x"}, state="DEVELOPING_SOLUTION")
        c.store.save(g)
        again = self.core()
        self.assertEqual(again.store.experiments(1)[0]["status"], "INTERRUPTED")
        g = again.store.goals()[0]
        self.assertEqual((g["state"], g["running"] if "running" in g else None), ("PLANNING", None))
        again.run()
        self.assertEqual(again.store.goals()[0]["state"], "COMPLETED")

    def test_pause_stop_retry_duplicates_and_limit(self):
        c = self.core()
        goal, _ = c.create("evaluate gyro bias for 2 minutes")
        same, message = c.create("Evaluate gyro bias for 2 minutes")
        self.assertEqual(same["id"], goal["id"])
        self.assertIn("PAUSED", c.command("pause objective 1"))
        self.assertEqual(c.run(), 0)
        self.assertIn("does not apply", c.command("pause objective 1"))
        c.command("resume objective 1")
        self.assertIsNotNone(c.due())
        self.assertIn("STOPPED", c.command("stop objective 1"))
        self.assertIsNone(c.due())
        c.command("retry objective 1")
        c.run()
        self.assertEqual(c.store.goal(1)["state"], "COMPLETED")
        for i in range(8):
            c.create(f"evaluate gyro bias for {i + 3} minutes")
        self.assertEqual(len(c.active()), 5)

    def test_goals_take_turns(self):
        c = self.core()
        c.create("evaluate gyro bias for 2 minutes")
        c.create("check uwb ranging")
        self.assertNotEqual(c.step()["id"], c.step()["id"])

    def test_configuration_change_blocks_the_final_test(self):
        c = self.core()
        c.create("evaluate gyro bias for 2 minutes")
        for _ in range(4):
            c.step()
        self.data = datasets.Dataset("gyro_bias", "REAL_SENSOR", "test", {"sensor": "T", "gyro_range_dps": 500}, self.data.rows)
        c.run()
        g = c.store.goals()[0]
        for _ in range(3):
            g["due"] = 0
            c.store.save(g)
            c.run()
            g = c.store.goals()[0]
        self.assertEqual(g["state"], "BLOCKED")
        self.assertIn("configuration", g["blocked"]["validation:gyro_bias"])

    def test_database_lock_is_waited_for(self):
        c = self.core()
        other = sqlite3.connect(self.dir / "engineering.sqlite3")
        other.execute("BEGIN IMMEDIATE")
        c.store.db.execute("PRAGMA busy_timeout=50")
        with self.assertRaises(sqlite3.OperationalError):
            c.create("evaluate gyro bias")
        other.rollback()
        other.close()
        self.assertIsNotNone(c.create("evaluate gyro bias")[0])


class Tools(unittest.TestCase):
    def tool(self, name="a", provides="a", run=lambda c, q: {"x": 1}, **kw):
        return Tool(name, "", provides, run, ("x",), **kw)

    def test_plan_outcomes_and_permissions(self):
        r = Registry([self.tool(), self.tool("b", "b:*", needs=("a",))])
        self.assertEqual(r.plan(["b:q", "zzz"]), (["a", "b:q"], ["zzz"]))
        ctx = SimpleNamespace()
        run = lambda **kw: Registry().execute(self.tool(**kw), ctx, "q")["outcome"]
        def fail(exc):
            def f(c, q):
                raise exc
            return f
        self.assertEqual(run(), "OK")
        self.assertEqual(run(run=lambda c, q: {}), "INVALID_OUTPUT")
        self.assertEqual(run(run=fail(OSError("bus"))), "FAILED")
        self.assertEqual(run(run=fail(TimeoutError())), "TIMEOUT")
        self.assertEqual(run(preconditions=lambda c, q: "no sensor"), "BLOCKED")
        self.assertEqual(run(inputs={"quantity": ("other",)}), "REFUSED")
        self.assertEqual(run(validate=lambda o: "wrong"), "INVALID_OUTPUT")
        with self.assertRaises(Wait):
            run(run=fail(Wait("later")))
        with self.assertRaises(ValueError):
            r.register(self.tool("motor", "motor", permission="actuate"))
        with self.assertRaises(ValueError):
            r.register(self.tool())

    def test_governor_hysteresis(self):
        clock, reading = [0], ["1.7"]
        g = Governor(lambda: reading[0], lambda r: r, hold_s=30, clock=lambda: clock[0])
        self.assertEqual(g.tier(), "1.7")
        reading[0] = "wait"
        self.assertEqual(g.tier(), "wait")
        reading[0] = "1.7"
        for clock[0], want in ((1, "wait"), (20, "wait"), (32, "1.7")):
            self.assertEqual(g.tier(), want)
        reading[0] = "rules"
        g.tier()
        for t in range(40, 100, 10):  # flapping never raises the level
            clock[0], reading[0] = t, "1.7" if t % 20 else "rules"
            self.assertEqual(g.tier(), "rules")


class Mock4B(pr.Provider):
    name, location, capability = "mock-4b", "Windows PC", 2

    def __init__(self, reply=None, exc=None, ok=True):
        self.reply, self.exc, self.ok, self.calls = reply, exc, ok, 0

    def ready(self):
        return self.ok, "mock"

    def ask(self, *args):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.reply


class Models(Base):
    def test_router_prefers_capability_and_falls_back(self):
        small, big = Mock4B({"a": 1}), Mock4B({"a": 2})
        small.capability, small.location, small.expected_s = 1, "Raspberry Pi", {"propose": 5}
        r = pr.Router([small, big])
        self.assertIs(r.choose("propose")[0], big)
        big.ok = False
        self.assertIsNone(r.choose("propose")[0])
        self.assertIs(r.choose("interpret")[0], small)
        small.expected_s = {"interpret": 500}
        self.assertIsNone(r.choose("interpret")[0])
        for exc in (OSError("gone"), ValueError("bad json"), KeyError("x"), RuntimeError("guard")):
            self.assertIsNone(pr.Router([Mock4B(exc=exc)]).ask("propose", [], {}, 5)[0])
        self.assertIsNone(pr.Router([Mock4B(["not", "object"])]).ask("propose", [], {}, 5)[0])

    def test_only_loopback_endpoints(self):
        for url in ("http://example.com", "https://127.0.0.1", "http://100.67.1.1:11434", "file:///etc/passwd"):
            with self.assertRaises(ValueError):
                pr.OpenAICompatible(url, "m")

    def test_http_backends_against_a_stand_in_server(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        seen, text = [], ['{"topic": "uwb"}']
        class Fake(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send({"data": [{"id": "m"}], "models": [{"name": "m"}]})
            def do_POST(self):
                seen.append((self.path, self.headers.get("Authorization"), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send({"choices": [{"message": {"content": text[0]}}], "message": {"content": text[0]}})
            def send(self, body):
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            def log_message(self, *a):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        for p in (pr.OpenAICompatible(url, "m", token="t"), pr.Ollama(url, "m")):
            text[0] = '{"topic": "uwb"}'
            self.assertTrue(p.ready()[0])
            self.assertEqual(pr.Router([p]).ask("interpret", [{"role": "user", "content": "x"}], {"type": "object"}, 20)[0], {"topic": "uwb"})
            text[0] = '{"topic": "uw'  # reply cut off
            self.assertIsNone(pr.Router([p]).ask("interpret", [], {}, 20)[0])
            p.model = "missing"
            self.assertFalse(p.ready()[0])
        self.assertEqual(seen[0][:2], ("/v1/chat/completions", "Bearer t"))
        self.assertFalse(seen[-1][2]["think"])
        self.assertFalse(pr.OpenAICompatible("http://127.0.0.1:9", "m").ready()[0])

    def test_pi_model_call_gets_enough_time_and_restores_the_limit(self):
        from rpi import pi_assistant
        llm, seen = pi_assistant.AdaptiveLLM(self.dir, None, {}), []
        usual = llm.timeout
        def post(path, body):
            seen.append(llm.timeout)
            return {"choices": [{"message": {"content": '{"topic": "uwb"}'}}]}
        llm.post, llm.infer = post, lambda invoke, stage: invoke()
        self.assertEqual(llm.ask_json([], {}, 20), {"topic": "uwb"})
        self.assertGreaterEqual(seen[0], 150)
        self.assertEqual(llm.timeout, usual)

    def test_model_interprets_unfamiliar_objectives_within_bounds(self):
        good = Mock4B({"topic": "gyroscope"})
        c = self.core(providers=[good])
        goal, _ = c.create("The heading slowly turns when nobody touches the box. Find out how well we can correct that.")
        self.assertEqual(goal["wanted"], ["validation:gyro_bias"])
        self.assertEqual(c.store.model_calls()[0]["provider"], "mock-4b")
        for reply in ({"topic": "unsupported"}, {"topic": "rm -rf"}, {"topic": ["gyroscope"]}, {}):
            good.reply = reply
            self.assertIsNone(c.create("Summarise the news please " + str(reply)[:9])[0])

    def test_invalid_model_proposals_do_not_stop_development(self):
        for reply in ({"solutions": [{"solution": "open('/etc/passwd')", "why": "x"}, "text", None]}, {"solutions": "none"}, {}):
            self.data.rows = rows(400, start=time.time() - 8000)
            c = self.core(providers=[Mock4B(reply)])
            c.create("evaluate gyro bias for 2 minutes " + str(len(str(reply))))
            c.run()
            self.assertIn(c.store.goals()[0]["state"], ("COMPLETED", "WAITING_FOR_DATA"))


class PC(Base):
    def serve(self, **kw):
        runtime = SimpleNamespace(MODEL_DIR=self.dir, MODEL="qwen3:4b", URL="http://127.0.0.1:9", start=Mock(return_value=Mock(poll=lambda: None)), stop=Mock(), request=Mock())
        helper = pc_compute.Helper(**{"load": lambda: 10, "card": lambda: (0, 6000), "runtime": runtime, "provider": Mock4B({"topics": ["uwb"]}), **kw})
        server, link = pc_compute.serve(helper)
        self.addCleanup(pc_compute.close, server)
        return helper, link

    def test_authentication_and_limits(self):
        _, link = self.serve()
        url = f"http://127.0.0.1:{link['port']}"
        def status(path, body=None, token=link["token"]):
            try:
                pr.call(url + path, body, token)
                return 200
            except urllib.error.HTTPError as e:
                e.close()
                return e.code
        self.assertEqual(status("/health"), 200)
        self.assertEqual(status("/health", token="wrong"), 401)
        self.assertEqual(status("/health", token=None), 401)
        self.assertEqual(status("/evaluate", {}, "wrong"), 401)
        self.assertEqual(status("/api/pull", {}), 404)
        self.assertEqual(status("/chat", {"messages": [], "schema": {}, "max_tokens": 5}), 400)
        self.assertEqual(status("/chat", {"messages": [{"role": "user", "content": "x"}], "schema": {}, "max_tokens": 99999}), 400)
        good = {"rows": [[1, [1, 2, 3], .1, 5, None]], "targets": [0], "horizon_s": 10, "solutions": ["import os"]}
        self.assertEqual(status("/evaluate", good), 400)
        self.assertEqual(status("/evaluate", {**good, "solutions": ["zero"], "targets": [5]}), 400)

    def test_remote_results_equal_local_results(self):
        _, link = self.serve()
        data, targets = rows(120), list(range(60, 120))
        remote = pr.Evaluator(pr.PairedPC(lambda: link), ex.Local(name="Pi"))
        remote.WORTH = 0
        out = remote.evaluate(data, targets, 120, list(ex.SEEDS))
        local = ex.Local().evaluate(data, targets, 120, list(ex.SEEDS))
        self.assertIn("Windows PC", remote.name)
        for k in local:
            self.assertEqual(out[k]["errors"], local[k]["errors"])

    def test_disconnected_or_busy_pc(self):
        helper, link = self.serve()
        data, targets = rows(120), list(range(60, 120))
        for make in (lambda: None, lambda: {"port": 9, "token": "x"}):
            e = pr.Evaluator(pr.PairedPC(make), ex.Local(name="Pi"))
            e.WORTH = 0
            self.assertEqual(len(e.evaluate(data, targets, 120, ["zero"])["zero"]["errors"]), 60)
            self.assertEqual(e.name, "Pi (1 evaluations)")
        pc = pr.PairedPC(lambda: link)
        self.assertEqual(pc.ready("evaluate"), (True, "answering"))
        self.assertFalse(pc.ready()[0])  # model files are missing in this test
        helper.card, helper.last = (lambda: (90, 100)), time.monotonic()
        pc.failed()
        self.assertTrue(pc.ready("evaluate")[0])  # load from its own last request
        helper.last = -1e9
        pc.failed()
        self.assertIn("GPU load", pc.ready("evaluate")[1])
        helper.load = lambda: 99
        pc.failed()
        self.assertIn("CPU load", pc.ready("evaluate")[1])

    def test_lost_connection_during_a_job(self):
        pc = Mock(location="Windows PC", ready=lambda need: (True, ""), evaluate=Mock(side_effect=ConnectionResetError()))
        e = pr.Evaluator(pc, ex.Local(name="Pi"))
        e.WORTH = 0
        self.assertTrue(e.evaluate(rows(60), [50], 120, ["zero"])["zero"]["errors"])


class Persistence(Base):
    def test_findings_are_not_duplicated(self):
        s = Store(self.dir / "s.sqlite3")
        self.addCleanup(s.close)
        for _ in range(3):
            s.remember("limitation", None, None, "No anchors", True, {}, {})
        self.assertEqual(len(s.recall()), 1)


class Assistant(unittest.TestCase):
    """The existing assistant with the core attached."""

    def setUp(self):
        from tests import test_pi_assistant
        self.case = test_pi_assistant.Missions()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.hardware()
        self.w = self.case.worker
        (self.case.root / "recordings").mkdir()
        recording(self.case.root / "recordings", 160, start=int(time.time()) - 3200)
        core = self.w.attach_core(self.case.root)
        self.addCleanup(core.close)

    def answer(self):
        return self.w.agent.live.snapshot()["answer"]

    def test_commands_schedule_and_existing_goals(self):
        self.w.command("objective evaluate the gyro bias for 2 minutes")
        self.assertIn("accepted", self.answer())
        self.assertEqual(self.w.due(), "continue objective")
        self.w.command("priority")
        self.assertIsNone(self.w.due())
        self.w.command("continue objective")
        self.assertIn("Paused", self.answer())
        self.w.command("resume")
        for _ in range(12):
            self.w.tick()
        self.assertEqual(self.w.agent.live.snapshot()["goal"], "evaluate the gyro bias for 2 minutes")
        self.w.command("objectives")
        self.assertIn("COMPLETED", self.answer())
        self.assertIsNone(self.w.due())
        self.w.command("goal uwb")
        self.assertEqual(self.w.planner.g["state"], "BLOCKED")
        self.w.command("goal turn the motors on")
        self.assertIn("Not accepted", self.answer())
        core = self.w.agent.live.snapshot()["core"]
        self.assertTrue(any("test" in e for e in core["experiments"]))

    def test_dashboard_sees_the_pc_come_and_go(self):
        from rpi import pi_dashboard
        link = [None]
        self.w.core.close()
        self.addCleanup(self.w.attach_core(self.case.root, lambda: link[0]).close)
        server = pi_dashboard.serve(self.w.agent.live, self.case.agent.memory, 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def paired():
            with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/api/state") as res:
                return json.load(res)["core"]["pc"]["paired"]
        self.assertFalse(paired())
        link[0] = {"port": 9, "token": "x"}
        self.assertTrue(paired())

    def test_sensor_tasks_come_before_objectives(self):
        self.w.command("objective evaluate gyro bias")
        with self.w.db:
            self.w.db.execute("INSERT INTO missions VALUES('imu',0)")
        self.assertEqual(self.w.due(), "imu")

    def test_deployment_includes_every_engineering_file(self):
        import io
        import tarfile
        import pi4
        with tarfile.open(fileobj=io.BytesIO(pi4.add_file(pi4.package(agent=True), "pc_link.json", b"{}"))) as tar:
            names = set(tar.getnames())
            self.assertEqual(tar.getmember("pc_link.json").mode, 0o600)
        self.assertLessEqual({"engineering/" + p.name for p in (pi4.pi.ROOT / "engineering").glob("*.py")} | {"rpi/pi_record.py", "rpi/pi_assistant.py"}, names)
        self.assertNotIn("pc_compute.py", names)

    def test_dashboard_permits_only_bounded_text(self):
        from rpi.pi_activity import permitted
        for good in ("goal imu", "pause objective 3", "objective reduce gyro drift"):
            self.assertTrue(permitted(good))
        for bad in ("", None, "q", "objective", "objective x\ny and more", "status; reboot", "pause objective x", "objective " + "a" * 400):
            self.assertFalse(permitted(bad))


if __name__ == "__main__":
    unittest.main()
