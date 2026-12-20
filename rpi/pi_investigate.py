"""Bounded, evidence-driven investigation: python pi4.py --investigate

Observe -> hypotheses -> select experiment -> execute -> evaluate -> revise -> conclude.

Python owns measurements, evidence rules, validation, stopping and wording. Qwen chooses
which hypothesis to pursue and which registered experiment to run next, and is asked only
when more than one experiment could still change the conclusion.
"""
import random
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from rpi import pi_physical_agent as pa
from rpi import pi_state as st
from rpi import pi_tools
from rpi.pi_agent import MODEL_ALIAS

MAX_EXPERIMENTS = 5
MAX_EVIDENCE_AGE_S = 120.0  # older observations no longer count as current
TIME_LIMIT_S = 100.0        # no new experiment starts after this
CONFIRMED, SUPPORTED, CONTRADICTED, UNKNOWN = "confirmed", "supported", "contradicted", "unknown"
DARK_MEAN, BRIGHT_MEAN, FLAT_STD = 25, 235, 5
STRUCTURE_STD, GLOW_MEAN = 12, 8
NORM_LIMIT_G, NORM_CORRECTED_G = 0.03, 0.02

HYPOTHESES = {
    "low_light": "too little light reaches an unblocked lens",
    "lens_covered": "something opaque covers the lens",
    "too_bright": "the picture is overexposed",
    "camera_busy": "another program is using the camera",
    "camera_missing": "the camera is not detected",
    "camera_normal": "the camera picture is normal",
    "tag_missing": "the UWB tag is not connected by USB",
    "tag_busy": "another program is reading the tag",
    "tag_silent": "the tag is connected but sends no data",
    "no_anchors": "the tag works but no anchor is reachable or synchronised",
    "few_anchors": "only one or two anchors answer",
    "intermittent": "ranges come and go",
    "ranges_ok": "ranging works with three or more anchors",
    "no_layout": "the anchor positions were never surveyed",
    "no_solver": "no validated position solver is installed",
    "imu_ok": "the motion sensor is trustworthy",
    "imu_missing": "the motion sensor does not respond",
    "imu_busy": "another program is using the motion sensor",
    "imu_stuck": "the motion sensor repeats frozen values",
    "imu_offset": "the accelerometer has an offset or scale error",
    "imu_moving": "the rig moves or vibrates during the test",
    "imu_config": "the motion sensor is asleep or wrongly configured",
    "camera_usable": "the camera gives a usable picture",
    "imu_usable": "the motion sensor can detect movement",
    "uwb_usable": "UWB can measure enough distances",
}
CAMERA = ("low_light", "lens_covered", "too_bright", "camera_busy", "camera_missing", "camera_normal")
UWB = ("tag_missing", "tag_busy", "tag_silent", "no_anchors", "few_anchors", "intermittent", "ranges_ok")
IMU = ("imu_ok", "imu_missing", "imu_busy", "imu_stuck", "imu_offset", "imu_moving", "imu_config")


@dataclass(frozen=True)
class Problem:
    question: str
    hypotheses: tuple
    single_cause: bool  # False: every hypothesis is judged on its own


PROBLEMS = {
    "localization": Problem("why no position can be computed",
                            ("tag_missing", "tag_busy", "tag_silent", "no_anchors", "few_anchors", "no_layout",
                             "no_solver"), False),
    "uwb": Problem("why UWB ranges are missing or incomplete", UWB, True),
    "camera": Problem("why the picture is dark, blocked or missing", CAMERA, True),
    "imu": Problem("whether the motion sensor can be trusted", IMU, True),
    "capabilities": Problem("what the rig can still sense after a failure",
                            ("camera_usable", "imu_usable", "uwb_usable"), False),
}
TOPICS = {
    "localization": r"\blocali[sz]|\bposition|\bcoordinates",
    "uwb": r"\buwb\b|\banchors?\b|\brang(e|es|ing)\b",
    "camera": r"\bcamera|\blens\b|\bpicture|\bimage",
    "imu": r"\bimu\b|\baccelerometer|\bgyro|\bmotion sensor",
    "capabilities": r"\bcapabilit|\b(what|which)\b.*\b(remains?|still (work|sense|available|usable))\b",
}


# ---------- evidence rules: raw measurement -> (what was observed, effects on hypotheses) ----------

def confirm(*names):
    return [(n, "confirms") for n in names]


def support(*names):
    return [(n, "supports") for n in names]


def contradict(*names):
    return [(n, "contradicts") for n in names]


def judge_scan(inventory):
    board = st.Board()
    board.inventory = inventory
    link, effects = board.uwb_link(), []
    if link == "JLINK_CANDIDATE":
        effects += contradict("tag_missing")
    elif link == "NO_USB_DEVICE":
        effects += confirm("tag_missing") + contradict("uwb_usable")
    else:
        effects += support("tag_missing")
    camera = board.link_status("camera") == st.CONNECTED
    effects += contradict("camera_missing") if camera else confirm("camera_missing") + contradict("camera_usable")
    tag = {"JLINK_CANDIDATE": "connected", "NO_USB_DEVICE": "not found"}.get(link, link)
    return f"UWB tag {tag}, camera {'detected' if camera else 'not detected'}", effects


def judge_frame(raw):
    code = raw.get("status")
    if code == "BUSY":
        return "the camera is held by another program", confirm("camera_busy") + contradict("camera_usable")
    if code == "NO_UNIQUE_OV5647":
        return "the camera was not found", confirm("camera_missing") + contradict("camera_usable")
    if code != "FRAME_RECEIVED":
        return f"no frame ({code})", []
    mean, std, works = raw["luma_mean"], raw["luma_std"], contradict("camera_busy", "camera_missing")
    facts = f"automatic exposure: brightness {mean} of 255, contrast {std}"
    if mean < DARK_MEAN:
        return facts + ", very dark", works + support("low_light", "lens_covered") + \
            contradict("camera_normal", "too_bright", "camera_usable")
    if mean > BRIGHT_MEAN:
        return facts + ", overexposed", works + confirm("too_bright") + \
            contradict("low_light", "lens_covered", "camera_normal", "camera_usable")
    if std < FLAT_STD:
        return facts + ", no detail", works + support("lens_covered") + \
            contradict("low_light", "too_bright", "camera_normal", "camera_usable")
    return facts + ", normal", works + confirm("camera_normal", "camera_usable") + \
        contradict("low_light", "lens_covered", "too_bright")


def judge_long(raw):
    if raw.get("status") != "FRAME_RECEIVED":
        return judge_frame(raw)
    mean, detail, works = raw["luma_mean"], raw["block_std"], contradict("camera_busy", "camera_missing")
    facts = f"1 s exposure: brightness {mean} of 255, scene detail {detail}"
    if mean > 200:
        return facts + ", plenty of light", works + contradict("low_light", "lens_covered")
    if detail >= STRUCTURE_STD:
        # About thirty times the automatic exposure. If that is still not bright, a normal picture is dark.
        dim = support("low_light") + contradict("camera_normal", "too_bright") if mean < 100 else []
        return facts + ", the scene is visible", works + contradict("lens_covered") + dim
    if mean < GLOW_MEAN:
        return facts + ", still black", works + support("lens_covered") + \
            contradict("low_light", "camera_normal", "too_bright")
    return facts + ", a glow without detail", works + support("lens_covered") + contradict("camera_normal", "too_bright")


def unsteady(raw):
    return bool(raw.get("clipped") or raw["acc_norm_std_g"] > pi_tools.ACC_STD_LIMIT_G or
                raw["gyro_scatter_dps"] > pi_tools.GYRO_SCATTER_LIMIT_DPS)


def judge_imu_link(raw):
    """Faults that prevent samples, or None when samples arrived."""
    code = raw.get("status")
    if code == "SAMPLES_RECEIVED":
        return None
    if code == "BUSY":
        return "the motion sensor is held by another program", confirm("imu_busy") + contradict("imu_usable")
    if code == "UNCHANGED_SAMPLES":
        return "all samples are identical", support("imu_stuck") + \
            contradict("imu_ok", "imu_missing", "imu_busy", "imu_moving", "imu_config", "imu_usable")
    if code in ("ASLEEP", "LIMITED_MODE", "NONSTANDARD_CONFIG", "CONFIG_CHANGED"):
        return f"the sensor reports {code}", confirm("imu_config") + \
            contradict("imu_ok", "imu_missing", "imu_busy", "imu_usable")
    if code in ("IO_ERROR", "UNEXPECTED_ID"):
        return f"no valid reply on the bus ({code})", support("imu_missing") + contradict("imu_ok", "imu_usable")
    return f"no samples ({code})", []


ALIVE = contradict("imu_missing", "imu_busy", "imu_stuck", "imu_config")


def judge_imu(raw):
    fault = judge_imu_link(raw)
    if fault:
        return fault
    norm = raw["acc_norm_mean_g"]
    facts = (f"{raw['reads']} changing samples, gravity reads {norm:.3f} g, acceleration noise "
             f"{raw['acc_norm_std_g']:.4f} g, rotation noise {raw['gyro_scatter_dps']:.2f} deg/s")
    if unsteady(raw):
        return facts + ", not still", ALIVE + support("imu_moving") + confirm("imu_usable")
    if abs(norm - 1) > NORM_LIMIT_G:
        return facts + ", still but gravity is wrong", ALIVE + confirm("imu_offset", "imu_usable") + \
            contradict("imu_ok", "imu_moving")
    return facts + ", still and consistent", ALIVE + support("imu_ok") + confirm("imu_usable") + \
        contradict("imu_offset", "imu_moving")


def judge_imu_repeat(windows):
    a, b = windows
    if a.get("status") == b.get("status") == "UNCHANGED_SAMPLES":
        return "both windows repeat identical values", confirm("imu_stuck") + \
            contradict("imu_ok", "imu_missing", "imu_busy", "imu_moving", "imu_config", "imu_usable")
    for raw in windows:
        if judge_imu_link(raw):
            return judge_imu_link(raw)
    shift = max(abs(x - y) for x, y in zip(a["accel_mean_g"], b["accel_mean_g"]))
    moving = [unsteady(w) for w in windows]
    facts = f"two windows: mean acceleration shifted {shift:.3f} g, moving in {sum(moving)} of 2"
    if any(moving):
        # Noise that comes and goes is movement. Constant noise could also be the sensor itself.
        return facts, ALIVE + (support if all(moving) else confirm)("imu_moving") + confirm("imu_usable")
    if shift > 0.02:
        return facts + ", not repeatable", ALIVE + contradict("imu_ok") + confirm("imu_usable")
    text, effects = judge_imu(b)
    return facts + "; " + text, effects


def judge_imu_profile(raw):
    from rpi.pi_imu import imu_a_accel_g
    fault = judge_imu_link(raw)
    if fault:
        return fault
    if unsteady(raw) or raw.get("accel_range_g") != 2:
        return "the rig was not still enough to check the calibration", ALIVE + confirm("imu_usable")
    norm = raw["acc_norm_mean_g"]
    fixed = sum(x * x for x in imu_a_accel_g(raw["accel_mean_g"])) ** 0.5
    facts = f"gravity reads {norm:.3f} g raw and {fixed:.3f} g with the saved calibration"
    if abs(norm - 1) > NORM_LIMIT_G:
        corrected = "corrects it" if abs(fixed - 1) <= NORM_CORRECTED_G else "does not correct it"
        return f"{facts}, which {corrected}", ALIVE + confirm("imu_offset", "imu_usable") + contradict("imu_ok", "imu_moving")
    return facts, ALIVE + support("imu_ok") + confirm("imu_usable") + contradict("imu_offset", "imu_moving")


def judge_port(raw):
    if raw.get("in_use") is None:
        return "the tag port could not be identified", []
    if raw["in_use"]:
        return "another program has the tag port open", confirm("tag_busy") + contradict("uwb_usable")
    return "no other program has the tag port open", contradict("tag_busy")


SILENT = ("NO_T2_PACKETS", "NO_COMPLETE_LINES")
STREAMING = ("RANGES_RECEIVED", "T2_NO_VALID_RANGES")


def anchors_seen(raw):
    return (raw.get("max_anchors_per_packet") or 0) if raw.get("status") == "RANGES_RECEIVED" else 0


def judge_uwb(raw):
    code, connected = raw.get("status"), contradict("tag_missing")
    if code == "BUSY":
        return "another program has the tag port open", connected + confirm("tag_busy") + contradict("uwb_usable")
    if code in SILENT:
        return "no tag packets in 4 s", connected + support("tag_silent") + \
            contradict("tag_busy", "ranges_ok", "no_anchors", "few_anchors", "uwb_usable")
    if code not in STREAMING:
        return f"no UWB measurement ({code})", []
    alive, packets = connected + contradict("tag_busy", "tag_silent"), raw["t2_packets"]
    if code == "T2_NO_VALID_RANGES":
        why = ", ".join(f"{k} x{v}" for k, v in (raw.get("range_statuses") or {}).items())
        return f"{packets} tag packets in 4 s, no usable range ({why})", \
            alive + support("no_anchors") + contradict("ranges_ok", "few_anchors", "uwb_usable")
    n, counts = anchors_seen(raw), raw.get("packets_by_valid_anchor_count") or {}
    facts = f"{packets} tag packets in 4 s, up to {n} anchors answered"
    if counts.get(0) or counts.get("0"):
        facts, alive = facts + ", some packets had none", alive + support("intermittent")
    if n >= st.MIN_ANCHORS_2D:
        return facts, alive + support("ranges_ok") + confirm("uwb_usable") + contradict("no_anchors", "few_anchors")
    return facts, alive + support("few_anchors") + contradict("no_anchors", "ranges_ok", "uwb_usable")


def judge_survey(windows):
    for raw in windows:
        if raw.get("status") not in SILENT + STREAMING:
            return judge_uwb(raw)
    counts = [anchors_seen(w) for w in windows]
    facts, alive = f"three 4 s windows, anchors answering: {counts}", contradict("tag_missing", "tag_busy")
    if all(w["status"] in SILENT for w in windows):
        return facts + ", no tag packets at all", alive + confirm("tag_silent") + \
            contradict("no_anchors", "few_anchors", "intermittent", "ranges_ok", "uwb_usable")
    alive += contradict("tag_silent")
    enough = [n >= st.MIN_ANCHORS_2D for n in counts]
    if not any(counts):
        return facts + ", no usable range in 12 s", alive + confirm("no_anchors") + \
            contradict("few_anchors", "intermittent", "ranges_ok", "uwb_usable")
    if all(enough):
        return facts, alive + confirm("ranges_ok", "uwb_usable") + contradict("no_anchors", "few_anchors", "intermittent")
    if all(counts) and not any(enough):
        return facts, alive + confirm("few_anchors") + contradict("no_anchors", "intermittent", "ranges_ok", "uwb_usable")
    return facts + ", ranges come and go", alive + confirm("intermittent") + \
        contradict("no_anchors", "few_anchors", "ranges_ok")


def judge_requirements(raw):
    return (f"anchor layout file {'present' if raw['layout'] else 'missing'}, position solver "
            f"{'installed' if raw['solver'] else 'not installed'}"), \
        (contradict if raw["layout"] else confirm)("no_layout") + (contradict if raw["solver"] else confirm)("no_solver")


# ---------- registered experiments ----------

@dataclass(frozen=True)
class Experiment:
    purpose: str
    seconds: float
    area: str     # evidence from this area is dropped if its hardware changes
    tests: tuple  # the only hypotheses this experiment may affect
    probe: str
    judge: object


EXPERIMENTS = {
    "auto_frame": Experiment("take one normal picture and measure brightness", 2.4, "camera",
                             CAMERA + ("camera_usable",), "frame", judge_frame),
    "long_exposure": Experiment("expose for one second to see if any scene is visible in the dark", 4.0, "camera",
                                CAMERA, "long_frame", judge_long),
    "port_check": Experiment("see if another program has the tag port open", 0.1, "uwb",
                             ("tag_busy",), "port", judge_port),
    "uwb_listen": Experiment("read tag packets once for 4 seconds", 4.2, "uwb",
                             UWB + ("uwb_usable",), "uwb", judge_uwb),
    "uwb_survey": Experiment("read tag packets three times to see if ranges come and go", 12.6, "uwb",
                             UWB + ("uwb_usable",), "uwb_windows", judge_survey),
    "requirements": Experiment("look for the anchor layout and the position solver", 0.1, "files",
                               ("no_layout", "no_solver"), "requirements", judge_requirements),
    "imu_sample": Experiment("read the motion sensor for 1 second", 1.2, "imu", IMU + ("imu_usable",), "imu", judge_imu),
    "imu_repeat": Experiment("read it twice, 2 seconds apart, and compare", 4.4, "imu",
                             IMU + ("imu_usable",), "imu_windows", judge_imu_repeat),
    "imu_profile": Experiment("compare gravity with and without the saved calibration", 1.2, "imu",
                              IMU + ("imu_usable",), "imu", judge_imu_profile),
}
# Wording for answers where the short name given to Qwen would claim too much.
FINDING = {**HYPOTHESES, "low_light": "too little light reaches the camera, and the lens is not fully covered"}
NEXT_STEP = {
    "low_light": "Add light, then ask again. A partial or translucent cover cannot be excluded.",
    "lens_covered": "Look at the lens and remove any cover. A completely dark room would look the same.",
    "too_bright": "Reduce the light or point the camera away from it.",
    "camera_busy": "Close the program that is using the camera.",
    "camera_missing": "Check the camera ribbon cable with the Pi switched off.",
    "tag_missing": "Connect the tag by USB.",
    "tag_busy": "Close the program that is reading the tag.",
    "tag_silent": "Reconnect the tag by USB and check that it runs the T2 firmware.",
    "no_anchors": "Check anchor power first, then distance, then that tag and anchors use the same configuration. "
                  "These causes cannot be told apart from the Pi.",
    "few_anchors": "Power or reposition anchors until at least three answer.",
    "intermittent": "Check line of sight and anchor power supply.",
    "no_layout": "Survey the anchor positions.",
    "no_solver": "Validate and install a position solver.",
    "imu_missing": "Check the wiring of the motion sensor.",
    "imu_busy": "Close the program that is using the motion sensor.",
    "imu_stuck": "Power-cycle the motion sensor and repeat the test.",
    "imu_offset": "Use calibrated values for tilt and acceleration. Motion detection is not affected.",
    "imu_moving": "Place the rig on a still surface and repeat the test.",
    "imu_config": "Review the sensor configuration. This tool does not change it.",
}


class Probes:
    """Live, bounded, read-only measurements. No saved images, no configuration writes."""

    def __init__(self, readers, layout_path):
        self.readers, self.layout_path = readers, layout_path

    def inventory(self):
        return self.readers.inventory()

    def frame(self):
        return self.readers.camera()

    def imu(self):
        return self.readers.imu()

    def uwb(self):
        return self.readers.uwb()

    def uwb_windows(self):
        return [self.uwb() for _ in range(3)]

    def imu_windows(self):
        first = self.imu()
        time.sleep(2)
        return [first, self.imu()]

    def port(self):
        from rpi import pi_uwb
        ports = list(pi_uwb.candidates())
        return {"in_use": pi_uwb.in_use(ports[0]) if len(ports) == 1 else None}

    def requirements(self):
        # No position solver exists in this build.
        return {"layout": bool(self.layout_path) and Path(self.layout_path).is_file(), "solver": False}

    def long_frame(self, run=subprocess.run):
        """One frame at a fixed 1 s exposure. The setting applies to this capture only."""
        try:
            out = run(["rpicam-still", "-n", "-t", "500", "--shutter", "1000000", "--gain", "8", "--width", "640",
                       "--height", "480", "--encoding", "yuv420", "-o", "-"], stdin=subprocess.DEVNULL,
                      capture_output=True, timeout=20)
        except subprocess.TimeoutExpired:
            return {"status": "TIMEOUT"}
        except OSError:
            return {"status": "COMMAND_ERROR"}
        if out.returncode:
            busy = re.search(rb"in use|busy|failed to acquire", out.stderr, re.I)
            return {"status": "BUSY" if busy else "CAMERA_ERROR"}
        if len(out.stdout) != 460800:
            return {"status": "UNEXPECTED_SIZE"}
        return {"status": "FRAME_RECEIVED", **scene_detail(out.stdout)}


def scene_detail(frame):
    """Brightness, and spread between 40x40 block means: averages out noise, keeps scene structure."""
    blocks = [sum(sum(frame[y * 640 + c:y * 640 + c + 40]) for y in range(r, r + 40, 2)) / 800
              for r in range(0, 480, 40) for c in range(0, 640, 40)]
    mean = sum(blocks) / len(blocks)
    spread = (sum((b - mean) ** 2 for b in blocks) / len(blocks)) ** 0.5
    return {"luma_mean": round(mean, 2), "block_std": round(spread, 2)}


# ---------- belief state ----------

class Case:
    """Evidence collected in one investigation, and the hypothesis statuses it justifies."""

    def __init__(self, problem, clock):
        self.name, self.problem, self.clock = problem, PROBLEMS[problem], clock
        self.evidence = {}  # source -> {area, at, effects}
        self.done = []

    def add(self, source, area, effects):
        self.evidence[source] = {"area": area, "at": self.clock(),
                                 "effects": [(h, e) for h, e in effects if h in self.problem.hypotheses]}

    def drop(self, area):
        """Forget evidence from hardware that changed, and allow its tests again."""
        self.evidence = {k: e for k, e in self.evidence.items() if e["area"] != area}
        self.done = [n for n in self.done if EXPERIMENTS[n].area != area]

    def current(self):
        return {k: e for k, e in self.evidence.items() if self.clock() - e["at"] <= MAX_EVIDENCE_AGE_S}

    def statuses(self):
        seen = {h: {} for h in self.problem.hypotheses}
        for source, e in self.current().items():
            for h, effect in e["effects"]:
                seen[h].setdefault(effect, set()).add(source)
        out = {}
        for h, effects in seen.items():
            if "confirms" in effects:
                out[h] = UNKNOWN if "contradicts" in effects else CONFIRMED  # a real conflict settles nothing
            elif "contradicts" in effects:
                out[h] = CONTRADICTED  # "ruled out" outweighs "merely consistent with"
            else:
                out[h] = SUPPORTED if "supports" in effects else UNKNOWN
        # Dark at normal exposure, and a scene appears with more light. Neither frame shows this alone.
        if out.get("low_light") == SUPPORTED and {"auto_frame", "long_exposure"} <= seen["low_light"]["supports"]:
            out["low_light"] = CONFIRMED
        return out

    def open(self):
        """Hypotheses that a further experiment could still settle."""
        s = self.statuses()
        if not self.problem.single_cause:
            return [h for h, v in s.items() if v == UNKNOWN]
        if CONFIRMED in s.values():
            return []
        left = [h for h, v in s.items() if v != CONTRADICTED]
        # Low light is the one cause that two supporting frames together can confirm.
        return left if len(left) > 1 or any(s[h] == UNKNOWN or h == "low_light" for h in left) else []

    def eligible(self, links):
        unsettled = set(self.open())
        return [n for n, x in EXPERIMENTS.items()
                if n not in self.done and unsettled & set(x.tests) and links.get(x.area, True)]

    def baseline(self, options):
        """Deterministic choice: settles the most open hypotheses, then the quickest."""
        unsettled = set(self.open())
        return min(options, key=lambda n: (-len(unsettled & set(EXPERIMENTS[n].tests)), EXPERIMENTS[n].seconds, n))


def problem_experiments(problem):
    wanted = set(PROBLEMS[problem].hypotheses)
    return [n for n, x in EXPERIMENTS.items() if wanted & set(x.tests)]


SYSTEM = (
    "You are the diagnostic scientist of a Raspberry Pi sensor rig with a camera, a motion sensor (IMU) and a UWB "
    "radio tag that measures distances to anchors. Work like an engineer: use the user's clues, but let measurements "
    "overrule them. Reply with one name only.\nProblems:\n" +
    "\n".join(f"{n}: {p.question}" for n, p in PROBLEMS.items()) + "\nunsupported: anything else\nHypotheses:\n" +
    "\n".join(f"{n}: {text}" for n, text in HYPOTHESES.items()) + "\nTests:\n" +
    "\n".join(f"{n}: {x.purpose}" for n, x in EXPERIMENTS.items()))


class InvestigationLLM(pa.LLM):
    system, context, cache_name = SYSTEM, 2048, "investigate"

    def complete(self, text):
        return self.send([{"role": "user", "content": text}], PROBLEMS)

    def send(self, messages, options):
        # The grammar allows only registered names, so Qwen cannot write commands or measurements.
        return self.post("/v1/chat/completions", {
            "model": MODEL_ALIAS, "temperature": 0, "max_tokens": 12, "id_slot": 0, "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            "grammar": "root ::= " + " | ".join(f'"{o}"' for o in options),
            "messages": [{"role": "system", "content": self.system}, *messages]})

    def choose(self, messages, options):
        if not self.enabled:
            raise RuntimeError("LLM disabled")
        call = {"ok": False, "latency_s": 0.0, "cooldown_s": 0.0}
        self.calls.append(call)
        call["cooldown_s"] = self.cool()
        start = time.monotonic()
        try:
            body = self.send(messages, options)
            raw, timings = body["choices"][0]["message"]["content"].strip(), body.get("timings") or {}
            call.update(prompt_tokens=timings.get("prompt_n"), cached_tokens=timings.get("cache_n"),
                        generated_tokens=timings.get("predicted_n"))
            if raw not in options:
                raise ValueError("invalid choice " + raw[:60])
            call["ok"] = True
            return raw
        finally:
            call["latency_s"] = round(time.monotonic() - start, 2)


class Investigator(pa.Agent):
    LLM = InvestigationLLM
    intro = ("INVESTIGATE | Describe a problem in English. Examples: 'Why is localization unavailable?', 'The picture "
             "is black, is something covering the lens?', 'Can I trust the IMU?'. Type q to quit.")

    def __init__(self, board, readers, memory, llm, emit=print, layout_path=None, live=None, probes=None,
                 policy=None, rng=None):
        super().__init__(board, readers, memory, llm, emit=emit, layout_path=layout_path, live=live,
                         max_actions=MAX_EXPERIMENTS)
        self.probes = probes or Probes(readers, layout_path)
        self.policy = policy or ("qwen" if llm.enabled else "rules")
        self.rng = rng or random.Random(0)

    # ---------- Qwen choices ----------
    def ask(self, log, stage, text, options, baseline=None):
        """Record Qwen's proposal. It is accepted only after validation by the caller."""
        entry = {"stage": stage, "proposal": None, "baseline": baseline, "accepted": False, "reason": None}
        log["decisions"].append(entry)
        log["messages"].append({"role": "user", "content": text})
        try:
            entry["proposal"] = self.llm.choose(log["messages"], options)
            entry["latency_s"] = self.llm.calls[-1]["latency_s"]
            log["messages"].append({"role": "assistant", "content": entry["proposal"]})
        except Exception as exc:
            log["messages"].pop()
            self.perf["llm_fallbacks"] += 1
            entry["reason"] = f"model unavailable: {str(exc)[:80]}"
            self.step("REJECT", entry["reason"])
        return entry

    def classify_problem(self, text, log):
        hits = [p for p, pattern in TOPICS.items() if re.search(pattern, text, re.I)]
        if "capabilities" in hits:  # "the camera failed, what remains?" names the fault, not the question
            return "capabilities", "rules"
        if len(hits) == 1 or self.policy != "qwen":
            return hits[0] if hits else "unsupported", "rules"
        entry = self.ask(log, "problem", f'The user says: "{text}" Which problem is this?', [*PROBLEMS, "unsupported"],
                         hits[0] if hits else "unsupported")
        log["messages"].clear()
        entry["accepted"] = entry["proposal"] is not None
        return (entry["proposal"], "Qwen") if entry["accepted"] else (entry["baseline"], "rules")

    def select(self, case, options, log, notes):
        """Return (experiment, selected_by, why)."""
        baseline, unsettled = case.baseline(options), case.open()
        if len(options) == 1:
            return baseline, "only option", "the only remaining test that can change the conclusion"
        if self.policy == "random":
            return self.rng.choice(options), "random", "random control"
        why = "can settle: " + ", ".join(h for h in unsettled if h in EXPERIMENTS[baseline].tests)
        # Independent checks must all be made, so choosing an order cannot save a test: Qwen is not asked.
        if self.policy == "rules" or not case.problem.single_cause:
            return baseline, "rules", why
        entry = self.ask(log, "hypothesis", f"{notes} Still possible: {', '.join(unsettled)}. Most likely?",
                         case.problem.hypotheses)
        lead = entry["proposal"]
        if lead is None:
            return baseline, "rules (Qwen unavailable)", why
        useful = [n for n in options if lead in EXPERIMENTS[n].tests]
        if lead not in unsettled or not useful:
            entry["reason"] = "already settled by evidence" if lead not in unsettled else "no remaining test for it"
            self.step("REJECT", f"hypothesis {lead}: {entry['reason']}. Rules choose {baseline}")
            return baseline, "rules (Qwen rejected)", why
        entry["accepted"], log["lead"] = True, lead
        self.step("HYPOTHESIS", f"Qwen pursues {lead}: {HYPOTHESES[lead]}")
        if len(useful) == 1:
            return useful[0], "Qwen (hypothesis)", f"the only remaining test for {lead}"
        entry = self.ask(log, "experiment", f"Best test for {lead}: {', '.join(useful)}?",
                         problem_experiments(case.name), baseline)
        name = entry["proposal"]
        if name in useful:
            entry["accepted"] = True
            return name, "Qwen", f"to test {lead}"
        best = case.baseline(useful)
        if name is None:
            return best, "rules (Qwen unavailable)", f"to test {lead}"
        entry["reason"] = "already done" if name in case.done else f"cannot test {lead} now"
        self.step("REJECT", f"test {name}: {entry['reason']}. Rules choose {best}")
        return best, "rules (Qwen rejected)", f"to test {lead}"

    # ---------- loop ----------
    def scan(self, case, first=False):
        """Passive look at connected hardware. A change drops the evidence from that hardware."""
        def links():
            return {"uwb": self.board.uwb_link(), "camera": self.board.link_status("camera")}
        before = links()
        inventory = self.probes.inventory()
        events = self.board.update_inventory(inventory)
        after = links()
        changed = [] if first else [a for a in before if before[a] != after[a]]
        for area in changed:
            case.drop(area)
        if events:
            self.report_events(events)
        text, effects = judge_scan(inventory)
        case.add("scan", "scan", effects)
        return text, {"uwb": after["uwb"] == "JLINK_CANDIDATE", "camera": after["camera"] == st.CONNECTED}, changed

    def record_state(self, name, raw):
        """Show the newest reading on the dashboard's sensor cards."""
        builder = None if name == "long_exposure" else \
            {"camera": st.from_camera, "imu": st.from_imu}.get(EXPERIMENTS[name].area) or \
            (st.from_uwb if name.startswith("uwb_") else None)
        if builder:
            self.board.record(builder(raw[-1] if isinstance(raw, list) else raw,
                                      {"tool": name, "run_id": self.run_id}, self.board.clock()))

    def handle(self, text, problem=None):
        text = " ".join(str(text).split())[:pa.MAX_REQUEST_CHARS]
        start, first_call = self.board.clock(), len(self.llm.calls)
        self.perf["requests"] += 1
        log = {"utc": pa.utc(), "question": text, "problem": problem, "problem_source": "given", "policy": self.policy,
               "steps": [], "decisions": [], "hypotheses": {}, "lead": None, "conclusion": None, "messages": []}
        self.live.update(goal=text, intent=None, timeline=[], decisions=[], answer=None, busy=True, investigation=None)
        self.emit("")
        self.step("GOAL", text)
        outcome, failure, case = "ANSWERED", None, None
        try:
            if self._change_request(text):
                log.update(problem="unsupported", problem_source="safety guard")
            elif problem is None:
                log["problem"], log["problem_source"] = self.classify_problem(text, log)
            self.live.update(intent=log["problem"])
            if log["problem"] == "unsupported":
                answer = ("I can investigate localization, UWB ranges, the camera, the motion sensor, and what still works "
                          "after a failure. I do not move, configure or calibrate hardware.")
            else:
                case = Case(log["problem"], self.board.clock)
                self.investigate(case, text, log, start)
                answer, outcome = self.conclude(case, log)
        except Exception as exc:  # never leave an investigation half-reported
            outcome, failure = "ERROR", f"{type(exc).__name__}: {exc}"[:300]
            answer = f"Investigation stopped by an internal error: {failure}"
        calls = self.llm.calls[first_call:]
        log.update(outcome=outcome, failure=failure, answer=answer, tests=len(log["steps"]), llm_calls=len(calls),
                   llm_s=round(sum(c["latency_s"] for c in calls), 2), duration_s=round(self.board.clock() - start, 2))
        self.step("ANSWER", f"({log['tests']} tests, {log['llm_calls']} Qwen calls, {log['duration_s']} s)\n{answer}")
        del log["messages"]
        if self.memory:
            log["id"] = self.memory.log_investigation(log)
            self.emit(f"[REMEMBER] investigation #{log['id']} stored, outcome {outcome}")
        self.show(case, log)
        self.live.update(answer=answer, busy=False)
        return log

    def show(self, case, log):
        if case:
            log["hypotheses"] = case.statuses()
        self.live.update(investigation={k: v for k, v in log.items() if k != "messages"})

    def investigate(self, case, text, log, start):
        seen, links, _ = self.scan(case, first=True)
        self.step("OBSERVE", f"{seen}. Investigating {case.name}: {case.problem.question}")
        notes = f'The user says: "{text}"'
        self.show(case, log)
        while len(log["steps"]) < MAX_EXPERIMENTS:
            options = case.eligible(links)
            if not options:
                return
            if self.board.clock() - start > TIME_LIMIT_S:
                self.step("OBSERVE", "time limit reached, no further tests")
                return
            asked, baseline = len(log["decisions"]), case.baseline(options)
            name, by, why = self.select(case, options, log, notes)
            _, links, changed = self.scan(case)  # a model call takes seconds, so look again
            if changed:
                self.step("OBSERVE", f"{', '.join(changed)} hardware changed, its earlier evidence was dropped")
                if name not in case.eligible(links):
                    notes = f"Hardware changed: {', '.join(changed)}."
                    log["steps"].append({"utc": pa.utc(), "test": name, "selected_by": by, "why": why, "ok": False,
                                         "observed": "not run: the hardware changed", "changes": [], "seconds": 0,
                                         "raw": None, "baseline": baseline, "proposals": log["decisions"][asked:]})
                    continue
            before, experiment, began = case.statuses(), EXPERIMENTS[name], time.monotonic()
            self.step("EXPERIMENT", f"{name} [{by}]: {why}")
            try:
                raw = getattr(self.probes, experiment.probe)()
                seen, effects = experiment.judge(raw)
                self.record_state(name, raw)
            except Exception as exc:  # a failed test is not evidence
                raw, seen, effects = None, f"test failed ({type(exc).__name__}: {exc})"[:200], []
            took = round(time.monotonic() - began, 2)
            case.done.append(name)
            case.add(name, experiment.area, [(h, e) for h, e in effects if h in experiment.tests])
            after = case.statuses()
            changes = [{"hypothesis": h, "from": before[h], "to": after[h]} for h in after if before[h] != after[h]]
            log["steps"].append({"utc": pa.utc(), "test": name, "selected_by": by, "why": why, "ok": bool(effects),
                                 "observed": seen, "changes": changes, "seconds": took, "raw": raw,
                                 "baseline": baseline, "proposals": log["decisions"][asked:]})
            self.perf["tool_calls"] += 1
            self.perf["tool_success" if effects else "tool_failed"] += 1
            self.perf["tool_latency_s"].setdefault(name, []).append(took)
            self.resources()
            self.step("EVIDENCE", f"{seen} | " + ("; ".join(f"{c['hypothesis']} {c['from']} -> {c['to']}" for c in changes)
                                                  or "no change"))
            notes = f"Result of {name}: {seen}."
            self.show(case, log)

    def conclude(self, case, log):
        _, _, changed = self.scan(case)  # an unplugged sensor must not be reported as working
        if changed:
            self.step("OBSERVE", f"{', '.join(changed)} hardware changed before the conclusion, its evidence was dropped")
        s, single = case.statuses(), case.problem.single_cause
        found = {level: [h for h, v in s.items() if v == level] for level in (CONFIRMED, SUPPORTED, CONTRADICTED, UNKNOWN)}
        causes = found[CONFIRMED] or found[SUPPORTED]
        # Several supported causes at once means the evidence has not separated them.
        level = CONFIRMED if found[CONFIRMED] else SUPPORTED if len(causes) == 1 or (causes and not single) else UNKNOWN
        log["conclusion"] = {"level": level, "causes": causes if level != UNKNOWN else [], **found}

        def words(names):
            return "; ".join(FINDING[h] for h in names)
        if not single:
            lines = [f"- {v.upper()}: {FINDING[h]}" for h, v in s.items()]
            causes = found[CONFIRMED] + found[SUPPORTED]
        elif level == CONFIRMED:
            lines = [f"Confirmed: {words(causes)}."]
        elif level == SUPPORTED:
            lines = [f"Most likely, not confirmed: {words(causes)}."]
        else:
            lines = [f"No conclusion. Still possible: {words(found[SUPPORTED] + found[UNKNOWN])}."]
            causes = []
        if single and found[CONTRADICTED]:
            lines.append(f"Ruled out: {words(found[CONTRADICTED])}.")
        if single and level != UNKNOWN and found[UNKNOWN]:
            lines.append(f"Not settled: {words(found[UNKNOWN])}.")
        lines += ["Next: " + NEXT_STEP[h] for h in causes if h in NEXT_STEP]
        ages = [case.clock() - e["at"] for k, e in case.current().items() if k != "scan"]
        lines.append(f"Based on {len(ages)} test(s) made in the last {max(1, max(ages)):.0f} s." if ages
                     else "Based on the hardware scan only.")
        settled = level != UNKNOWN and (single or not found[UNKNOWN] or "tag_missing" in found[CONFIRMED])
        self.step("CONCLUDE", f"{level}: {', '.join(causes) or 'nothing established'}")
        return "\n".join(lines), "ANSWERED" if settled else "INCOMPLETE"

    def poll_hardware(self):
        events = self.board.update_inventory(self.probes.inventory())
        if events:
            self.report_events(events)
            self.publish()
