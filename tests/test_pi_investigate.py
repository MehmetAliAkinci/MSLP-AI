import argparse
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pi4
from rpi import pi_investigate as inv
from rpi import pi_investigate_bench as bench
from rpi import pi_physical_agent as pa
from rpi import pi_state as st
from rpi.pi_memory import Memory

READERS = SimpleNamespace(metrics=lambda: {"MemAvailable_KiB": 2 << 20, "temp_C": 50})


class FakeLLM:
    enabled, label = True, "fake"

    def __init__(self, *replies, clock=None, cost=0):
        self.replies, self.calls, self.seen, self.clock, self.cost = list(replies), [], [], clock, cost

    def choose(self, messages, options):
        if self.clock:
            self.clock[0] += self.cost
        self.calls.append({"latency_s": 1.0, "ok": True})
        self.seen.append((messages[-1]["content"], list(options)))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class InvestigationTests(unittest.TestCase):
    def setUp(self):
        self.clock = [0.0]

    def agent(self, llm, memory=None, probes=None, **world):
        return inv.Investigator(st.Board(lambda: self.clock[0]), READERS, memory, llm, emit=lambda s: None,
                                probes=probes or bench.SimProbes(**world))

    def test_every_case_is_solved_by_the_rules_without_a_false_confirmation(self):
        for case in bench.DEV + bench.TEST:
            row = bench.run(case, READERS, bench.NoLLM(), "rules")
            self.assertEqual(row["false_confirmation"], [], row)
            self.assertTrue(row["correct"], row)
            self.assertLessEqual(len(row["tests"]), inv.MAX_EXPERIMENTS)

    def test_no_order_of_tests_confirms_something_false(self):
        import random
        for seed in range(60):
            for case in bench.DEV + bench.TEST:
                row = bench.run(case, READERS, bench.NoLLM(), "random", random.Random(seed))
                self.assertEqual(row["false_confirmation"], [], row)

    def test_tests_only_affect_their_declared_hypotheses(self):
        for x in inv.EXPERIMENTS.values():
            self.assertTrue(set(x.tests) <= set(inv.HYPOTHESES))
            self.assertTrue(hasattr(inv.Probes, x.probe))
        undeclared = set(inv.NEXT_STEP) - set(inv.HYPOTHESES)
        self.assertEqual(undeclared, set())

    def test_qwen_choice_changes_the_path(self):
        llm = FakeLLM("lens_covered", "long_exposure")
        log = self.agent(llm, frame=bench.DARK, long=bench.LONG_BLACK).handle("The lens may be covered")
        self.assertEqual([s["test"] for s in log["steps"]], ["long_exposure"])
        self.assertEqual(log["steps"][0]["baseline"], "auto_frame")
        self.assertEqual((log["conclusion"]["level"], log["conclusion"]["causes"]), ("supported", ["lens_covered"]))
        self.assertIn("not confirmed", log["answer"])

    def test_measurement_overrules_a_wrong_hypothesis(self):
        llm = FakeLLM("lens_covered", "auto_frame")
        log = self.agent(llm, frame=bench.DARK, long=bench.LONG_DIM).handle("Somebody covered the lens")
        self.assertEqual(log["conclusion"]["causes"], ["low_light"])
        self.assertEqual(log["hypotheses"]["lens_covered"], "contradicted")

    def test_unusable_proposals_are_recorded_and_replaced(self):
        llm = FakeLLM("tag_missing")
        log = self.agent(llm).handle("Why are UWB ranges missing?")
        rejected = [(d["proposal"], d["reason"]) for d in log["decisions"] if not d["accepted"]]
        self.assertEqual(rejected[0], ("tag_missing", "already settled by evidence"))
        self.assertEqual(log["steps"][0]["selected_by"], "rules (Qwen rejected)")
        self.assertEqual(log["conclusion"]["causes"], ["no_anchors"])

    def test_model_failure_still_finishes(self):
        log = self.agent(FakeLLM(OSError("gone"), OSError("gone"), OSError("gone"))).handle("Why are UWB ranges missing?")
        self.assertEqual((log["outcome"], log["conclusion"]["causes"]), ("ANSWERED", ["no_anchors"]))

    def test_no_model_call_when_there_is_no_choice(self):
        llm = FakeLLM()
        log = self.agent(llm, tag=False).handle("Why are UWB ranges missing?")
        self.assertEqual((log["tests"], llm.calls, log["conclusion"]["causes"]), (0, [], ["tag_missing"]))

    def test_independent_checks_do_not_use_the_model(self):
        llm = FakeLLM()
        log = self.agent(llm, frame=bench.BUSY).handle("The camera failed. Which sensing capabilities remain?")
        self.assertEqual((log["problem"], llm.calls), ("capabilities", []))
        self.assertEqual(log["hypotheses"], {"camera_usable": "contradicted", "imu_usable": "confirmed", "uwb_usable": "contradicted"})

    def test_unclear_report_is_interpreted_by_the_model(self):
        llm = FakeLLM("camera", "low_light", "auto_frame")
        log = self.agent(llm, frame=bench.DARK, long=bench.LONG_DIM).handle("Everything I photograph comes out black")
        self.assertEqual((log["problem"], log["problem_source"], log["conclusion"]["causes"]), ("camera", "Qwen", ["low_light"]))
        self.assertIn("translucent", log["answer"])

    def test_failed_measurement_is_not_evidence(self):
        class Broken(bench.SimProbes):
            def imu(self):
                raise OSError("bus")
            imu_windows = imu
        log = self.agent(bench.NoLLM(), probes=Broken()).handle("Can I trust the IMU?")
        self.assertEqual((log["outcome"], log["conclusion"]["causes"]), ("INCOMPLETE", []))
        self.assertEqual(set(log["hypotheses"].values()), {"unknown"})

    def test_unplugging_during_the_investigation_drops_the_evidence(self):
        class Unplugged(bench.SimProbes):
            def uwb_windows(self):
                self.tag = False
                return super().uwb_windows()
        probes = Unplugged(uwb=bench.ranges(4))
        log = self.agent(bench.NoLLM(), probes=probes).handle("Why are UWB ranges missing?")
        self.assertEqual(log["conclusion"]["causes"], ["tag_missing"])
        self.assertNotIn("ranges_ok", log["conclusion"]["confirmed"])

    def test_old_evidence_does_not_count(self):
        case = inv.Case("camera", lambda: self.clock[0])
        case.add("auto_frame", "camera", inv.judge_frame(bench.NORMAL)[1])
        self.assertEqual(case.statuses()["camera_normal"], "confirmed")
        self.clock[0] = inv.MAX_EVIDENCE_AGE_S + 1
        self.assertEqual(case.statuses()["camera_normal"], "unknown")

    def test_conflicting_decisive_evidence_is_unknown(self):
        case = inv.Case("uwb", lambda: 0)
        case.add("uwb_listen", "uwb", inv.judge_uwb(bench.ranges(4))[1])
        case.add("uwb_survey", "uwb", inv.judge_survey([bench.NO_RANGE] * 3)[1])
        self.assertEqual(case.statuses()["no_anchors"], "unknown")

    def test_change_request_is_refused(self):
        llm = FakeLLM()
        log = self.agent(llm).handle("Calibrate the IMU")
        self.assertEqual((log["problem"], log["tests"], llm.calls), ("unsupported", 0, []))

    def test_investigation_is_stored_apart_from_agent_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(Path(tmp) / "m.sqlite3")
            log = self.agent(bench.NoLLM(), memory=memory).handle("Why are UWB ranges missing?")
            self.assertEqual(memory.history(), [])
            row = memory.db.execute("SELECT question, record FROM investigations WHERE id=?", (log["id"],)).fetchone()
            self.assertIn("no_anchors", row["record"])
            memory.close()

    def test_scene_detail_ignores_noise_and_sees_structure(self):
        noise = bytes((i * 7919) % 8 for i in range(460800))
        split = (b"\x05" * 320 + b"\x64" * 320) * 480 + bytes(153600)
        self.assertLess(inv.scene_detail(noise)["block_std"], 1)
        self.assertGreater(inv.scene_detail(split)["block_std"], inv.STRUCTURE_STD)

    def test_long_exposure_failures(self):
        probes = inv.Probes(READERS, None)
        for code, err, status in ((1, b"Pipeline handler in use", "BUSY"), (1, b"other", "CAMERA_ERROR"), (0, b"", "UNEXPECTED_SIZE")):
            self.assertEqual(probes.long_frame(lambda *a, **k: SimpleNamespace(returncode=code, stderr=err, stdout=b""))["status"], status)

    def test_reply_is_limited_to_registered_names(self):
        sent = {}
        llm = inv.InvestigationLLM(http=None, url="http://x")
        with patch.object(llm, "post", side_effect=lambda path, body: sent.update(body) or
                          {"choices": [{"message": {"content": "rm -rf"}}]}):
            with self.assertRaises(ValueError):
                llm.choose([{"role": "user", "content": "hi"}], ["auto_frame"])
        self.assertEqual(sent["grammar"], 'root ::= "auto_frame"')


class LauncherTests(unittest.TestCase):
    def test_flags_and_package(self):
        args = argparse.Namespace(ask=["a b"], cycles=0, no_llm=False, threads=3, investigate=True, fault_bench=None)
        self.assertEqual(pi4.agent_flags(args), "--investigate --ask 'a b'")
        with patch("pi4.subprocess.check_output") as tar:
            pi4.package(agent=True)
        self.assertIn("rpi/pi_investigate.py", tar.call_args.args[0])

    def test_fast_agent_prompt_cache_is_unchanged(self):
        self.assertEqual((pa.LLM.system, pa.LLM.context, pa.LLM.cache_name), (pa.SYSTEM, 1024, "intent"))


if __name__ == "__main__":
    unittest.main()
