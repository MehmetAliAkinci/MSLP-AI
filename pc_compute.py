"""Windows compute helper for the Pi. Loopback only, one random token per session, no code execution.

It accepts two kinds of work: a bounded chat request for the project's local Qwen3 4B, and the
evaluation of solutions in the bounded language of engineering/solutions.py. pi4.py starts it and makes
it reachable on the Pi's own loopback address through the existing SSH connection.
"""
import ctypes
import hmac
import json
import math
import os
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import local_model
from engineering import experiments, solutions
from engineering.providers import Ollama

MAX_BODY, MAX_ROWS, MAX_SOLUTIONS, MAX_TARGETS = 8_000_000, 5000, 80, 2000
BUSY_CPU, BUSY_GPU, IDLE_STOP_S = 85, 60, 180
OWN_LOAD_S = 15  # the load reading lags, so shortly after a request it is this helper's own


def cpu_percent(pause=.3):
    """Whole-machine CPU load from GetSystemTimes. None if it cannot be read."""
    if os.name != "nt":
        return None

    def read():
        parts = [ctypes.c_ulonglong() for _ in range(3)]
        if not ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(p) for p in parts)):
            raise OSError("GetSystemTimes failed")
        idle, kernel, user = (p.value for p in parts)
        return idle, kernel + user  # kernel time includes idle time
    try:
        a = read()
        time.sleep(pause)
        b = read()
        return round(100 * (1 - (b[0] - a[0]) / (b[1] - a[1])), 1) if b[1] > a[1] else None
    except OSError:
        return None


def gpu():
    """(load %, free MiB) of the first NVIDIA GPU, or None."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.free", "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        load, free = out.stdout.strip().splitlines()[0].split(",")
        return int(load), int(free)
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


class Helper:
    """Starts the project model only for a request and stops it when unused."""

    def __init__(self, load=cpu_percent, card=gpu, runtime=local_model, provider=None):
        self.load, self.card, self.runtime = load, card, runtime
        self.provider = provider or Ollama(runtime.URL, runtime.MODEL, "Windows PC")
        self.job, self.proc, self.last, self.state = threading.Lock(), None, -1e9, threading.Lock()

    def health(self):
        has_model = (self.runtime.MODEL_DIR / "manifests/registry.ollama.ai/library/qwen3/4b").is_file()
        out = {"model": self.runtime.MODEL if has_model else None, "loaded": self.proc is not None, "busy": None}
        cpu, card = self.load(), self.card()
        out.update(cpu_pct=cpu, gpu_pct=card and card[0], gpu_free_mib=card and card[1])
        if self.job.locked():
            out["busy"] = "another job is running"
        elif cpu is not None and cpu > BUSY_CPU:
            out["busy"] = f"CPU load {cpu} %"
        elif card and card[0] > BUSY_GPU and time.monotonic() - self.last > OWN_LOAD_S:
            out["busy"] = f"GPU load {card[0]} %"
        return out

    def chat(self, body):
        messages, schema, limit = body["messages"], body["schema"], body["max_tokens"]
        if (not isinstance(messages, list) or not 1 <= len(messages) <= 4 or not isinstance(schema, dict) or type(limit) is not int or not 1 <= limit <= 1000
                or any(set(m) != {"role", "content"} or m["role"] not in ("system", "user") or not isinstance(m["content"], str) or len(m["content"]) > 12000 for m in messages)):
            raise ValueError("invalid chat request")
        with self.state:
            if self.proc is None or self.proc.poll() is not None:
                self.proc = self.runtime.start()
        start = time.monotonic()
        try:
            return {"reply": self.provider.ask(messages, schema, limit), "model": self.runtime.MODEL, "seconds": round(time.monotonic() - start, 2)}
        finally:
            self.last = time.monotonic()

    def evaluate(self, body):
        rows, texts, horizon = body["rows"], body["solutions"], body["horizon_s"]
        targets = body["targets"]
        if (not 1 <= len(rows) <= MAX_ROWS or not 1 <= len(texts) <= MAX_SOLUTIONS or not 1 <= len(targets) <= MAX_TARGETS
                or not all(type(i) is int and 0 <= i < len(rows) for i in targets) or not 0 < float(horizon) <= 86400):
            raise ValueError("invalid evaluation request")
        table = [solutions.Row(float(t), tuple(float(x) for x in v), float(s), int(n), None if temp is None else float(temp)) for t, v, s, n, temp in rows]
        if any(not math.isfinite(x) for r in table for x in (r.t, *r.v, r.s)) or len({len(r.v) for r in table}) != 1:
            raise ValueError("invalid rows")
        for text in texts:
            solutions.parse(text)
        return {"results": experiments.Local(name="Windows PC").evaluate(table, targets, float(horizon), texts)}

    def idle(self):
        with self.state:
            if self.proc is not None and not self.job.locked() and time.monotonic() - self.last > IDLE_STOP_S:
                self.close()

    def close(self):
        if self.proc is not None:
            if self.proc.poll() is None:
                try:
                    self.runtime.request("/api/generate", {"model": self.runtime.MODEL, "prompt": "", "keep_alive": 0}, timeout=10)
                except (OSError, ValueError):
                    pass
            self.runtime.stop(self.proc)
            self.proc = None


def serve(helper=None, port=0, token=None):
    """Returns (server, link). link is the port and token that the Pi needs."""
    helper, token = helper or Helper(), token or secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def allowed(self):
            return hmac.compare_digest(self.headers.get("Authorization", "").encode(), b"Bearer " + token.encode())

        def do_GET(self):
            if not self.allowed():
                return self.reply(401, {"error": "unauthorized"})
            return self.reply(200, helper.health()) if self.path == "/health" else self.reply(404, {"error": "not found"})

        def refuse(self, code, text, size):
            # Closing with unread input resets the connection before the client sees the reply.
            if size.isdigit() and int(size) <= 65536:
                self.rfile.read(int(size))
            self.close_connection = True
            return self.reply(code, {"error": text})

        def do_POST(self):
            size = self.headers.get("Content-Length", "")
            if not self.allowed():
                return self.refuse(401, "unauthorized", size)
            job = {"/chat": helper.chat, "/evaluate": helper.evaluate}.get(self.path)
            if job is None or not size.isdigit() or int(size) > MAX_BODY:
                return self.refuse(404 if job is None else 413, "not accepted", size)
            data = self.rfile.read(int(size))
            if not helper.job.acquire(blocking=False):
                return self.reply(503, {"error": "another job is running"})
            try:
                code, out = 200, job(json.loads(data))
            except (ValueError, KeyError, TypeError) as exc:
                code, out = 400, {"error": f"{type(exc).__name__}: {exc}"[:200]}
            except (OSError, RuntimeError) as exc:
                code, out = 502, {"error": f"{type(exc).__name__}: {exc}"[:200]}
            finally:
                helper.job.release()
            return self.reply(code, out)

        def reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads, server.helper = True, helper
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def watch():
        while True:
            time.sleep(20)
            helper.idle()
    threading.Thread(target=watch, daemon=True).start()
    return server, {"port": server.server_port, "token": token}


def close(server):
    server.shutdown()
    server.server_close()
    server.helper.close()
