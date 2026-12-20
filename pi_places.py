"""Recognising a known environment and scoring how sure that is. Pure functions, no hardware.

The confidence is a score built from fixed points per source, not a measured probability.
Recognition uses access point identities, the camera view and repeated text. Network names
are never used, because anybody can copy a name.
"""
import difflib
import math

PRIOR, CAP = -1.0, 0.95          # without evidence a known place is unlikely, and nothing is ever certain
LIKELY, POSSIBLE, DIFFERENT = 0.80, 0.50, 0.15
CLEAR_LEAD = 0.15                # a second environment closer than this makes the match ambiguous
SAME_VIEW, OTHER_VIEW = 10, 20   # of 64 points
STEADY_DBM, STEADY_SCANS = -70, 3  # weaker or rarely seen networks come and go by themselves


def level(luma):
    return "dark" if luma < 25 else "dim" if luma < 70 else "lit"


def strength(dbm):
    return "very strong" if dbm >= -50 else "strong" if dbm >= -65 else "medium" if dbm >= -75 else "weak" if dbm >= -85 else "very weak"


def same_text(a, b):
    return difflib.SequenceMatcher(None, a.casefold(), b.casefold()).ratio() >= 0.75


def view_distance(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1") if a and b else None


def weight(dbm):
    """Weak access points come and go, so they count less: 0 at -95 dBm, 1 from -50 dBm."""
    return max(0.0, min(1.0, (dbm + 95) / 45))


def wifi_profile(looks):
    """What nearby scans at one environment usually showed: {ap: expected weight, seen share, mean signal, name}."""
    scans = [f["networks"] for f in looks if f["coverage"] == "nearby" and f["networks"]]
    out = {}
    for ap in set().union(*scans):
        seen = [s[ap] for s in scans if ap in s]
        out[ap] = {"weight": sum(weight(v[1]) for v in seen) / len(scans), "seen": len(seen) / len(scans),
                   "dbm": sum(v[1] for v in seen) / len(seen), "ssid": seen[0][0]}
    return out, len(scans)


def wifi_similarity(profile, networks):
    """1 = same access points at the same strength, 0 = nothing in common."""
    now = {ap: weight(v[1]) for ap, v in networks.items()}
    pairs = [(profile.get(ap, {}).get("weight", 0.0), now.get(ap, 0.0)) for ap in set(profile) | set(now)]
    total = sum(max(p) for p in pairs)
    return sum(min(p) for p in pairs) / total if total else 0.0


def between(x, points):
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def evidence(looks, new):
    """Points for (+) or against (-) 'this is the same environment', one entry per independent source."""
    out = []

    def add(source, points, detail):
        out.append({"source": source, "points": round(points, 2), "detail": detail})
    nets = new["networks"]
    profile, scans = wifi_profile(looks)
    if new["coverage"] == "nearby" and nets and scans:
        share, common = wifi_similarity(profile, nets), len(set(profile) & set(nets))
        points = between(share, [(0, -3), (0.3, -1.5), (0.5, 0), (0.8, 2), (1, 2.2)])
        radios = len({v[2] if len(v) > 2 else ap for ap, v in nets.items()})  # several names from one transmitter count once
        if radios < 3 and points > 0.5:
            points = 0.5  # too few transmitters for a fingerprint
        add("Wi-Fi", points, f"{share:.0%} match of networks and signals ({common} in common, {radios} transmitter(s), {scans} earlier scan(s))")
    elif nets:
        earlier = set().union(*(f["networks"] for f in looks))
        if earlier & set(nets):
            add("Wi-Fi", 1, "same access point in range, which can cover several rooms")
        elif earlier and "nearby" in (new["coverage"], *(f["coverage"] for f in looks)):
            add("Wi-Fi", -1, "no access point in common")
    # Pictures are compared only within the same exposure mode: day and night views of one place can differ.
    gaps = [g for f in looks if f["mode"] == new["mode"] for g in [view_distance(f["view"], new["view"])] if g is not None]
    if gaps:
        gap = min(gaps)
        add("Camera view", 2 if gap <= 6 else 1.5 if gap <= SAME_VIEW else 0 if gap < OTHER_VIEW else -0.5,
            f"view differs in {gap} of 64 points" + (", the camera may also just have been turned" if gap >= OTHER_VIEW else ""))
    texts = [t for f in looks for t in f["texts"] or []]
    if texts and new["texts"]:
        shared = [t for t in new["texts"] if len(t) >= 4 and any(same_text(t, o) for o in texts)]
        add("Camera text", min(1.5, 0.8 * len(shared)) if shared else -0.3,
            "same text: " + ", ".join(f'"{t}"' for t in shared[:3]) if shared else "none of the earlier text was read")
    return out


def score(points):
    return min(CAP, 1 / (1 + math.exp(-(PRIOR + sum(points)))))


def judge(items):
    """Verdict, confidence and its range when any single source is left out."""
    points = [e["points"] for e in items]
    confidence = score(points)
    without = [score(points[:i] + points[i + 1:]) for i in range(len(points))] + [confidence]
    for_it, against = (sum(p * sign > 0.4 for p in points) for sign in (1, -1))
    verdict = ("likely" if confidence >= LIKELY and for_it >= 2 and not against else "possible" if confidence >= POSSIBLE else
               "different" if confidence <= DIFFERENT else "uncertain")
    return {"verdict": verdict, "confidence": round(confidence, 2), "range": [round(min(without), 2), round(max(without), 2)],
            "conflict": bool(for_it and against), "evidence": items}


def recognise(known, new):
    """Compare with every stored environment. `known`: newest-first looks with environment_id, utc, visits, fingerprint."""
    groups = {}
    for look in known:
        groups.setdefault(look["environment_id"], []).append(look)
    ranked = []
    for env, looks in groups.items():
        prints = [x["fingerprint"] for x in looks]
        ranked.append({"environment_id": env, "previous_utc": looks[0]["utc"], "visits": looks[0]["visits"],
                       "looks": prints, **judge(evidence(prints, new))})
    ranked.sort(key=lambda r: -r["confidence"])
    if not ranked:
        return None, []
    best = ranked[0]
    if len(ranked) > 1 and ranked[1]["confidence"] >= POSSIBLE and best["confidence"] - ranked[1]["confidence"] < CLEAR_LEAD:
        best["ambiguous_with"] = ranked[1]["environment_id"]
        if best["verdict"] == "likely":
            best["verdict"] = "possible"
    return best, ranked


def last_known(looks):
    """Newest look, with what it could not observe taken from the newest look that could."""
    out = dict(looks[0])
    view = next((f for f in looks if f["texts"] is not None), None)
    if view:
        out.update({k: view.get(k) for k in ("texts", "doubtful", "view", "mode", "light")})
    scan = next((f for f in looks if f["coverage"] == "nearby" and f["networks"]), None)
    if scan:
        out.update(coverage="nearby", networks=scan["networks"])
    return out


def changes(old, new, looks=()):
    """Differences that the two sets of readings can really show."""
    out, gap = [], view_distance(old["view"], new["view"]) if old["mode"] == new["mode"] else None
    same_view = gap is not None and gap <= SAME_VIEW
    if gap is not None and gap >= OTHER_VIEW:
        out.append("The camera view changed.")
    if old["light"] is not None and new["light"] is not None:
        if level(old["light"]) != level(new["light"]) and abs(old["light"] - new["light"]) > 10:
            out.append(f"Light changed from {level(old['light'])} to {level(new['light'])}.")
    if old["texts"] is not None and new["texts"] is not None and old["mode"] == new["mode"] and (same_view or gap is None):
        # A doubtful reading of the same text is enough to say that nothing was added or removed.
        before, after = (f["texts"] + (f.get("doubtful") or []) for f in (old, new))
        out += [f'New text: "{t}".' for t in new["texts"] if not any(same_text(t, o) for o in before)]
        out += [f'Text no longer read: "{t}".' for t in old["texts"] if not any(same_text(t, n) for n in after)]
    a, b = old["networks"], new["networks"]
    profile, scans = wifi_profile(looks or [old])
    if old["coverage"] == new["coverage"] == "nearby":
        out += [f'New access point: "{v[0]}" ({v[1]:.0f} dBm).' for ap, v in b.items() if ap not in profile and v[1] >= STEADY_DBM]
        out += [f'Access point gone: "{p["ssid"]}" (was {p["dbm"]:.0f} dBm).' for ap, p in profile.items()
                if ap not in b and ap in a and p["dbm"] >= STEADY_DBM and p["seen"] >= 0.8 and scans >= STEADY_SCANS]
        out += [f'Signal of "{v[0]}" changed from {profile[ap]["dbm"]:.0f} to {v[1]:.0f} dBm.' for ap, v in b.items()
                if ap in profile and abs(v[1] - profile[ap]["dbm"]) >= 10 and max(v[1], profile[ap]["dbm"]) >= STEADY_DBM]
    else:
        if old["coverage"] == new["coverage"] and a and b and set(a) != set(b):
            out.append("The Pi is connected to a different access point.")
        out += [f'Signal of "{b[k][0]}" changed from {a[k][1]:.0f} to {b[k][1]:.0f} dBm.' for k in set(a) & set(b)
                if abs(a[k][1] - b[k][1]) >= 10]
    if old["gravity"] and new["gravity"]:
        x, y = old["gravity"], new["gravity"]
        cosine = sum(p * q for p, q in zip(x, y)) / ((math.hypot(*x) * math.hypot(*y)) or 1)
        angle = math.degrees(math.acos(max(-1, min(1, cosine))))
        if angle >= 5:
            out.append(f"The rig is tilted {angle:.0f} degrees differently.")
    if old["uwb"] != new["uwb"]:
        out.append(f"UWB changed from {old['uwb']} to {new['uwb']}.")
    elif old["uwb_anchors"] != new["uwb_anchors"]:
        out.append(f"UWB anchors changed from {old['uwb_anchors']} to {new['uwb_anchors']}.")
    return out


# ---------- kind of place: camera text against Wi-Fi names ----------

def reliability(o):
    """How far one clue is trusted. Held-out labels: word rules right 15 of 15 times, Qwen alone 2 of 6."""
    value = 0.80 if "rules" in o.get("interpreted_by", "") else 0.35
    if o["source"] == "wifi" and o.get("new_here"):
        value *= 0.6  # a network that was never here before is easy to fake with a phone
    return value * min(1, o.get("confidence", 1))


def combine(obs):
    """Hypotheses with evidence. Several signs are still one source. Sources that disagree weaken each other."""
    found = {}
    for o in obs:
        if o.get("place") and o["place"] != "unclear":
            found.setdefault(o["place"], {}).setdefault(o["source"], []).append(o)
    single = {p: 1 - math.prod(1 - max(map(reliability, items)) for items in by.values()) for p, by in found.items()}
    result = []
    for place, by in found.items():
        rival = max((c for p, c in single.items() if p != place), default=0)
        confidence = min(CAP, single[place] * (1 - rival / 2))
        result.append({"place": place, "evidence": [o["id"] for items in by.values() for o in items], "sources": sorted(by),
                       "confidence": round(confidence, 2), "contested": rival > 0,
                       "level": "likely" if len(by) > 1 and confidence >= 0.6 else "possible" if confidence >= 0.5 else "weak"})
    return sorted(result, key=lambda h: (-h["confidence"], h["place"]))


def compare_sources(obs):
    """What the camera text alone and the Wi-Fi names alone suggest, and whether they agree."""
    sides = {}
    for source in ("camera", "wifi"):
        items = [o for o in obs if o["source"] == source and o["kind"] in ("text", "network")]
        own = combine([o for o in items])
        sides[source] = {"observed": len(items), "unused": sum(bool(o.get("uncertain")) for o in items),
                         "blocked": sum(bool(o.get("suspicious")) for o in items),
                         "place": own[0]["place"] if own else None, "confidence": own[0]["confidence"] if own else 0.0,
                         "evidence": own[0]["evidence"] if own else []}
    a, b = sides["camera"]["place"], sides["wifi"]["place"]
    sides["result"] = "agree" if a and a == b else "disagree" if a and b else "camera only" if a else "Wi-Fi only" if b else "no clue from either"
    return sides
