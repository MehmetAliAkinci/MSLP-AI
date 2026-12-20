import json
import queue
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock
from rpi import pi_activity as activity
from rpi import pi_dashboard
from rpi.pi_physical_agent import LiveView, Cancelled


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.c = activity.Activity()
        self.c.begin("Testing")

    def test_cancel_subprocess(self):
        threading.Timer(.25, self.c.cancel).start()
        started = time.monotonic()
        with self.assertRaises(Cancelled):
            self.c.run([sys.executable,"-c","import time; time.sleep(20)"],
                       timeout=4,capture_output=True)
        self.assertLess(time.monotonic()-started,3)
        self.assertTrue(self.c.finish())
        self.c.begin("New")
        self.assertEqual(self.c.run([sys.executable,"-c","print(7)"],
                                  timeout=5,capture_output=True).stdout.strip(),b"7")

    def test_model_stop(self):
        with subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"]) as proc:
            try:
                self.c.attach(proc)
                self.assertTrue(self.c.cancel())
                proc.wait(timeout=2)
                self.c.detach(proc)
                self.assertFalse(self.c.cancel())
                self.assertIsNone(self.c.snapshot()["model_mib"])
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_terminal_cancel(self):
        self.c.finish()
        lines = queue.Queue()
        started, stopped = threading.Event(), threading.Event()
        def read(timeout):
            try:
                return lines.get(timeout=timeout)
            except queue.Empty:
                return None
        def command(line):
            started.set()
            self.c.cancelled.wait(4)
            self.c.check()
        worker = Mock()
        worker.command.side_effect = command
        worker.say.side_effect = lambda *_: stopped.set()
        worker.due.return_value = None
        lines.put("Where am I?")
        thread = threading.Thread(target=activity.interact,args=(worker,self.c,Mock(readline=read)),daemon=True)
        thread.start()
        self.assertTrue(started.wait(2))
        lines.put("cancel")
        self.assertTrue(stopped.wait(2))
        lines.put("q")
        thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_dashboard_cancellation(self):
        live = LiveView()
        live.control = self.c
        memory = Mock()
        memory.history.return_value = memory.environment_history.return_value = []
        server = pi_dashboard.serve(live,memory,0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:" + str(server.server_port)
        with urllib.request.urlopen(url+"/api/state") as res:
            token = json.load(res)["activity"]["id"]
        def send(origin):
            req = urllib.request.Request(url+"/api/cancel", b"", {"Origin":origin,"X-Operation":token})
            try:
                with urllib.request.urlopen(req) as res:
                    return res.status
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code
        self.assertEqual(send("http://other.example"),403)
        self.assertFalse(self.c.cancelled.is_set())
        self.assertEqual(send(url),202)
        self.assertTrue(self.c.finish())
        self.c.begin("New mission")
        self.assertEqual(send(url),409)
        self.assertFalse(self.c.cancelled.is_set())
