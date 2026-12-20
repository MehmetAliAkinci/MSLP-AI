"""Physical AI v0.1 — bounded tool-using agent, no physical actuators."""
from __future__ import annotations

import argparse
import json
import math
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path


CATALOG = {
    "discover": "Discover the currently available hardware and capabilities.",
    "read_uwb": "Read current UWB ranges and known anchor coordinates; solve local XY only with >=3 usable non-collinear anchors.",
    "read_imu": "Read an estimated relative displacement; cannot establish absolute position on its own.",
    "read_camera": "Read a mock OCR observation; a sign is a place clue, not proof of address or metric coordinates.",
    "scan_wifi": "Read mock network names; these are clues, not verified geolocation.",
    "finish": "Return the current validated estimate, or explicitly report insufficient evidence. Consider useful available sources first.",
}
CAPABILITIES = {
    "uwb": "range to anchors",
    "imu": "relative displacement estimate",
    "camera": "visual text observation",
    "wifi": "visible network names",
}


def solve_xy(rows):
    """Linear least squares for 2D squared-range equations."""
    if len(rows) < 3:
        return None
    x0, y0, r0 = rows[0]
    aa = ab = bb = ac = bc = 0.0
    for x, y, r in rows[1:]:
        a, b = 2*(x-x0), 2*(y-y0)
        c = r0*r0-r*r+x*x+y*y-x0*x0-y0*y0
        aa += a*a; ab += a*b; bb += b*b; ac += a*c; bc += b*c
    det = aa*bb-ab*ab
    if abs(det) < 1e-9:
        return None
    x, y = (bb*ac-ab*bc)/det, (aa*bc-ab*ac)/det
    residual = math.sqrt(sum((math.hypot(x-a, y-b)-r)**2 for a,b,r in rows)/len(rows))
    return {"x_m": round(x, 4), "y_m": round(y, 4), "range_residual_m": round(residual, 4)}


@dataclass
class Scenario:
    name: str
    devices: set[str]
    anchors: int = 4
    truth: tuple[float,float] = (1.2, 0.6)
    displacement: tuple[float,float] = (0.2, 0.1)


@dataclass
class World:
    scenario: Scenario
    last_fix: dict | None = None
    discovered: bool = False
    used: set[str] = field(default_factory=set)
    observations: list[dict] = field(default_factory=list)
    estimate: dict | None = None
    clues: list[str] = field(default_factory=list)

    def available(self):
        if not self.discovered:
            return ["discover"]
        tools = [f"read_{x}" for x in ("uwb", "imu", "camera") if x in self.scenario.devices]
        if "wifi" in self.scenario.devices:
            tools.append("scan_wifi")
        return [t for t in tools if t not in self.used] + ["finish"]

    def result(self):
        return {"position": self.estimate, "place_clues": self.clues,
                "geographic_position": None, "data_source": "SYNTHETIC FIXTURE",
                "status": self.estimate["status"] if self.estimate else "NO_METRIC_FIX"}

    def execute(self, tool):
        if tool not in self.available():
            raise ValueError(f"Unavailable or already-used tool: {tool}")
        self.used.add(tool)
        s = self.scenario
        if tool == "discover":
            self.discovered = True
            out = {"devices": {d: CAPABILITIES[d] for d in sorted(s.devices)},
                   "prior_local_fix": self.last_fix is not None}
        elif tool == "read_uwb":
            anchors = [(0.,0.), (4.,0.), (4.,3.), (0.,3.)][:s.anchors]
            rows = [(x,y,math.hypot(s.truth[0]-x,s.truth[1]-y)) for x,y in anchors]
            solution = solve_xy(rows)
            out = {"anchor_count": len(rows), "solution": solution}
            if solution is not None and solution["range_residual_m"] <= .15:
                self.estimate = {**solution, "frame": "fixture_arena", "status": "LOCAL_FIX", "method": "UWB"}
                self.last_fix = dict(self.estimate)
        elif tool == "read_imu":
            dx,dy = s.displacement
            out = {"dx_m": dx, "dy_m": dy, "note": "Synthetic displacement, not raw IMU integration"}
            if self.estimate and self.estimate["status"] == "LOCAL_FIX":
                out["note"] += "; current UWB fix retained"
            elif self.last_fix:
                self.estimate = {"x_m": round(self.last_fix["x_m"]+dx,4), "y_m": round(self.last_fix["y_m"]+dy,4),
                                 "frame": self.last_fix["frame"], "status": "DEGRADED", "method": "prior UWB + relative IMU", "uncertainty": "unknown; growing"}
            else:
                self.estimate = {"x_m": dx, "y_m": dy, "frame": "arbitrary_start", "status": "RELATIVE_ONLY", "method": "IMU", "uncertainty": "unknown; growing"}
        elif tool == "read_camera":
            self.clues.append("Mock OCR: COZONE")
            out = {"text": "COZONE", "verified_address": False}
        elif tool == "scan_wifi":
            self.clues.append("Mock SSID: ODTU-Teknokent")
            out = {"ssids": ["ODTU-Teknokent", "Guest"], "verified_address": False}
        else:
            out = self.result()
        self.observations.append({"tool": tool, "output": out})
        return out


def ollama_decision(world, model):
    prompt = {"goal": "Determine position as reliably as possible. Use relevant tools, do not invent a location.",
              "allowed_tools": {t: CATALOG[t] for t in world.available()},
              "observations": world.observations, "validated_state": world.result()}
    payload = {"model": model, "stream": False, "think": False,
               "format": {"type":"object", "properties":{"tool":{"type":"string","enum":world.available()},"reason":{"type":"string"}}, "required":["tool","reason"],"additionalProperties":False},
               "options": {"temperature": 0, "num_predict": 120, "num_ctx": 2048},
               "messages": [{"role":"system","content":"You are a physical AI planner. Select exactly one available tool each turn. Provide a brief factual justification in English. Prefer current metric evidence; when unavailable use relative or place clues. Discover first, and finish only when the evidence is sufficient or all useful tools are tried. Never fabricate measurements. Tools contain synthetic data in this prototype."},
                            {"role":"user","content":json.dumps(prompt)}]}
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req, timeout=90) as response:
        result = json.load(response)
    return json.loads(result["message"]["content"])


def baseline_decision(world, _model=None):
    """Deterministic comparison, explicitly not an AI planner."""
    return {"tool": world.available()[0], "reason": "Deterministic baseline: first available tool"}


def run(world, planner, model, emit=print):
    events = []
    for _ in range(7):
        start = time.monotonic()
        d = planner(world, model)
        if not isinstance(d, dict) or not isinstance(d.get("reason"), str) or d.get("tool") not in world.available():
            raise ValueError("Invalid model response; no tool executed")
        tool = d["tool"]
        out = world.execute(tool)
        event = {"scenario": world.scenario.name, "tool": tool, "reason": d["reason"], "output": out,
                 "decision_seconds": round(time.monotonic()-start,3)}
        events.append(event)
        emit(json.dumps(event, ensure_ascii=False))
        if tool == "finish":
            return events
    raise RuntimeError("Agent exceeded action budget")


def scenarios():
    return [Scenario("01_no_sensors", set()),
            Scenario("02_place_clues", {"camera","wifi"}),
            Scenario("03_uwb_fix", {"uwb","imu"}),
            Scenario("04_anchor_loss", {"uwb","imu"}, anchors=1, truth=(1.4,.7))]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["ai","baseline"], default="ai")
    p.add_argument("--model", default="qwen3:4b")
    p.add_argument("--scenario", choices=["all","01_no_sensors","02_place_clues","03_uwb_fix","04_anchor_loss"], default="all")
    p.add_argument("--log", type=Path, default=Path("run.jsonl"))
    args = p.parse_args()
    print(f"MODE={args.mode} | SOURCE=SYNTHETIC FIXTURE | model={args.model if args.mode=='ai' else 'none'}")
    planner = ollama_decision if args.mode == "ai" else baseline_decision
    last = None
    with args.log.open("w", encoding="utf-8") as log:
        def emit(line):
            print(line, flush=True)
            log.write(line+"\n"); log.flush()
        for s in scenarios():
            if args.scenario not in ("all",s.name): continue
            w = World(s, last_fix=last)
            run(w, planner, args.model, emit)
            last = w.last_fix


if __name__ == "__main__":
    main()
