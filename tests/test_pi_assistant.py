import io
import sqlite3
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pi4
from rpi import pi_assistant as a
from rpi import pi_state
from rpi.pi_memory import Memory
from tests.test_pi_explore import look, IMU


class Missions(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        memory = Memory(self.root/"memory.db")
        self.addCleanup(memory.close)
        self.raw = dict(IMU, distinct_samples=49, gyro_mean_dps=[1.,0.,-1.], accel_scatter_g=.005,
                        sensor="MPU6500", acc_norm_mean_g=1., gyro_range_dps=250, accel_range_g=2)
        self.readers = SimpleNamespace(imu=Mock(return_value=self.raw), metrics=lambda: {},
            inventory=lambda: {"board":"TEST","usb":[],"serial_nodes":[],"warnings":[]})
        self.agent = a.pa.Agent(pi_state.Board(), self.readers, memory, a.pa.LLM(False), emit=lambda s:None)
        self.worker = self.open_worker()

    def open_worker(self):
        db = sqlite3.connect(self.root/"tasks.db")
        self.addCleanup(db.close)
        worker = a.Assistant(self.agent, db, read=lambda:(2900,43,10))
        worker.explorer.senses.collect = Mock(return_value=look())
        return worker

    def test_resume(self):
        w = self.worker
        w.command("start imu")
        w.command("priority")
        with w.db:
            w.db.execute("UPDATE missions SET due=0")
        w.db.close()
        w = self.open_worker()
        w.tick()
        self.readers.imu.assert_called_once()
        w.command("resume")
        w.tick()
        self.assertEqual(self.readers.imu.call_count, 2)
        w.command("stop imu")
        self.assertFalse(w.db.execute("SELECT * FROM missions").fetchall())

    def test_location(self):
        w = self.worker
        w.command("start imu")
        w.command("start location")
        self.assertEqual(w.db.execute("SELECT count(*) FROM missions").fetchone()[0],2)
        self.assertEqual(w.db.execute("SELECT state FROM observations WHERE name='location'").fetchone()[0],"UNKNOWN")
        w.explorer.senses.collect.return_value = look(["Lecture Hall 2","Campus Map"])
        w.command("Where am I?")
        data = self.agent.live.snapshot()["environment"]
        self.assertIsNone(data["metric_position"]["coordinates"])
        self.assertEqual(data["place"],"education")
        w.command("stop location")
        self.assertEqual(w.db.execute("SELECT name FROM missions").fetchall(),[("imu",)])

    def test_imu(self):
        for _ in range(5):
            self.worker.command("IMU")
        self.assertIn("unverified_bias_candidate",self.agent.live.snapshot()["answer"])
        for changes in [dict(clipped=True),dict(gyro_mean_dps=[0,0,6]),dict(acc_norm_std_g=.3)]:
            self.assertEqual(a.imu_window(dict(self.raw,**changes))[0],"WAIT_STILL")
        self.assertEqual(a.imu_window({"status":"BUSY"})[0],"WAIT_SENSOR")

    def test_fixed_holdout_and_legacy_replay(self):
        vectors = [[1.00321,-.00321,-1.12641],[1.0455,.01542,-1.09267],
                   [1.03298,.04885,-1.12397],[1.03802,.03344,-1.07954],
                   [1.00916,.04534,-1.13191],[1.04336,.00214,-1.12275],
                   [.99695,.03985,-1.08107],[.99221,.06076,-1.11542]]
        w = self.worker
        for v in vectors:
            self.raw["gyro_mean_dps"] = v
            w.command("imu")
        r = w.report
        self.assertEqual(r["bias_dps"],[1.03298,.03344,-1.12397])
        self.assertEqual(r["reduction_pct"],96.84)
        self.assertAlmostEqual(r["residual_rms_dps"],.047435)
        self.agent.run_id = "new"
        self.assertEqual(self.open_worker().report,r)
        with w.db:
            w.db.execute("UPDATE observations SET result=json_remove(result,'$.holdout','$.trial_window')")
        replay = self.open_worker()
        self.assertEqual(replay.report,r)
        self.assertFalse(replay.trial)
        replay.command("imu report")
        self.assertIn("No calibration applied",self.agent.live.snapshot()["answer"])
        self.assertEqual(self.readers.imu.call_count,8)

    def test_motion_config_and_time_reset(self):
        w = self.worker
        for _ in range(5):
            w.command("imu")
        self.raw["gyro_range_dps"] = 500
        w.command("imu")
        self.assertEqual(len(w.trial["vectors"]),1)
        self.raw["clipped"] = True
        w.command("imu")
        self.assertFalse(w.trial)
        self.raw["clipped"] = False
        w.command("imu")
        w.trial["time"] -= 100
        w.command("imu")
        self.assertEqual(len(w.trial["vectors"]),1)
        self.assertIsNone(w.report)

    def test_worse_holdout(self):
        for i in range(8):
            self.raw["gyro_mean_dps"] = [1.,0.,0.] if i<5 else [.1,0.,0.]
            self.worker.command("imu")
        self.assertFalse(self.worker.report["improved"])
        self.assertLess(self.worker.report["reduction_pct"],0)

    def test_pressure(self):
        self.assertEqual([a.policy((r,40,20)) for r in [400,1000,1500,2400]],["wait","rules","0.6","1.7"])
        self.assertEqual(a.policy((3000,80,30)),"wait")
        self.assertEqual(a.policy((3000,45,91)),"wait")
        self.worker.read = lambda:(400,50,30)
        self.worker.command("start imu")
        self.worker.command("location")
        self.readers.imu.assert_not_called()
        self.worker.explorer.senses.collect.assert_not_called()

    def test_downgrade(self):
        hashes = {}
        for size in ("0.6","1.7"):
            path = self.root/f"Qwen3-{size}B-Q4_K_M.gguf"
            path.write_bytes(b"test")
            hashes[size] = a.pi_setup.digest(path)
        (self.root/"llama-b13435.tar.gz").touch()
        llm = a.AdaptiveLLM(self.root,lambda:"server",hashes)
        def run(session, runtime, callback, guard, server_args):
            if "1.7" in runtime[1].name:
                guard["memory_stop"] = True
                raise RuntimeError()
            callback(5)
        with patch.object(a,"resources",return_value=(3000,40,5)), patch.object(a.pi_setup,"local",side_effect=run) as local, patch.object(a.pa.LLM,"complete",return_value="ok"):
            self.assertEqual(llm.complete("test"),"ok")
            self.assertEqual(local.call_count,2)
            self.assertIn("0.6",llm.label)

    def test_cancel_mission_retains_schedule(self):
        from rpi import pi_activity
        w = self.worker
        control = pi_activity.bind(w)
        def interrupt():
            control.cancel()
            return self.raw
        w.agent.readers.imu = interrupt
        self.assertEqual(pi_activity.run_one(w,control,"start imu"),"CANCELLED")
        self.assertIsNone(w.due())
        self.assertEqual(w.db.execute("SELECT name FROM missions").fetchall(),[("imu",)])
        self.assertEqual(w.db.execute("SELECT count(*) FROM observations").fetchone()[0],0)
        self.assertEqual(pi_activity.run_one(w,control,"status"),"ANSWERED")

    def test_dashboard_missions(self):
        from rpi import pi_activity
        from rpi import pi_dashboard
        import urllib.request
        import urllib.error
        import json
        import queue
        w = self.worker
        c = pi_activity.Activity()
        inbox = queue.Queue()
        c.send = inbox.put
        w.agent.live.control = c
        w.publish_missions()
        server = pi_dashboard.serve(w.agent.live, self.agent.memory, 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:"+str(server.server_port)
        def state():
            with urllib.request.urlopen(url+"/api/state") as res:
                return json.load(res)
        def submit(key, cmd, origin=url):
            req = urllib.request.Request(url+"/api/mission",b"",{"Origin":origin,"X-Operation":key,"X-Mission":cmd})
            try:
                with urllib.request.urlopen(req) as res:
                    return res.status
            except urllib.error.HTTPError as e:
                e.close()
                return e.code
        pi_activity.run_one(w,c,"status")
        key = state()["activity"]["command_key"]
        self.assertEqual(submit(key,"imu","http://different.example"),403)
        self.assertEqual(submit(key,"arbitrary"),409)
        for cmd in ("start imu","priority","resume","location","stop imu"):
            key = state()["activity"]["command_key"]
            self.assertEqual(submit(key,cmd),202)
            self.assertEqual(submit(key,cmd),409)
            pi_activity.run_one(w,c,inbox.get_nowait())
            m = state()["missions"]
            self.assertEqual(m["paused"],cmd == "priority")
            self.assertEqual(m["tasks"]["imu"]["due"] is None,cmd == "stop imu")
            self.assertEqual(m["tasks"]["imu"]["state"],"QUIET_WINDOW")
        self.assertEqual(m["tasks"]["location"]["state"],"UNKNOWN")
        self.assertIsNone(m["tasks"]["location"]["due"])

    def hardware(self):
        self.readers.inventory = Mock(return_value={"i2c_nodes":["i2c-1"],"usb":[{"vendor":"1366","product_id":"0105"}]})
        self.readers.uwb = Mock(return_value={"status":"T2_NO_VALID_RANGES","t2_packets":20})
        return self.worker.planner.g

    def advance(self):
        self.worker.planner.g["due"] = 0
        self.worker.tick()

    def test_engineering_goal(self):
        self.hardware()
        self.agent.llm = Mock(enabled=True,label="test-model")
        self.agent.llm.choose_experiment.return_value = "uwb"
        self.worker.command("Improve the standalone localization performance of this device using the available hardware.")
        g = self.worker.planner.g
        self.assertEqual(g["uwb"],"T2_PACKETS_NO_USABLE_RANGES")
        self.assertEqual(g["history"][2]["source"],"test-model")
        for _ in range(8):
            self.advance()
        self.assertEqual(g["state"],"BLOCKED")
        self.assertIn("anchor power",g["next"])
        self.assertEqual(g["gyro"]["rms_dps"]["mean"],0)
        self.assertEqual(self.readers.imu.call_count,8)
        self.assertIsNone(self.worker.due())
        self.agent.llm.choose_experiment.assert_called_once()

    def test_bad_proposal_and_pause(self):
        self.hardware()
        self.agent.llm = Mock(enabled=True,label="test-model")
        self.agent.llm.choose_experiment.return_value = "write_calibration"
        self.worker.command("goal localization")
        g = self.worker.planner.g
        self.assertIn("fallback",g["history"][2]["source"])
        self.readers.imu.assert_called_once()
        self.worker.command("priority")
        self.advance()
        self.readers.uwb.assert_not_called()
        self.worker.command("resume")
        self.advance()
        self.readers.uwb.assert_called_once()
        self.worker.command("stop goal")
        self.assertEqual(g["state"],"STOPPED")

    def test_planner_restart(self):
        self.hardware()
        self.worker.command("goal imu")
        self.agent.run_id = "next-session"
        self.worker = self.open_worker()
        g = self.worker.planner.g
        self.assertEqual(g["windows"],0)
        self.assertEqual(self.worker.due(),"continue goal")
        for _ in range(8):
            self.advance()
        self.assertEqual(g["state"],"COMPLETE")
        self.assertEqual(self.readers.imu.call_count,9)
        self.assertEqual(self.open_worker().planner.g["state"],"COMPLETE")

    def test_active_monitor_skips_llm_and_reuses_samples(self):
        self.hardware()
        self.agent.llm = Mock(enabled=True)
        w = self.worker
        w.command("start imu")
        w.command("goal localization")
        self.readers.uwb.assert_called_once()
        self.readers.imu.assert_called_once()
        for _ in range(8):
            w.command("imu")
            self.advance()
        self.agent.llm.choose_experiment.assert_not_called()
        self.assertEqual(w.planner.g["attempts"],1)
        self.assertEqual(w.planner.g["state"],"BLOCKED")
        self.assertIsNotNone(w.planner.g["gyro"])
        self.assertEqual(self.readers.imu.call_count,9)

    def test_stop_monitor_during_goal(self):
        self.hardware()
        w = self.worker
        w.command("start imu")
        w.command("goal imu")
        for _ in range(20):
            self.advance()
        self.assertEqual(w.planner.g["attempts"],0)
        w.command("stop imu")
        self.advance()
        self.assertEqual(self.readers.imu.call_count,2)

    def test_no_duplicate_sampling(self):
        self.hardware()
        w = self.worker
        w.command("start imu")
        w.command("goal imu")
        self.readers.imu.assert_called_once()
        for _ in range(8):
            w.command("imu")
            self.advance()
        self.assertEqual(self.readers.imu.call_count,9)
        self.assertEqual(w.planner.g["state"],"COMPLETE")
        self.assertTrue(w.db.execute("SELECT name FROM missions").fetchone())

    def test_planner_missing_device_and_retry(self):
        self.worker.command("goal turn the motors on")
        self.assertIsNone(self.worker.planner.g)
        self.worker.command("goal uwb")
        self.assertEqual(self.worker.planner.g["state"],"BLOCKED")
        self.hardware()
        self.readers.uwb.return_value = {"status":"RANGES_RECEIVED","max_anchors_per_packet":3}
        self.worker.command("retry goal")
        self.assertEqual(self.worker.planner.g["state"],"COMPLETE")
        self.assertIn("Coordinates not verified",self.worker.planner.g["next"])

    def test_refresh_ranges_after_trial(self):
        self.hardware()
        clock = [0]
        self.agent.board.clock = lambda:clock[0]
        self.worker.command("goal localization")
        self.advance()
        self.readers.uwb.return_value = {"status":"RANGES_RECEIVED","max_anchors_per_packet":4}
        for _ in range(8):
            clock[0] += 16
            self.advance()
        self.assertEqual(self.readers.uwb.call_count,2)
        self.assertIn("solver",self.worker.planner.g["next"])
        self.assertEqual(self.worker.planner.g["state"],"BLOCKED")

    def test_plan_resource_limit(self):
        self.hardware()
        self.worker.read=lambda:(400,44,20)
        self.worker.command("goal imu")
        self.readers.inventory.assert_not_called()
        self.assertEqual(self.worker.planner.g["attempts"],0)
        self.worker.read=lambda:(2000,44,20)
        self.raw["clipped"]=True
        for _ in range(19):
            self.advance()
        self.assertEqual(self.readers.imu.call_count,18)
        self.assertEqual(self.worker.planner.g["state"],"BLOCKED")

    def test_presentation_chat(self):
        from rpi.pi_activity import permitted
        self.assertTrue(permitted("ask Where am I?"))
        self.assertFalse(permitted("ask Where am I?\nstart imu"))
        self.assertFalse(permitted("ask " + "a"*301))
        self.worker.command("ask Where am I?")
        self.worker.command("imu")
        msgs = self.agent.live.snapshot()["conversation"]
        self.assertEqual(len(msgs),2)
        self.assertEqual(msgs[0]["text"],"Where am I?")
        self.assertIn("Coordinates",msgs[1]["text"])
        self.assertIn("unknown",msgs[1]["text"])
        self.worker.command("priority")
        self.worker.command("ask Where am I?")
        self.worker.explorer.senses.collect.assert_called_once()

    def test_questions_do_not_create_tasks(self):
        w = self.worker
        w.command("ask start imu")
        self.assertFalse(w.db.execute("SELECT * FROM missions").fetchall())
        self.assertFalse(w.planner.active())

    def test_presentation_http(self):
        import urllib.request
        from rpi import pi_dashboard
        self.agent.live.assistant = True
        server=pi_dashboard.serve(self.agent.live,self.agent.memory,0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url="http://127.0.0.1:"+str(server.server_port)
        with urllib.request.urlopen(url) as r:
            page=r.read()
            self.assertIn(b"Engineering assistant",page)
            self.assertIn(b"Archived evidence",page)
            self.assertNotIn(b"innerHTML",page)
        with urllib.request.urlopen(url+"/classic") as r:
            self.assertEqual(r.read(),pi_dashboard.PAGE.encode())

    def test_deployment(self):
        with tarfile.open(fileobj=io.BytesIO(pi4.package(agent=True))) as archive:
            self.assertIn("rpi/pi_planner.py",archive.getnames())
            self.assertIn("console.html",archive.getnames())
            self.assertIn("rpi/pi_activity.py",archive.getnames())
            self.assertIn("rpi/pi_assistant.py",archive.getnames())
