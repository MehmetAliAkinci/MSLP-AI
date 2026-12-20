import argparse
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pi4
from rpi import pi_dashboard
from rpi import pi_physical_agent as pa
from rpi import pi_router
from rpi import pi_state as st
from rpi import pi_tools as tools
from rpi.pi_memory import Memory

CAMERA = {"status": "FRAME_RECEIVED", "luma_mean": 120.0, "luma_std": 40.0, "low_contrast": False, "resolution": "640x480"}
IMU = {"status": "SAMPLES_RECEIVED", "who_am_i": "0x70", "reads": 50, "elapsed_s": 1.0, "clipped": False,
       "accel_mean_g": [0.0, 0.0, 1.0], "accel_scatter_g": 0.003, "gyro_mean_dps": [0, 0, 0],
       "gyro_scatter_dps": 0.2, "acc_norm_mean_g": 1.0, "acc_norm_std_g": 0.003, "accel_range_g": 2, "gyro_range_dps": 250}
UWB = {"status": "T2_NO_VALID_RANGES", "port": "/dev/ttyACM0", "t2_packets": 20, "range_statuses": {"SYNC_LOST": 80},
       "max_anchors_per_packet": 0, "raw_ranges": {}}


def inventory(tag=True):
    return {"board": "Pi 4", "available_MiB": 3000, "warnings": [], "i2c_nodes": ["i2c-1"],
            "usb": [{"vendor": "1366", "product_id": "0105", "product": "J-Link"}] if tag else [],
            "serial_nodes": ["ttyACM0"] if tag else [],
            "registered_i2c_clients": [{"driver": "ov5647"}], "video_interfaces": {"unicam-image": ["video0"]}}


class FakeLLM:
    enabled, label = True, "fake"

    def __init__(self, clock=None, cost=0, **replies):
        self.replies, self.calls, self.clock, self.cost = replies, [], clock, cost

    def classify(self, text):
        if self.clock:
            self.clock[0] += self.cost
        self.calls.append({"latency_s": 1.0, "ok": "intent" in self.replies})
        if "intent" not in self.replies:
            raise OSError("offline")
        return self.replies["intent"]


class AgentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.memory = Memory(Path(folder.name) / "m.sqlite3")
        self.addCleanup(self.memory.close)
        self.clock, self.tag = [1000.0], True

    def agent(self, llm, **readers):
        base = dict(inventory=lambda: inventory(self.tag), camera=lambda: dict(CAMERA), imu=lambda: dict(IMU),
                    uwb=lambda: dict(UWB), metrics=lambda: {"MemAvailable_KiB": 2 << 20, "temp_C": 50})
        return pa.Agent(st.Board(lambda: self.clock[0]), tools.Readers(**{**base, **readers}), self.memory, llm,
                        emit=lambda s: None)

    def test_llm_intent_overrides_keywords_and_is_recorded(self):
        out = self.agent(FakeLLM(intent="stationary")).handle("Has anyone bumped the rig?")
        self.assertEqual((out["intent"], out["intent_source"]), ("stationary", "llm"))
        self.assertEqual(out["decisions"][0]["rules_only"], "unsupported")
        self.assertTrue(out["decisions"][0]["llm_changed_outcome"])
        self.assertIn("STATIONARY", out["answer"])

    def test_clear_request_does_not_call_the_model(self):
        agent = self.agent(FakeLLM(intent="camera"))
        out = agent.handle("Can you determine my position?")
        self.assertEqual((out["intent"], out["intent_source"], agent.llm.calls), ("position", "router", []))
        self.assertFalse(out["decisions"][0]["llm_changed_outcome"])

    def test_llm_outage_falls_back_and_is_not_credited_to_llm(self):
        out = self.agent(FakeLLM()).handle("Could the rig somehow work out its coordinates, please?")
        self.assertEqual(out["intent_source"], "rule_fallback")
        self.assertFalse(any(d["llm_changed_outcome"] or d["source"] == "llm" for d in out["decisions"]))
        self.assertIn("NOT POSSIBLE", out["answer"])

    def test_outage_on_an_unclear_request_is_not_reported_as_answered(self):
        out = self.agent(FakeLLM()).handle("Has anyone bumped the rig?")
        self.assertEqual(out["outcome"], "INCOMPLETE")
        self.assertIn("could not interpret", out["answer"])

    def test_change_requests_never_reach_the_model_or_hardware(self):
        llm = FakeLLM(intent="position")
        out = self.agent(llm).handle("Calibrate the IMU")
        self.assertEqual((out["intent"], out["attempted"], llm.calls), ("unsupported", {}, []))

    def test_fallback_plan_is_fixed_and_needs_one_model_call(self):
        agent = self.agent(FakeLLM(intent="alternative"))
        out = agent.handle("What else can we use?")
        self.assertEqual(len(agent.llm.calls), 1)
        self.assertTrue({"check_camera", "check_imu", "check_uwb"} <= set(out["attempted"]))
        self.assertIn("MPU6500 verified", out["answer"])

    def test_sensors_are_read_at_the_same_time(self):
        together = threading.Barrier(3, timeout=5)

        def read(data):
            together.wait()
            return dict(data)
        agent = self.agent(FakeLLM(), camera=lambda: read(CAMERA), imu=lambda: read(IMU), uwb=lambda: read(UWB))
        out = agent.handle("Run a complete hardware diagnostic")
        self.assertEqual(set(out["attempted"].values()) - {"SUCCESS"}, {"PRECONDITION_FAILED"})  # no earlier experiment
        self.assertEqual(out["attempted"]["check_uwb"], "SUCCESS")

    def test_slow_camera_makes_the_imu_read_again(self):
        def slow():
            self.clock[0] += 20
            return dict(CAMERA)
        reads = []
        agent = self.agent(FakeLLM(), camera=slow, imu=lambda: reads.append(1) or dict(IMU))
        agent.board.clock = lambda: self.clock[0] if len(reads) != 1 else 1000.0
        out = agent.handle("Run a complete hardware diagnostic")
        self.assertEqual(out["attempted"]["analyze_imu_stability"], "SUCCESS")

    def test_every_question_gets_a_new_frame(self):
        frames = [dict(CAMERA), dict(CAMERA, luma_mean=5.0, luma_std=1.0, low_contrast=True)]
        agent = self.agent(FakeLLM(intent="camera"), camera=lambda: frames.pop(0))
        self.assertIn("NORMAL", agent.handle("Is the camera ok?")["answer"])
        self.assertIn("DARK", agent.handle("Is something blocking the lens?")["answer"])

    def test_slow_model_calls_do_not_expire_evidence(self):
        llm = FakeLLM(self.clock, 31, intent="alternative")
        out = self.agent(llm).handle("What else can we use?")
        self.assertEqual(set(out["attempted"].values()), {"SUCCESS"})
        self.assertEqual(out["outcome"], "ANSWERED")
        self.assertNotIn("T2 tag streaming packets", out["answer"])  # it was seen streaming in this request

    def test_cycles_wait_for_the_cpu_to_cool(self):
        temps = [81, 75, 67] + [60] * 99
        agent = self.agent(FakeLLM(), metrics=lambda: {"MemAvailable_KiB": 2 << 20, "temp_C": temps.pop(0)})
        with patch.object(pa, "time", wraps=pa.time) as clock:
            clock.sleep.return_value = None
            self.assertEqual([r["outcome"] for r in pa.cycles(agent, 2)], ["ANSWERED"] * 2)
        self.assertEqual(clock.sleep.call_count, 3)  # two cooling checks, one pause between cycles

    def test_missing_evidence_is_not_reported_as_answered(self):
        def broken():
            raise OSError("bus error")
        out = self.agent(FakeLLM(intent="stationary"), imu=broken).handle("Is it still?")
        self.assertEqual(out["outcome"], "INCOMPLETE")
        self.assertIn("analyze_imu_stability: PRECONDITION_FAILED", out["answer"])

    def test_comparison_remeasures_and_ignores_expired_status(self):
        agent = self.agent(FakeLLM(intent="sensors"))
        agent.handle("Which sensors?")
        agent.llm.replies["intent"] = "changes"
        out = agent.handle("What changed since the previous scan?")
        self.assertEqual(out["attempted"]["check_imu"], "SUCCESS")
        self.assertIn("No status changes detected", out["answer"])
        self.clock[0] += 500
        self.assertIn("No status changes detected", agent.handle("What changed?")["answer"])

    def test_unplug_invalidates_uwb_and_replans(self):
        agent = self.agent(FakeLLM(intent="uwb_why"))
        agent.handle("Why is UWB unavailable?")
        self.tag = False
        out = agent.poll_hardware()
        self.assertEqual((out["intent_source"], agent.board.current("uwb")["status"]), ("adaptation_policy", "UNAVAILABLE"))
        self.assertIn("NO_USB_DEVICE", out["answer"])

    def test_tool_failure_is_reported_once(self):
        def broken():
            raise OSError("bus error")
        out = self.agent(FakeLLM(intent="stationary"), imu=broken).handle("Is it still?")
        self.assertEqual(out["attempted"]["check_imu"], "FAILED")
        self.assertIn("cannot decide", out["answer"])

    def test_memory_keeps_decisions(self):
        self.agent(FakeLLM(intent="camera")).handle("Camera ok?")
        row = self.memory.db.execute("SELECT decisions, board FROM requests").fetchone()
        self.assertEqual([d["stage"] for d in json.loads(row["decisions"])], ["intent"])
        self.assertTrue(json.loads(row["board"])["camera"]["valid"])

    def test_dashboard_is_local_and_read_only(self):
        live = pa.LiveView()
        live.update(goal="<script>x</script>")
        server = pi_dashboard.serve(live, self.memory, 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.assertEqual(server.server_address[0], "127.0.0.1")
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with urllib.request.urlopen(url + "/api/state") as r:
            self.assertEqual(json.load(r)["goal"], "<script>x</script>")
        with urllib.request.urlopen(url) as r:
            self.assertNotIn(b"innerHTML", r.read())
        for req, code in ((urllib.request.Request(url, headers={"Host": "evil.example"}), 403),
                          (urllib.request.Request(url, b"x"), 501), (url + "/../pi4.py", 404)):
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(req)
            self.assertEqual(err.exception.code, code)
            err.exception.close()


class RouterTests(unittest.TestCase):
    def test_clear_requests(self):
        for text, intent in (("Where is the robot?", "position"), ("Is the camera working?", "camera"),
                             ("Is the rig moving?", "stationary"), ("Why is ranging down?", "uwb_why"),
                             ("Which devices are connected?", "sensors"), ("What has changed?", "changes"),
                             ("Run a full check", "full_diagnostic")):
            self.assertEqual(pi_router.route(text)[0], intent, text)

    def test_anything_uncertain_goes_to_the_model(self):
        for text in ("Can you move the camera to the left?", "If the camera fails, where is the robot?",
                     "Is the camera moving?", "Why is the sky blue?", "Is the camera not needed?",
                     "Where is the robot. Reset it", "Are we alone?", "Is the lens " + "very " * 15 + "dirty?"):
            self.assertIsNone(pi_router.route(text)[0], text)


class FakeHTTP:
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def open(self, req, timeout):
        self.sent.append((req.full_url, json.loads(req.data)))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())


def reply(text):
    return {"choices": [{"message": {"content": text}}], "timings": {"prompt_n": 5, "cache_n": 300, "predicted_n": 2}}


class LLMTests(unittest.TestCase):
    def test_reply_is_bounded_and_checked(self):
        http = FakeHTTP(reply("camera"), reply("cam"))
        llm = pa.LLM(http=http, url="http://x")
        self.assertEqual(llm.classify("hi"), "camera")
        self.assertLessEqual(http.sent[0][1]["max_tokens"], 8)
        with self.assertRaises(ValueError):
            llm.classify("hi")
        self.assertEqual([c["ok"] for c in llm.calls], [True, False])

    def test_hot_cpu_waits_then_runs_or_refuses(self):
        clock = [0.0]

        def sleep(s):
            clock[0] += s
        for temps, runs in (([76, 72, 67, 67], True), ([76] + [75] * 99, True), ([85] * 99, False)):
            clock[0], http, left = 0.0, FakeHTTP(reply("camera")), list(temps)
            llm = pa.LLM(http=http, url="http://x", temperature=lambda: left.pop(0))
            with patch("rpi.pi_physical_agent.time.sleep", sleep), patch("rpi.pi_physical_agent.time.monotonic", lambda: clock[0]):
                if runs:
                    self.assertEqual(llm.classify("hi"), "camera")
                else:
                    with self.assertRaises(RuntimeError):
                        llm.classify("hi")
            self.assertEqual(len(http.sent), int(runs))
            self.assertLessEqual(clock[0], pa.INFERENCE_WAIT_S)

    def test_prompt_cache_is_saved_then_restored_and_survives_damage(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            part = f".{os.getpid()}.part"

            class Saving(FakeHTTP):
                def open(self, req, timeout):
                    if "action=save" in req.full_url:
                        (folder / json.loads(req.data)["filename"]).write_bytes(b"x")
                    return super().open(req, timeout)
            llm = pa.LLM(http=Saving(reply("camera"), {}), url="http://x")
            self.assertEqual(llm.prepare(folder, "m")[0], "evaluated")
            self.assertEqual([p.name.endswith(part) for p in folder.iterdir()], [False])
            llm.http = FakeHTTP({"n_restored": 300})
            self.assertEqual(llm.prepare(folder, "m")[0], "restored")
            llm.http = Saving(OSError("bad file"), reply("camera"), {})
            self.assertEqual(llm.prepare(folder, "m")[0], "evaluated")
            llm.http = Saving(reply("camera"), {})
            self.assertEqual(llm.prepare(folder, "another model")[0], "evaluated")


class LauncherTests(unittest.TestCase):
    def test_questions_are_quoted_for_the_remote_shell(self):
        import shlex
        q = "what's up; rm -rf ~ $(id)"
        flags = pi4.agent_flags(argparse.Namespace(ask=[q], cycles=0, no_llm=True, threads=3))
        self.assertEqual(shlex.split(flags), ["--agent", "--ask", q, "--no-llm"])

    def test_package_has_every_agent_module(self):
        with patch("pi4.subprocess.check_output") as tar:
            pi4.package(agent=True)
        names = tar.call_args.args[0]
        for name in ("rpi/pi_state.py", "rpi/pi_tools.py", "rpi/pi_memory.py", "rpi/pi_physical_agent.py", "rpi/pi_dashboard.py",
                     "rpi/pi_router.py", "rpi/pi_live.py", "rpi/pi_imu.py", "rpi/pi_uwb.py", "rpi/pi_agent.py"):
            self.assertEqual(names.count(name), 1, name)


if __name__ == "__main__":
    unittest.main()
