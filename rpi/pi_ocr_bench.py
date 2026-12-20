"""OCR benchmark on labelled images. Run on the Pi: python3 -I rpi/pi_ocr_bench.py <folder> <split> <engines> <preparations> [sides]

Words are matched without regard to case or order. Illegible ground truth ('###') is ignored,
and so are readings that fall on it, because nobody knows the right answer there.
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rpi import pi_ocr


def words(text):
    text = text.replace("İ", "i").replace("I", "i").replace("ı", "i").casefold()  # dotted and dotless i count as equal
    return [w for w in ("".join(c for c in part if c.isalnum()) for part in text.split()) if w]


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def score(truth, found):
    """Exact word matches, and the share of characters recovered by the closest reading of each word."""
    want, got = [w for t in truth for w in words(t)], [w for t in found for w in words(t)]
    left, hits = list(got), 0
    for w in want:
        if w in left:
            left.remove(w)
            hits += 1
    chars = sum(max([0] + [len(w) - distance(w, g) for g in got]) for w in want)
    return hits, len(want), len(got), chars, sum(map(len, want))


def temperature():
    return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000


def main(folder, split, engines, preparations, sides="1280"):
    cv2, np = pi_ocr.libraries()
    cases = [json.loads(line) for line in open(Path(folder) / "truth.jsonl", encoding="utf8")]
    cases = [c for c in cases if c["split"] == split]
    for name in engines.split(","):
        while temperature() > 60:
            time.sleep(3)
        start = time.monotonic()
        engine = pi_ocr.Tesseract() if name == "tesseract" else pi_ocr.Onnx(name)
        load = time.monotonic() - start
        for side in map(int, sides.split(",")):
            for mode in preparations.split(","):
                groups, times, hottest = {}, [], 0
                for c in cases:
                    gray = cv2.imread(str(Path(folder) / c["file"]), cv2.IMREAD_GRAYSCALE)
                    while temperature() > 74:
                        time.sleep(2)
                    t = time.monotonic()
                    small = pi_ocr.resize(gray, side)
                    lines = engine.read(pi_ocr.prepare(small, mode))
                    times.append(time.monotonic() - t)
                    hottest = max(hottest, temperature())
                    scale = gray.shape[1] / small.shape[1]
                    found = []
                    for text, confidence, box in lines:
                        x, y = (scale * sum(p[i] for p in box) / len(box) for i in (0, 1))
                        if confidence >= pi_ocr.MIN_SCORE and not any(
                                b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in c.get("ignore", [])):
                            found.append(text)
                    s = score(c["texts"], found)
                    for key in ("all" if c["source"] == "x" else c["source"], f"{c['source']}:{c['condition']}"):
                        g = groups.setdefault(key, [0] * 5)
                        groups[key] = [a + b for a, b in zip(g, s)]
                table = {k: {"recall": round(h / max(n, 1), 3), "precision": round(h / max(m, 1), 3),
                             "f1": round(2 * h / max(n + m, 1), 3), "chars": round(c / max(t, 1), 3), "words": n}
                         for k, (h, n, m, c, t) in sorted(groups.items())}
                import resource
                who = resource.RUSAGE_CHILDREN if name == "tesseract" else resource.RUSAGE_SELF
                print(json.dumps({"engine": name, "side": side, "prep": mode, "split": split, "images": len(cases),
                                  "load_s": round(load, 2), "median_s": round(sorted(times)[len(times) // 2], 2),
                                  "max_s": round(max(times), 2), "max_C": hottest,
                                  "peak_MiB": resource.getrusage(who).ru_maxrss // 1024, "groups": table}), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
