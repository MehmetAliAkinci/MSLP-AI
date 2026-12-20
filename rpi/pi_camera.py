"""One explicit OV5647 still test, no persistent image or pixel transport."""
import json
import math
import re
import subprocess
import time
from statistics import median


def check(run=subprocess.run):
    def invoke(*args):
        return run(["rpicam-still", *args], stdin=subprocess.DEVNULL,
                   capture_output=True, timeout=15, check=True)

    try:
        devices = invoke("--list-cameras")
        listing = (devices.stdout + b"\n" + devices.stderr).decode(errors="replace")
        matches = set(re.findall(r"^\s*(\d+)\s*:\s*ov5647\b", listing, re.M | re.I))
        if len(matches) != 1:
            return {"status":"NO_UNIQUE_OV5647", "matches":len(matches)}
        index = matches.pop()
        frame = invoke("--camera", index, "-n", "-t", "1500", "--width", "640",
                       "--height", "480", "--encoding", "yuv420", "-o", "-").stdout
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode(errors="replace")[-500:]
        busy = re.search("busy|in use|already acquired|pipeline handler in use", detail, re.I)
        return {"status":"BUSY" if busy else "CAMERA_ERROR","detail":detail}
    except subprocess.TimeoutExpired:
        return {"status":"TIMEOUT"}
    except OSError as exc:
        return {"status":"COMMAND_ERROR","detail":str(exc)}
    n = 640 * 480
    if len(frame) != n * 3 // 2:
        return {"status":"UNEXPECTED_SIZE","received":len(frame),"expected":n*3//2}
    y = frame[:n]
    mean = sum(y)/n
    std = (sum((v-mean)**2 for v in y)/n)**0.5
    return {"status":"FRAME_RECEIVED", "sensor":"ov5647", "index":int(index),
            "resolution":"640x480","bytes":len(frame),"luma_mean":round(mean,2),
            "luma_std":round(std,2),"low_contrast":std < 5}


def cover_test(capture=check, prompt=input):
    phases = {}
    for label, instruction in [
        ("open", "Aim at a well-lit, detailed scene. Leave the lens OPEN."),
        ("covered", "COVER the lens completely with an opaque object."),
        ("reopened", "UNCOVER the lens. Keep the original scene in view."),
    ]:
        if prompt(instruction+" Press Enter when ready (q to stop): ").strip():
            return {"status":"CANCELLED"}
        samples = []
        for i in range(3):
            print(f"{label} {i+1}/3 - hold still", flush=True)
            sample = capture()
            if sample["status"] != "FRAME_RECEIVED":
                return {"status":"INCOMPLETE","phase":label,"error":sample}
            samples.append(sample)
        phases[label] = {key:median(s[key] for s in samples)
                         for key in ("luma_mean","luma_std")}
        print(json.dumps({label:phases[label]}), flush=True)
    before, covered, after = phases.values()
    # Exploratory thresholds, not a diagnosis of physical obstruction.
    contrast = before["luma_std"]
    recovered = all(abs(after[k]-before[k]) <= max(3,0.25*before[k]) for k in before)
    drop = covered["luma_std"] <= 0.5*min(contrast,after["luma_std"])
    if contrast < 10:
        status = "WEAK_BASELINE"
    elif not recovered:
        status = "BASELINE_NOT_RESTORED"
    elif drop:
        status = "REVERSIBLE_CONTRAST_DROP"
    else:
        status = "NO_CLEAR_CONTRAST_DROP"
    return {"status":status,"medians":phases,
            "joint_trend":trend([(v["luma_mean"], v["luma_std"]) for v in phases.values()])}


def camera_loop(facts, choose, capture=check):
    from rpi.pi_inventory import recommend
    print(json.dumps({"inventory":facts}), flush=True)
    if facts["camera_drivers"].count("ov5647") != 1 or not facts["unicam_nodes"]:
        return {"status":"SKIPPED", "reason":"No unique OV5647 with Unicam evidence"}
    proposal = recommend(facts, choose)
    print(json.dumps(proposal), flush=True)
    if proposal.get("choice") != "check_frame":
        return {"status":"SKIPPED", "reason":"Frame check was not selected"}
    result = capture()
    summary = {k:v for k,v in result.items() if k in
               ("status","bytes","resolution","luma_mean","luma_std","low_contrast")}
    print(json.dumps({"measurement":summary}), flush=True)
    verified = result["status"] == "FRAME_RECEIVED"
    expected = "inspect_scene" if verified and result["low_contrast"] else (
        "frame_ok" if verified else "wait" if result["status"] == "BUSY" else "inspect_error")
    actions = {"frame_ok":"One frame received. Continuous video and focus remain untested.",
               "inspect_scene":"Low contrast. Check scene lighting and lens cover.",
               "wait":"Camera busy. Wait until it is idle.",
               "inspect_error":"Check capture diagnostics before retrying."}
    schema = {"type":"object","properties":{"intent":{"type":"string","enum":list(actions)}},
              "required":["intent"],"additionalProperties":False}
    review = choose("Classify this single camera measurement. "+json.dumps(actions),
                    json.dumps(summary),schema)
    return {"status":result["status"], "frame_verified":verified,
            "model_review":review, "agrees_with_check":review==expected,
            "conclusion":actions[expected]}


def replay_cases():
    return [
        ("synthetic", [(118,46),(121,45),(117,47)], "stable"),
        ("pi4_replay", [(127.94,57.62),(12.05,3.10),(128.23,55.21)], "recovered"),
        ("synthetic", [(141,60),(18,4),(16,3)], "persistent"),
    ]


def trend(values):
    """Conservative joint brightness and contrast rule for three phase medians."""
    if len(values)!=3 or any(len(row)!=2 or not all(
            type(x) in (int,float) and 0<=x<=255 and math.isfinite(x) for x in row) for row in values):
        return "uncertain"
    base, middle, end = values
    if min(base) < 10:
        return "uncertain"
    def near(pair):
        return all(abs(x-b)<=max(3,0.25*b) for x,b in zip(pair,base))
    def low(pair):
        return all(x<=0.5*b for x,b in zip(pair,base))
    if near(middle) and near(end):
        return "stable"
    if low(middle):
        if near(end):
            return "recovered"
        if low(end):
            return "persistent"
    return "uncertain"


def planning_inputs():
    observations = {
        "stable":"Both readings stayed near their initial levels.",
        "persistent":"Brightness and contrast fell sharply and are still low.",
        "recovered":"Brightness and contrast fell sharply, then both returned to baseline.",
        "uncertain":"The data do not establish a clear joint trend.",
    }
    policy = {"stable":"monitor","persistent":"inspect_scene",
              "recovered":"repeat_event","uncertain":"collect_baseline"}
    actions = {
        "monitor":"Continue routine monitoring if there was no significant change.",
        "inspect_scene":"Check light and lens if the image remains dark and flat.",
        "repeat_event":"Test reproducibility of a temporary loss under fixed lighting.",
        "collect_baseline":"Collect more reference frames when evidence is inconclusive.",
    }
    schema = {"type":"object","properties":{"intent":{"type":"string","enum":list(actions)}},
              "required":["intent"],"additionalProperties":False}
    prompt = "Suggest one next camera check. Do not infer a physical cause. "+json.dumps(actions)
    return observations, policy, actions, schema, prompt


def live_cover(pid, *, choose=None, capture=check, prompt=input):
    """Keep the Pi model loaded until the operator exits. No automatic follow-up."""
    if choose is None:
        from rpi.pi_agent import constrained_choice as choose
    observations, policy, actions, schema, instruction = planning_inputs()
    def suggest(observation):
        return choose(instruction, observation, schema, single_message=True)
    print("Warming up with a synthetic example. No camera access yet.", flush=True)
    suggest(observations["stable"])
    while True:
        result = cover_test(capture, prompt)
        if result["status"] == "CANCELLED":
            return True
        if result["status"] == "INCOMPLETE":
            print(json.dumps(result),flush=True)
        else:
            key = result["joint_trend"]
            print("Measured trend:", key, "-", observations[key], flush=True)
            print("Requesting a local recommendation...", flush=True)
            start = time.monotonic()
            proposal = suggest(observations[key])
            print(json.dumps(dict(model_proposal=proposal, advice=actions[proposal],
                                  reference=policy[key], matches_reference=proposal==policy[key],
                                  seconds=round(time.monotonic()-start,2), actions_executed=0)),flush=True)
        if prompt("Repeat the experiment? (y to repeat, Enter to exit): ").strip().lower() != "y":
            return True


def plan_cover(pid, choose=None, *, scores=None):
    """Score the numeric rule and the model's recommendation independently."""
    if choose is None:
        from rpi.pi_agent import constrained_choice as choose
    cases = replay_cases() + [
        ("synthetic", [(132,54),(124,6),(130,52)], "uncertain")
    ]
    observations, policy, actions, schema, prompt = planning_inputs()
    rule_score = model_score = 0
    for source, values, expected in cases:
        result = trend(values)
        proposed = choose(prompt,observations[result],schema)
        rule_score += result == expected
        model_score += proposed == policy[expected]
        print(json.dumps(dict(source=source, trend=result, expected_trend=expected,
              model_proposal=proposed, reference_action=policy[expected],
              matches_reference=proposed==policy[expected])),flush=True)
    result = dict(rule_correct=rule_score, model_matches=model_score,total=len(cases),actions_executed=0)
    if scores is not None:
        scores["planning"] = result
    print(json.dumps(result),flush=True)
    return rule_score == model_score == len(cases)


def review_cover(pid, choose=None, *, scores=None):
    """Replay the user's OV5647 medians and two artificial controls without camera access."""
    if choose is None:
        from rpi.pi_agent import constrained_choice as choose
    cases = replay_cases()
    options = ["stable","persistent","recovered"]
    schema = {"type":"object","properties":{"intent":{"type":"string","enum":options}},
              "required":["intent"],"additionalProperties":False}
    prompt = ("Classify three consecutive measurements, each [brightness, contrast]. "
              "stable: both remain similar. persistent: both drop sharply and stay low. "
              "recovered: both drop sharply then return near the initial values. Return intent.")
    correct = 0
    for source, values, expected in cases:
        prediction = choose(prompt, json.dumps(values), schema)
        correct += prediction == expected
        print(json.dumps(dict(source=source, values=values, prediction=prediction,
                              expected=expected, correct=prediction==expected)), flush=True)
    result = dict(correct=correct,total=len(cases))
    if scores is not None:
        scores["numeric"] = result
    print(json.dumps(result),flush=True)
    return correct == len(cases)


def demo(pid):
    from rpi.pi_agent import constrained_choice
    from rpi.pi_inventory import evidence, inventory
    print(json.dumps(camera_loop(evidence(inventory()), constrained_choice), indent=2))
    return True  # The diagnostic completed. Frame status is reported separately.


if __name__ == "__main__":
    result = check()
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["status"]=="FRAME_RECEIVED" else 1)
