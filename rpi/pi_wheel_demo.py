"""Loopback-only K2 dashboard for simulated wheel evidence and Pi sensor snapshots."""

import argparse
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sqlite3
import threading
import time

from engineering import drive_preview, joint_replay, motion_learning, plasticity, search_mission, wheel_cases
from engineering.providers import OpenAICompatible
from engineering.wheel_perception import analyze

from rpi.wheel_camera import Preview
from rpi.wheel_person import scan

PAGE = Path(__file__).with_name("wheel_demo.html")
PORT = 8766

CHECKS = {
    "verify_command": "Verify the timestamped steering reference.",
    "verify_encoder": "Check encoder packet freshness and the measured wheel mapping.",
    "repeat_observation": "Collect another synchronized observation under the same conditions.",
    "check_camera": "Check lighting and background feature quality.",
    "check_gyro_bias": "Verify gyro bias on a confirmed stationary reference.",
    "monitor": "Continue monitoring the current evidence.",
}
OPTIONS = {
    "unexpected_turn": ("verify_encoder", "repeat_observation", "verify_command"),
    "drift_warning": ("check_gyro_bias", "repeat_observation"),
    "sensor_disagreement": ("repeat_observation", "check_camera", "verify_command"),
    "observed_only": ("verify_command", "repeat_observation"),
    "insufficient_evidence": ("repeat_observation", "verify_command"),
    "consistent": ("monitor", "repeat_observation"),
}
PROMPT = (
    "Advise on robot yaw evidence. Return only the assessment and next_check JSON. "
    "Use the measured status. Without a command reference, report observed_only or insufficient_evidence. "
    "Unexpected yaw is a mismatch, not a confirmed wheel fault. The residual is an angle, not distance. "
    "Dark or missing vision cannot corroborate yaw. For drift, check a stationary gyro reference. "
    "Treat sensor or wheel suspicions as evidence for checks. Synthetic replay is simulation. Select a listed check. Issue no motion commands."
)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def request_for(evidence, source, hardware=None, *, motion=False):
    status = evidence["status"]
    assessments = list(dict.fromkeys((status, "insufficient_evidence")))
    checks = OPTIONS[status]
    k3 = evidence.get("k3", {}).get("latest")
    if k3:
        checks = tuple(dict.fromkeys((k3["next_check"], *checks)))
    schema = {"type": "object", "additionalProperties": False,
              "required": ["assessment", "next_check"], "properties": {
                  "assessment": {"type": "string", "enum": assessments},
                  "next_check": {"type": "string", "enum": list(checks)},
              }}
    facts = {key: evidence[key] for key in ("status", "reason", "corroborated", "accumulated_yaw_deg")}
    columns = ("t_s", "gyro_z_rad_s", "expected_yaw_rad_s", "flow_direction", "vision_quality")
    facts.update(source=source, allowed_checks={key: CHECKS[key] for key in checks},
                 observation_columns=columns,
                 observations=[[row[key] for key in columns] for row in evidence["windows"][-3:]])
    if k3:
        facts["sensor_diagnostic"] = {key: k3[key] for key in (
            "status", "votes", "suspected_sensor", "suspected_side", "next_check")}
    if hardware is not None:
        facts["live_snapshot"] = hardware
    prompt = PROMPT
    if motion:
        facts["motion_trial"] = motion_learning.advice_inputs()
        schema["required"].append("strategy")
        schema["properties"]["strategy"] = {"type": "string", "enum": list(motion_learning.METHODS)}
        prompt = (
            "Advise the operator using the measured status and listed next checks. "
            "For the simulated locked-wheel trial, choose one listed first strategy for the target. "
            "Consider the target location, tolerance, and what each strategy does. Return assessment, "
            "next_check and strategy as JSON. Only advise. Issue no motion commands."
        )
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}]
    return messages, schema


def validated(reply, schema):
    return (isinstance(reply, dict) and set(reply) == set(schema["required"])
            and all(reply[key] in field["enum"] for key, field in schema["properties"].items()))


def live_snapshot(preview, selected_frame=None):
    """Summarize an on-demand IMU read and one camera frame without a body-frame assumption."""
    from rpi import pi_live

    imu = pi_live.read_imu()
    imu_attempts = [imu["status"]]
    if imu["status"] == "IO_ERROR":
        imu = pi_live.read_imu()
        imu_attempts.append(imu["status"])
    imu_finished = utc()
    camera = selected_frame
    if camera is None:
        try:
            _, camera, _ = preview.frame()
        except RuntimeError as exc:
            camera = {"status": "CAMERA_ERROR", "detail": str(exc)}

    evidence = analyze([])
    evidence.update(status="observed_only" if imu["status"] == "SAMPLES_RECEIVED" and not imu.get("clipped")
                    else "insufficient_evidence",
                    reason="Live snapshot. Body-frame mounting and time-aligned command are unverified.")
    return evidence, {
        "imu": {key: imu.get(key) for key in ("status", "gyro_mean_dps", "gyro_scatter_dps", "reads", "clipped")},
        "imu_attempts": imu_attempts,
        "imu_finished_utc": imu_finished,
        "camera": camera,
    }


class Store:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS wheel_runs(
                    id INTEGER PRIMARY KEY, record TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS wheel_weights(
                    context TEXT NOT NULL, method TEXT NOT NULL, weight REAL NOT NULL,
                    PRIMARY KEY (context, method)
                );
                CREATE TABLE IF NOT EXISTS wheel_updates(
                    context TEXT NOT NULL, source_case TEXT NOT NULL, method TEXT NOT NULL, run_id INTEGER NOT NULL,
                    PRIMARY KEY (context, source_case, method)
                );
            """)

    def create(self, report):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("INSERT INTO wheel_runs(record) VALUES (?)", (json.dumps(report),)).lastrowid

    def finish(self, run_id, report, outcomes, learn):
        context = report["context"]
        updates = []
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            weights = dict(db.execute("SELECT method, weight FROM wheel_weights WHERE context = ?", (context,)))
            for method, outcome in outcomes.items():
                score = plasticity.reward(outcome)
                old = weights.get(method, plasticity.INITIAL)
                update = {"method": method, **asdict(outcome), "reward": score, "before": old, "after": old}
                if learn and context and score is not None:
                    inserted = db.execute("INSERT OR IGNORE INTO wheel_updates VALUES (?, ?, ?, ?)",
                                          (context, report["case_id"], method, run_id)).rowcount
                    if inserted:
                        weights[method] = update["after"] = plasticity.update_weight(old, score)
                        db.execute("INSERT INTO wheel_weights VALUES (?, ?, ?) ON CONFLICT(context, method)"
                                   " DO UPDATE SET weight=excluded.weight", (context, method, weights[method]))
                    update["learned"] = bool(inserted)
                updates.append(update)
            report["outcomes"] = updates
            report["weights_after"] = {item["method"]: weights.get(item["method"], plasticity.INITIAL)
                                       for item in report["ranking"]}
            db.execute("UPDATE wheel_runs SET record = ? WHERE id = ?", (json.dumps(report), run_id))

    def history(self, context):
        with closing(sqlite3.connect(self.path)) as db:
            weights = dict(db.execute("SELECT method, weight FROM wheel_weights WHERE context = ?", (context,)))
            evidence = {}
            for method, run_id in db.execute(
                "SELECT method, run_id FROM wheel_updates WHERE context = ? ORDER BY run_id DESC", (context,)
            ):
                if len(evidence.setdefault(method, [])) < 8:
                    evidence[method].append(run_id)
        return weights, evidence

    def recent(self):
        with closing(sqlite3.connect(self.path)) as db:
            return [{"id": run_id, **json.loads(record)}
                    for run_id, record in db.execute("SELECT id, record FROM wheel_runs ORDER BY id DESC LIMIT 16")]


def pi_inference(messages, schema, stage, *, preferred="0.6"):
    """Load cached Qwen on a private port, with the existing Pi resource guard."""
    import pi4
    import pi_setup
    from rpi.pi_assistant import policy, resources
    from rpi.pi_agent import MODEL_ALIAS

    sizes = ("1.7", "0.6") if preferred == "1.7" else ("0.6",)
    last_error = "No suitable cached Qwen model or insufficient Pi resources"
    for size in sizes:
        tier = policy(resources())
        if tier not in ("0.6", "1.7") or (size == "1.7" and tier != "1.7"):
            continue
        model = pi4.BASE / f"Qwen3-{size}B-Q4_K_M.gguf"
        if model.is_symlink() or not model.is_file():
            continue
        stage(f"Verifying {model.stem}")
        if pi_setup.digest(model) != pi4.MODELS[size]:
            continue
        archive = pi4.BASE / "llama-b13435.tar.gz"
        if not archive.is_file():
            raise RuntimeError("The cached Pi llama.cpp runtime is missing")
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", 11506))
        provider = OpenAICompatible("http://127.0.0.1:11506", MODEL_ALIAS, location=socket.gethostname(), timeout=130)
        result = []
        def infer(_pid):
            stage("Running Qwen inference on the Pi")
            result.append(provider.ask(messages, schema, 80))
            return True

        stage(f"Loading {model.stem}")
        guard = {"reserve_mib": 850, "max_temp": 75}
        try:
            pi_setup.local(None, (pi4.runtime(), model), infer, port=11506, guard=guard,
                           server_args=("-t", "2", "-c", "1024", "-np", "1", "-b", "128", "-ub", "128"))
        except RuntimeError as exc:
            if not guard.get("memory_stop"):
                raise
            last_error = str(exc)
            continue
        return model.stem, result[0]
    raise RuntimeError(last_error)


class Demo:
    def __init__(self, store, infer=None, live=False, drive=False):
        self.store, self.infer, self.live = store, infer, live
        self.lock = threading.Lock()
        self.active = None
        self.preview = Preview() if live else None
        self.drive = drive_preview.DrivePreview() if drive else None

    def snapshot(self):
        with self.lock:
            drive = self.drive.snapshot() if self.drive is not None else None
            active = {**self.active, "events": list(self.active["events"])} if self.active else None
        cases = {**wheel_cases.CASES, **search_mission.CASES}
        if joint_replay.vision_available():
            cases.update(joint_replay.CASES)
        if self.live:
            cases["live"] = "Live · Pi sensor snapshot"
            cases["search_live"] = "Live · Scan for a person"
        return {"host": socket.gethostname(), "cases": cases, "active": active,
                "model_enabled": self.infer is not None, "runs": self.store.recent(), "drive": drive}

    def submit(self, case, use_model, selected_frame=None):
        if case in joint_replay.CASES:
            if not joint_replay.vision_available():
                return False
        elif case not in wheel_cases.CASES and case not in search_mission.CASES and not (
                self.live and (case == "live" or (case == "search_live" and selected_frame))):
            return False
        return self.start(case, self.run, case, use_model, selected_frame)

    def submit_drive(self, prompt):
        return self.drive is not None and self.start("drive_preview", self.run_drive, prompt)

    def start(self, case, handler, *args):
        with self.lock:
            if self.active:
                return False
            started = utc()
            self.active = {"case_id": case, "stage": "Queued", "started": started,
                           "events": [{"utc": started, "message": "Queued"}]}
        threading.Thread(target=handler, args=args, daemon=False).start()
        return True

    def run_drive(self, prompt):
        try:
            intent = drive_preview.known_intent(prompt)
            source = "Rules"
            if intent is None and self.infer:
                try:
                    messages = [{"role": "system", "content": drive_preview.PROMPT},
                                {"role": "user", "content": prompt}]
                    model, raw = self.infer(messages, drive_preview.SCHEMA, self.stage)
                    if validated(raw, drive_preview.SCHEMA):
                        intent, source = raw["intent"], model
                except (OSError, RuntimeError, ValueError, IndexError, KeyError, TypeError, SystemExit):
                    source = "Model unavailable"
            with self.lock:
                self.drive.step(intent or "unsupported", source, prompt)
        finally:
            with self.lock:
                self.active = None

    def stage(self, text):
        stamp = utc()
        print(f"{stamp} K2 {text}", flush=True)
        with self.lock:
            if self.active:
                self.active["stage"] = text
                self.active["events"].append({"utc": stamp, "message": text})

    def run(self, case, use_model=True, selected_frame=None):
        started = time.monotonic()
        report = {"case_id": case, "started": utc(), "status": "started", "context": None, "ranking": []}
        run_id = None
        try:
            self.stage("Collecting live IMU and camera summaries" if case == "live" else "Evaluating synthetic evidence")
            is_search = case in search_mission.CASES or case == "search_live"
            if is_search:
                self.stage("Scanning the selected camera frame" if case == "search_live" else "Checking simulated routes")
                if case == "search_live":
                    raw, frame = selected_frame
                    mission = scan(raw, frame["frame_id"])
                    label = "Live · Scan for a person"
                else:
                    mission = search_mission.simulate(case)
                    label = search_mission.CASES[case]
                status, actions, facts = search_mission.advisory(mission)
                evidence = {"status": status, "reason": status.replace("_", " ").capitalize()}
                source, context, feasible = mission["source"], None, ()
                report["mission"] = mission
            elif case in joint_replay.CASES:
                self.stage("Computing optical flow and sensor votes")
                evidence, report["joint"] = joint_replay.replay(case)
                label, source, context, feasible = joint_replay.CASES[case], joint_replay.SOURCE, None, ()
            elif case == "live":
                evidence, hardware = live_snapshot(self.preview, selected_frame[1] if selected_frame else None)
                if hardware["camera"].get("frame_id"):
                    self.stage("Measured camera frame " + hardware["camera"]["frame_id"])
                self.stage("IMU snapshot · " + hardware["imu"]["status"])
                label, source, context, feasible = "Live · Pi sensor snapshot", "live snapshot", None, ()
                report["hardware"] = hardware
            else:
                evidence = analyze(wheel_cases.observation(case))
                label, source = wheel_cases.CASES[case], wheel_cases.SOURCE
                context, feasible = wheel_cases.context_and_candidates(evidence)
            weights, prior = self.store.history(context)
            ordered = plasticity.rank_methods(feasible, weights)
            ranking = [{"method": method, "weight": weights.get(method, plasticity.INITIAL),
                        "evidence_ids": prior.get(method, [])} for method in ordered]
            baseline = plasticity.rank_methods(feasible, {})
            report.update(label=label, source=source, evidence=evidence, ranking=ranking, context=context,
                          selected_before=ordered[0] if ordered else None,
                          without_history=baseline[0] if baseline else None)
            if is_search:
                messages = [{"role": "system", "content": search_mission.PROMPT},
                            {"role": "user", "content": json.dumps(facts)}]
                schema = {"type": "object", "additionalProperties": False,
                          "required": ["assessment", "next_check"], "properties": {
                              "assessment": {"type": "string", "enum": [status]},
                              "next_check": {"type": "string", "enum": actions}}}
            else:
                messages, schema = request_for(evidence, source, report.get("hardware"), motion=case == "k3_motion")
                actions = schema["properties"]["next_check"]["enum"]
            instructions = search_mission.CHECKS if is_search else CHECKS
            report["request"] = {"messages": messages, "schema": schema}
            run_id = self.store.create(report)
            self.stage(f"Saved first choice for run {run_id}")
            decision = {"assessment": evidence["status"], "next_check": actions[0]}
            model = {"status": "disabled", "source": "rules", "raw": None}
            infer_start = time.monotonic()
            if self.infer and use_model:
                try:
                    name, raw = self.infer(messages, schema, self.stage)
                    accepted = validated(raw, schema)
                    model.update(status="accepted" if accepted else "rejected", name=name, raw=raw,
                                 source="Qwen" if accepted else "rules")
                    if accepted:
                        decision = raw
                except (OSError, RuntimeError, ValueError, IndexError, KeyError, TypeError, SystemExit) as exc:
                    model.update(status="unavailable", error=str(exc)[:220])
            model["elapsed_s"] = round(time.monotonic() - infer_start, 2)
            self.stage(f"Evidence {evidence['status']} · inference {model['status']}")
            if case == "k3_motion":
                first = decision.get("strategy")
                choice = (first, model["name"]) if first else None
                self.stage("Comparing first strategies on the same simulated target")
                result = motion_learning.experiment(self.store.path, model_choice=choice)
                report["joint"]["motion"] = motion_learning.compact(result)
            with self.lock:
                events = list(self.active["events"]) if self.active else []
            report.update(status="complete", model=model, decision=decision, events=events,
                          next_check=instructions[decision["next_check"]], elapsed_s=round(time.monotonic() - started, 2))
            outcomes = wheel_cases.outcomes(case)
            self.store.finish(run_id, report, outcomes, learn=case in ("a1", "b"))
            self.stage(f"Saved run {run_id}: {evidence['status']} · inference {model['status']}")
        except Exception as exc:
            report.update(status="error", error=str(exc)[:220])
            if run_id is None:
                self.store.create(report)
            else:
                self.store.finish(run_id, report, {}, learn=False)
            self.stage(f"Run failed: {report['error']}")
        finally:
            with self.lock:
                self.active = None


def server_for(demo, port):
    class Handler(BaseHTTPRequestHandler):
        def host_is_local(self):
            return self.headers.get("Host", "").rsplit(":", 1)[0] in ("localhost", "127.0.0.1")

        def reply(self, status, content_type, body, frame_meta=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                             "script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if frame_meta is not None:
                self.send_header("X-Frame-Meta", json.dumps(frame_meta, separators=(",", ":")))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.host_is_local():
                return self.reply(403, "text/plain", b"Local SSH tunnel required.")
            if self.path == "/":
                return self.reply(200, "text/html; charset=utf-8", PAGE.read_bytes())
            if self.path == "/api/state":
                return self.reply(200, "application/json", json.dumps(demo.snapshot()).encode())
            return self.reply(404, "text/plain", b"Not found.")

        def do_POST(self):
            if not self.host_is_local() or self.headers.get("Origin") != "http://" + self.headers.get("Host", ""):
                return self.reply(403, "text/plain", b"Local origin required.")
            if self.path == "/api/drive-preview" and demo.drive is not None:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 700:
                        raise ValueError("Invalid prompt length")
                    data = json.loads(self.rfile.read(length))
                    prompt = data.get("prompt") if isinstance(data, dict) else None
                    if not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 120:
                        raise ValueError("Invalid prompt")
                except (ValueError, TypeError):
                    return self.reply(400, "text/plain", b"Enter one motion instruction, up to 120 characters.")
                if not demo.submit_drive(prompt.strip()):
                    return self.reply(409, "text/plain", b"Another analysis is in progress.")
                return self.reply(202, "text/plain", b"Queued.")
            if self.path == "/api/camera/frame" and demo.preview:
                try:
                    pixels, features, tiles = demo.preview.frame()
                except RuntimeError as exc:
                    return self.reply(503, "text/plain", str(exc).encode())
                return self.reply(200, "application/octet-stream", pixels, {"features": features, "tiles": tiles})
            if self.path != "/api/run":
                return self.reply(404, "text/plain", b"Not found.")
            mode = self.headers.get("X-Inference", "qwen")
            frame_id = self.headers.get("X-Frame")
            case = self.headers.get("X-Scenario")
            selected_frame = None
            if frame_id is not None:
                selected_frame = demo.preview.selected(frame_id) if demo.preview and case in ("live", "search_live") else None
                if selected_frame is None:
                    return self.reply(409, "text/plain", b"Frame expired. Select a new live frame.")
            if (mode not in ("qwen", "rules") or self.headers.get("Content-Length") not in (None, "0")
                    or not demo.submit(case, mode == "qwen", selected_frame)):
                return self.reply(409, "text/plain", b"Unknown scenario or another run is active.")
            return self.reply(202, "text/plain", b"Queued.")

        def log_message(self, *_args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--database", type=Path, default=Path.home() / "physical_ai" / "k2_wheel_demo.sqlite3")
    parser.add_argument("--no-model", action="store_true", help="Use the deterministic fallback without a Pi model")
    parser.add_argument("--model-size", choices=("0.6", "1.7"), default="0.6",
                        help="Preferred cached Qwen3 size in billions, default 0.6")
    parser.add_argument("--live-sensors", action="store_true", help="Allow on-demand read-only IMU and camera snapshots")
    parser.add_argument("--drive-preview", action="store_true",
                        help="Enable text commands for the local motion simulator")
    args = parser.parse_args()
    provider = None if args.no_model else partial(pi_inference, preferred=args.model_size)
    demo = Demo(Store(args.database), infer=provider, live=args.live_sensors, drive=args.drive_preview)
    with server_for(demo, args.port) as server:
        print(f"K2 wheel advisory on http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
