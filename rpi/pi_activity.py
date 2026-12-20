"""Per-request cancellation and progress for the single assistant worker."""
import os
import queue
import re
import secrets
import signal
import subprocess
import threading
import time

from rpi import pi_camera
from rpi import pi_live
from rpi import pi_physical_agent as pa
from rpi.pi_agent import metrics


COMMANDS = frozenset(("objectives", "findings", "experiments", "tools", "imu report", "imu", "location", "start imu", "start location",
                      "stop imu", "stop location", "priority", "resume", "motion learning", "motion demo",
                      "goal localization", "goal imu", "goal uwb", "stop goal", "retry goal"))


OBJECTIVE = re.compile(r"(?:pause|resume|stop|retry|recheck) objective \d{1,6}|objective [ -~]{4,300}")


def permitted(command):
    """Questions go only to read-only diagnostics. Objectives use a separate explicit prefix."""
    return isinstance(command, str) and (command in COMMANDS or bool(OBJECTIVE.fullmatch(command)) or bool(re.fullmatch(r"ask [ -~]{2,300}", command)))


class Activity:
    def __init__(self):
        self.lock = threading.RLock()
        self.send = None
        self.nonce = None
        self.cancelled = threading.Event()
        self.token = self.model = None
        self.stage = "Ready"
        self.started = self.elapsed = 0

    def submit(self, key, command):
        with self.lock:
            if (not self.send or not key or key != self.nonce or not permitted(command)
                    or (self.token and command != "priority")):
                return False
            self.nonce = None
            self.send(command)
            return True


    def begin(self, label):
        with self.lock:
            self.nonce = secrets.token_hex(16)
            self.cancelled.clear()
            self.mission = None
            self.token = secrets.token_hex(12)
            self.started = time.monotonic()
            self.stage = label

    def finish(self):
        with self.lock:
            self.nonce = secrets.token_hex(16)
            self.elapsed = time.monotonic() - self.started
            self.token = None
            self.stage = "Cancelled" if self.cancelled.is_set() else "Ready"
            return self.cancelled.is_set()

    def snapshot(self):
        with self.lock:
            rss = metrics(self.model.pid).get("VmRSS_KiB") if self.model is not None else None
            return dict(command_key=self.nonce if self.send else None, id=self.token, stage=self.stage, cancelling=bool(self.token and self.cancelled.is_set()),
                        elapsed=round(time.monotonic()-self.started if self.token else self.elapsed, 1),
                        model_mib=rss//1024 if rss is not None else None)

    def check(self):
        if self.cancelled.is_set():
            raise pa.Cancelled()

    def progress(self, stage):
        with self.lock:
            self.check()
            self.stage = stage

    def attach(self, proc):
        with self.lock:
            self.model = proc
            self.check()

    def detach(self, proc):
        with self.lock:
            if self.model is proc:
                self.model = None

    def cancel(self, token=None):
        with self.lock:
            if not self.token or (token is not None and token != self.token) or self.cancelled.is_set():
                return False
            self.cancelled.set()
            self.stage = "Cancelling"
            if self.model is not None and self.model.poll() is None:
                self.model.kill()
            return True

    def run(self, args, *, timeout, capture_output, check=False, **kwargs):
        """Own each sensor subprocess group, including OCR and camera children."""
        self.check()
        deadline = time.monotonic() + timeout
        with subprocess.Popen(args, start_new_session=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, **kwargs) as proc:
            try:
                while True:
                    self.check()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(args, timeout)
                    try:
                        out, err = proc.communicate(timeout=min(.15, remaining))
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if proc.poll() is None:
                    try:
                        if os.name == "posix":
                            os.killpg(proc.pid, signal.SIGKILL)
                        else:
                            proc.kill()
                    except ProcessLookupError:
                        pass
                    proc.wait()
            self.check()
            result = subprocess.CompletedProcess(args, proc.returncode, out, err)
            if check:
                result.check_returncode()
            return result


def bind(worker):
    agent = worker.agent
    control = Activity()
    agent.live.control = control
    agent.readers.camera = lambda: pi_camera.check(run=control.run)
    agent.readers.imu = lambda: pi_live.system_check("pi_imu.py", run=control.run)
    agent.readers.uwb = lambda: pi_live.system_check("pi_uwb.py", run=control.run)
    worker.explorer.senses.run = control.run
    agent.llm.control = control
    return control


def run_one(worker, control, line):
    control.begin("Checking resources")
    worker.agent.live.update(goal=line, busy=True, answer=None)
    try:
        outcome = worker.command(line)
    except pa.Cancelled:
        outcome = "CANCELLED"
    finally:
        cancelled = control.finish()
    worker.agent.live.update(busy=False)
    if cancelled:
        if control.mission:
            worker.defer(control.mission)
        worker.publish_missions()
        worker.say("Cancelled. Recurring tasks are still registered. Use priority to pause.")
        return "CANCELLED"
    worker.publish_missions()
    return outcome


def interact(worker, control, reader):
    emit = worker.agent.emit
    inbox = queue.Queue()
    closing = threading.Event()

    def enqueue(line):
        if line.strip().lower() == "priority":
            control.cancel()
            while True:
                try:
                    inbox.get_nowait()
                except queue.Empty:
                    break
        inbox.put(line)

    with control.lock:
        control.send = enqueue
        control.nonce = secrets.token_hex(16)
    worker.publish_missions()

    def accept():
        while True:
            line = reader.readline(1)
            if line is None:
                continue
            key = line.strip().lower() if line else ""
            if line is False or key in ("q","quit","exit"):
                closing.set()
                control.cancel()
                inbox.put(None)
                return
            if key == "cancel":
                emit("Cancelling..." if control.cancel() else "No active operation.")
            elif key == "status" and control.snapshot()["id"]:
                state = control.snapshot()
                emit(f"{state['stage']} | {state['elapsed']} s | model RSS {state['model_mib']} MiB")
            elif key:
                enqueue(line)

    def report():
        while not closing.wait(3):
            state = control.snapshot()
            if state["id"]:
                ram, temp, cpu = worker.read()
                if control.snapshot()["id"] == state["id"]:
                    emit(f"[{state['elapsed']}s] {state['stage']} | {ram} MiB free | {temp:.1f} C | CPU {cpu}% | cancel to stop")

    for fn in (accept, report):
        threading.Thread(target=fn, daemon=True).start()
    try:
        while not closing.is_set():
            try:
                line = inbox.get(timeout=.5)
            except queue.Empty:
                line = worker.due()
            if line and not closing.is_set():
                run_one(worker, control, line)
    finally:
        with control.lock:
            control.send = None
        closing.set()
    return []
