"""Measure the paired PC helper with the project's local model: latency, valid replies and objective understanding.

Run on Windows:  python pc_bench.py      Uses loopback only and stops the model at the end.
"""
import json
import statistics
import time

import pc_compute
from engineering import core, experiments, providers, solutions, tools

# The first seven shaped the prompt, so only the second set says how well it generalises.
# Expected answers were fixed before each set was first run.
TUNED = (
    ("The heading slowly turns when nobody touches the box. Find out how well we can correct that.", "gyroscope"),
    ("When the device sits on the table the spin reading is not zero. Characterise that offset.", "gyroscope"),
    ("Find out how steady the measured down direction is on the desk.", "accelerometer"),
    ("The radio tag returns no distances. Find out why.", "uwb"),
    ("We want to know where the device is in the room without extra hardware. What is holding us back?", "localization"),
    ("Write a birthday message for my colleague.", "unsupported"),
    ("Which stocks should I buy this week?", "unsupported"),
)
UNSEEN = (
    ("After an hour on the shelf the estimated yaw is off by several degrees. Quantify the cause.", "gyroscope"),
    ("Our turn rate reads about one degree per second at rest. How large is it really and is it stable?", "gyroscope"),
    ("Check whether the board is really flat according to its own sensors, and how repeatable that is.", "accelerometer"),
    ("How consistent is the one g reading over time?", "accelerometer"),
    ("Distances to the fixed beacons never show up. Diagnose it.", "uwb"),
    ("Tell me what we would still need before the robot can report its coordinates.", "localization"),
    ("How far off would our spot on the floor plan be today?", "localization"),
    ("Summarise the plot of a famous novel.", "unsupported"),
    ("Book a table for two tonight.", "unsupported"),
    ("What is the capital of Norway?", "unsupported"),
)
FACTS = {"windows": 300, "window_noise_if_white": .0235, "spread_over_noise": 1.3, "temperature": {"span_c": 1.5}}


def main():
    helper = pc_compute.Helper()
    server, link = pc_compute.serve(helper)
    pc = providers.PairedPC(lambda: link)
    try:
        print("HEALTH", json.dumps(helper.health()))
        agent = core.Core.__new__(core.Core)
        agent.router = providers.Router([pc])
        seconds = []
        for label, questions in (("TUNED", TUNED), ("UNSEEN", UNSEEN)):
            right = 0
            for text, want in questions:
                pc.failed()
                start = time.monotonic()
                wanted, source, why = agent.interpret(text)
                seconds.append(round(time.monotonic() - start, 2))
                expected = None if want == "unsupported" else [core.CHOICE_EVIDENCE[want]]
                right += wanted == expected
                print(label, "ok " if wanted == expected else "MISS", seconds[-1], "s |", want, "|", wanted, "|", source, "|", why)
            print(f"{label} {right}/{len(questions)} correct")
        print(f"LATENCY first {seconds[0]} s (loads the model), later median {statistics.median(seconds[1:])} s")
        board = [{"solution": s, "rms": r} for s, r in (("mean(history)", .0281), ("ema(3600, history)", .0284), (experiments.INCUMBENT, .0312), ("zero", 1.49))]
        start = time.monotonic()
        reply = pc.ask(tools.proposal_messages("gyro_bias", FACTS, board, 600), tools.PROPOSALS, 700)
        valid = 0
        for item in reply["solutions"]:
            try:
                solutions.parse(item["solution"])
                valid, note = valid + 1, "valid"
            except solutions.Invalid as exc:
                note = "rejected: " + str(exc)
            print("PROPOSE", item["solution"], "|", note, "|", item["why"])
        print(f"PROPOSE {valid}/{len(reply['solutions'])} valid in {time.monotonic() - start:.1f} s | GPU after {pc_compute.gpu()}")
    finally:
        pc_compute.close(server)


if __name__ == "__main__":
    main()
