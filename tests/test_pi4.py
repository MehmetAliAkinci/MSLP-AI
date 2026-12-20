import hashlib
import io
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import pi4


class Pi4Tests(unittest.TestCase):
    def test_ssh_key_rename_preserves_old_configuration(self):
        with patch.dict(os.environ, {"MALI_SSH_KEY": "old-key"}, clear=True):
            self.assertIn("old-key", pi4.ssh())
            os.environ["MSLP_SSH_KEY"] = "new-key"
            self.assertIn("new-key", pi4.ssh())
            self.assertNotIn("old-key", pi4.ssh())

    def test_pi3_install_reuses_existing_model_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            legacy = Path(folder) / "mali-pi" / "runtime"
            cache = Path(folder) / "mslp-pi" / "runtime"
            exe = legacy / "llama.cpp/build/bin/llama-server"
            exe.parent.mkdir(parents=True)
            exe.touch()
            model = legacy / pi4.pi.MODEL
            model.touch()
            with patch.multiple(pi4.pi, CACHE=cache, LEGACY_CACHE=legacy), \
                 patch.object(pi4.pi, "digest", return_value=pi4.pi.SHA):
                self.assertEqual(pi4.pi.install(), (exe, model))
            self.assertFalse(cache.exists())

    def test_assistant_archive_runs_without_the_checkout(self):
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as folder:
            with tarfile.open(fileobj=io.BytesIO(pi4.package(agent=True))) as archive:
                for entry in archive:
                    path = Path(folder) / entry.name
                    self.assertTrue(entry.isfile() and path.resolve().is_relative_to(Path(folder).resolve()))
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(archive.extractfile(entry).read())
            subprocess.run(
                [sys.executable, "-I", "-B", "-c",
                 "import sys; sys.path.insert(0, '.'); import pi4; "
                 "from rpi import pi_assistant, pi_dashboard, pi_record, pi_activity; "
                 "from engineering import core, datasets"],
                cwd=folder, check=True, timeout=20,
            )

    def test_live_relay_archive_then_input(self):
        import subprocess, sys, contextlib
        spawn = subprocess.Popen
        script = ("import sys; assert sys.stdin.buffer.read(4)==b'pack'; "
                  "print('MSLP_INPUT open',flush=True); assert sys.stdin.buffer.readline()==b'\\n'; "
                  "print('MSLP_INPUT repeat',flush=True); assert sys.stdin.buffer.readline()==b'y\\n'")
        def simulate_ssh(argv,**kw):
            self.assertIn("head -c 4",argv[-1])
            return spawn([sys.executable,"-c",script],**kw)
        with patch("pi4.package",return_value=b"pack"), patch("subprocess.Popen",side_effect=simulate_ssh), \
             patch("builtins.input",side_effect=["","y"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pi4.relay_live(),0)

    def test_prompt_eof_cancels(self):
        import contextlib
        with patch("sys.stdin",io.StringIO("\n")),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pi4.interactive_prompt("ready"),"")
            self.assertEqual(pi4.interactive_prompt("ready"),"q")

    def test_guard_stops_only_its_server(self):
        import threading
        proc = Mock()
        proc.poll.return_value = None
        stats = {}
        with patch.object(pi4.pi,"metrics",return_value={"MemAvailable_KiB":511*1024,"temp_C":61}):
            pi4.pi.watch_memory(proc,threading.Event(),stats)
        proc.terminate.assert_called_once_with()
        self.assertTrue(stats["memory_stop"])
        self.assertEqual(stats["min_available_MiB"],511)

    def test_large_model_low_margin(self):
        import contextlib
        path = Mock()
        path.stat.return_value.st_size = 2400*1024**2
        with tempfile.TemporaryDirectory() as folder, patch.object(pi4.pi,"ROOT",Path(folder)), \
                patch.object(pi4,"metrics",return_value={"MemAvailable_KiB":3000*1024}), \
                patch.object(pi4,"fetch",return_value=path), patch.object(pi4.pi,"local") as start, \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                pi4.compare_camera("server","qwen")
            start.assert_not_called()

    def test_large_models_in_order(self):
        import contextlib, json
        def fake_local(session,runtime,evaluate,*,guard):
            guard["min_available_MiB"]=800
            evaluate(123)
        with tempfile.TemporaryDirectory() as folder, patch.object(pi4.pi,"ROOT",Path(folder)), \
                patch.object(pi4.pi,"local",side_effect=fake_local), \
                patch.object(pi4,"fetch",return_value=Path(__file__)), \
                patch.object(pi4,"metrics",return_value={"MemAvailable_KiB":3200000,"VmHWM_KiB":1024}), \
                patch("rpi.pi_agent.constrained_choice",side_effect=(["stable"]*3+["monitor"]*4)*2), \
                contextlib.redirect_stdout(io.StringIO()):
            pi4.compare_camera("server","both")
            rows = [json.loads(line) for line in (Path(folder)/"camera-comparison.jsonl").read_text().splitlines()]
            self.assertEqual([r["model"] for r in rows],["Qwen3-4B","Llama-3.2-3B-Instruct"])
            for row in rows:
                self.assertEqual(len(row["request_seconds"]),7)
                self.assertEqual(row["min_available_MiB"],800)

    def test_compare_replays_same_questions_after_low_score(self):
        import json, contextlib
        answers = ["recovered"]*3+["monitor"]*4
        def fake_local(session,runtime,evaluate):
            self.assertTrue(evaluate(123))
        with tempfile.TemporaryDirectory() as folder, patch.object(pi4.pi,"ROOT",Path(folder)), \
                patch.object(pi4.pi,"local",side_effect=fake_local), patch.object(pi4,"fetch") as fetch, \
                patch.object(pi4,"metrics",return_value={"MemAvailable_KiB":3200000,"VmHWM_KiB":1024}), \
                patch("rpi.pi_agent.constrained_choice",side_effect=answers*3) as calls, \
                patch("rpi.pi_camera.check") as camera, contextlib.redirect_stdout(io.StringIO()):
            pi4.compare_camera("server")
            rows = [json.loads(line) for line in (Path(folder)/"camera-comparison.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows),3)
            self.assertEqual(fetch.call_count,3)
            self.assertEqual(calls.call_count,21)
            self.assertEqual(calls.call_args_list,calls.call_args_list[:7]*3)
            for row in rows:
                self.assertEqual(row["numeric"]["correct"],1)
                self.assertEqual(row["planning"]["model_matches"],1)
            camera.assert_not_called()

    def test_sensor_plan(self):
        from rpi.pi_inventory import evidence, recommend
        data = dict(serial_nodes=["ttyS0"], registered_i2c_clients=[dict(driver="ov5647")],
                    video_interfaces={"ov5647 10-0036":["v4l-subdev0"],"unicam-image":["video0"]},
                    i2c_nodes=["i2c-1"], warnings=[])
        facts = evidence(data)
        self.assertEqual(facts["camera_drivers"],["ov5647"])
        self.assertEqual(facts["imu_driver_candidates"],[])
        self.assertEqual(facts["usb_serial_nodes"],[])
        self.assertFalse(facts["streams_tested"])
        self.assertEqual(recommend(facts,lambda *args:"check_frame")["choice"],"check_frame")
        with self.assertRaises(ValueError):
            recommend(facts,lambda *args:"verify_imu")
        data["video_interfaces"] = {"bcm2835-codec":["video10"]}
        self.assertEqual(recommend(evidence(data),None)["source"],"Python")

    def test_passive_inventory(self):
        from rpi.pi_inventory import inventory
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, value in {
                "proc/device-tree/model":"Pi 4\x00", "proc/meminfo":"MemAvailable: 4096 kB",
                "dev/ttyACM0":"", "dev/i2c-1":"", "dev/tty0":"",
                "sys/bus/i2c/devices/1-0068/name":"imu",
                "sys/bus/usb/devices/1-1/idVendor":"1366",
                "sys/bus/usb/devices/1-1/idProduct":"0105",
                "sys/bus/usb/devices/1-1/serial":"private-identifier",
                "sys/class/video4linux/video10/name":"bcm2835-codec",
                "sys/class/net/lo/type":"1",
            }.items():
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(value)
            data = inventory(root)
            self.assertEqual(data["board"],"Pi 4")
            self.assertEqual(data["available_MiB"],4)
            self.assertEqual(data["serial_nodes"],["ttyACM0"])
            self.assertEqual(data["i2c_nodes"],["i2c-1"])
            self.assertIsNone(data["registered_i2c_clients"][0]["driver"])
            self.assertEqual(data["video_interfaces"],{"bcm2835-codec":["video10"]})
            self.assertNotIn("private-identifier",str(data))
            self.assertEqual(data["warnings"],[])

    def test_venv_launch(self):
        import sys
        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder).resolve()/".venv"
            with patch("pi4.os.execv") as launch, patch("sys.argv",["pi4.py","--local"]):
                pi4.enter_env(env, Path(sys.executable))
            self.assertTrue((env/"pyvenv.cfg").is_file())
            exe, argv = launch.call_args.args
            self.assertEqual(exe, str(env/"bin/python"))
            self.assertEqual(argv[0], exe)
            with patch("sys.argv",argv[3:]):
                with self.assertRaisesRegex(SystemExit, "did not activate"):
                    pi4.enter_env(env)
                with patch("sys.prefix",str(env)):
                    pi4.enter_env(env)

    def test_package(self):
        with tarfile.open(fileobj=io.BytesIO(pi4.package())) as archive:
            self.assertEqual(set(archive.getnames()),set(["pi4.py","rpi/pi_inventory.py","rpi/pi_camera.py",*pi4.pi.FILES]))
            for item in archive:
                self.assertTrue(item.isfile())
                compile(archive.extractfile(item).read(),item.name,"exec")

    def test_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)/"model"
            sha = hashlib.sha256(b"ok").hexdigest()
            with patch("urllib.request.urlopen",side_effect=[io.BytesIO(b"bad"),io.BytesIO(b"ok")]) as get:
                with self.assertRaises(ValueError):
                    pi4.fetch("url",dest,sha)
                self.assertFalse(dest.exists())
                pi4.fetch("url",dest,sha)
                pi4.fetch("url",dest,sha)
                self.assertEqual(get.call_count,2)
                self.assertEqual(dest.read_bytes(),b"ok")
                with self.assertRaises(ValueError):
                    pi4.fetch("url",dest,"bad")
                self.assertEqual(dest.read_bytes(),b"ok")
