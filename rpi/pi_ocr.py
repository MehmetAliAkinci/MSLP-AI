"""Offline text reading for the OV5647. Runs as its own process: python3 -I pi_ocr.py

The engine lives in ~/physical_ai/ocr and is not a system package. No image is saved
or sent anywhere: the process returns text lines, light levels and a 64-bit view hash.
"""
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

HOME = Path.home() / "physical_ai" / "ocr"
WIDTH, HEIGHT = 2592, 1944
DARK_MEAN = 25           # below this the automatic picture is useless for reading
CLEARLY_DARK = 8         # a quick picture below this needs no second look at the light
QUICK_OK = (70, 190)     # a quick picture in this range is already well exposed
NIGHT_FRAMES = 4         # 1 s frames from one process: same fine detail as three separate 3 s pictures, 6 s instead of 29 s
MAX_SIDE, THREADS = 1280, 3
# Benchmark: no preparation helped ordinary pictures. Averaged night pictures were readable only after denoising.
PREPROCESS = {"auto": "none", "night": "denoise"}
MIN_SCORE = 0.80         # readings below this are reported as uncertain and never used as evidence
MAX_LINES, MAX_CHARS = 20, 80
MODELS = {"v6_small": ("PP-OCRv6_det_small.onnx", "PP-OCRv6_rec_small.onnx"),
          "v6_tiny": ("PP-OCRv6_det_tiny.onnx", "PP-OCRv6_rec_tiny.onnx"),
          "v5_latin": ("ch_PP-OCRv5_det_mobile.onnx", "latin_PP-OCRv5_rec_mobile.onnx")}
ENGINE = "v6_small"


def libraries():
    if str(HOME / "py") not in sys.path:
        sys.path.insert(0, str(HOME / "py"))
    import cv2
    import numpy
    cv2.setNumThreads(THREADS)
    return cv2, numpy


def resize(gray, side):
    cv2, _ = libraries()
    scale = side / max(gray.shape)
    return gray if abs(scale - 1) < 0.02 else cv2.resize(
        gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)


def prepare(gray, mode):
    """Image preparation variants compared by the benchmark."""
    cv2, np = libraries()
    if mode == "none":
        return gray
    if mode == "stretch":
        lo, hi = np.percentile(gray, (1, 99))
        return np.clip((gray.astype(np.float32) - lo) * 255 / max(hi - lo, 1), 0, 255).astype(np.uint8)
    if mode == "gamma":
        return (255 * (gray / 255.0) ** 0.5).astype(np.uint8)
    if mode == "clahe":
        return cv2.createCLAHE(3.0, (8, 8)).apply(gray)
    if mode == "denoise":
        return cv2.GaussianBlur(gray, (0, 0), 1.5)
    if mode == "denoise_clahe":
        return cv2.createCLAHE(3.0, (8, 8)).apply(cv2.GaussianBlur(gray, (0, 0), 1.5))
    if mode == "sharpen":
        return cv2.addWeighted(gray, 1.8, cv2.GaussianBlur(gray, (0, 0), 2), -0.8, 0)
    if mode == "binary":
        return cv2.adaptiveThreshold(cv2.GaussianBlur(gray, (3, 3), 0), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                     cv2.THRESH_BINARY, 41, 11)
    raise ValueError(mode)


PREPARATIONS = ("none", "stretch", "gamma", "clahe", "denoise", "denoise_clahe", "sharpen", "binary")


def clean(text):
    """Untrusted text: printable characters only, single spaces, bounded length."""
    text = "".join(c if unicodedata.category(c)[0] not in "CZ" else " " for c in unicodedata.normalize("NFC", str(text)))
    return " ".join(text.split())[:MAX_CHARS]


class Onnx:
    def __init__(self, name=ENGINE, threads=THREADS, models=None):
        cv2, np = libraries()
        import logging
        from rapidocr import RapidOCR
        folder = models or HOME / "models"
        det, rec = (str(folder / f) for f in MODELS[name])
        if not (os.path.isfile(det) and os.path.isfile(rec)):
            raise FileNotFoundError(f"OCR model files for {name} are missing")  # never download at run time
        self.engine = RapidOCR(params={
            "Global.use_cls": False, "Global.text_score": 0.5, "Global.max_side_len": 4000, "Global.log_level": "critical",
            "Det.model_path": det, "Rec.model_path": rec, "Det.limit_type": "max", "Det.limit_side_len": 4000,
            "EngineConfig.onnxruntime.intra_op_num_threads": threads,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1})
        logging.disable(logging.CRITICAL)
        self.cv2 = cv2

    def read(self, gray):
        out = self.engine(self.cv2.cvtColor(gray, self.cv2.COLOR_GRAY2BGR))
        if out.txts is None:
            return []
        return [(clean(t), float(s), [[round(float(v)) for v in p] for p in b])
                for t, s, b in zip(out.txts, out.scores, out.boxes)]


class Tesseract:
    def __init__(self, languages="eng+tur", mode=11, threads=THREADS):
        root = HOME / "tess" / "usr"
        self.command = [str(root / "bin/tesseract"), "-", "-", "-l", languages, "--psm", str(mode), "tsv"]
        self.env = {"LD_LIBRARY_PATH": str(root / "lib/aarch64-linux-gnu"), "OMP_THREAD_LIMIT": str(threads),
                    "TESSDATA_PREFIX": str(root / "share/tesseract-ocr/5/tessdata")}

    def read(self, gray):
        cv2, _ = libraries()
        out = subprocess.run(self.command, input=cv2.imencode(".png", gray)[1].tobytes(), env=self.env,
                             capture_output=True, timeout=120, check=True).stdout.decode("utf8", "replace")
        lines = {}
        for row in out.splitlines()[1:]:
            c = row.split("\t")
            if len(c) == 12 and c[0] == "5" and c[11].strip() and float(c[10]) >= 0:
                lines.setdefault(tuple(c[1:5]), []).append((c[11], float(c[10]) / 100, [int(v) for v in c[6:10]]))
        result = []
        for words in lines.values():
            x, y = min(w[2][0] for w in words), min(w[2][1] for w in words)
            r, b = max(w[2][0] + w[2][2] for w in words), max(w[2][1] + w[2][3] for w in words)
            result.append((clean(" ".join(w[0] for w in words)), min(w[1] for w in words), [[x, y], [r, y], [r, b], [x, b]]))
        return result


# ---------- camera ----------

def capture(command, frames, timeout, run):
    """Full-resolution brightness planes, held in memory only."""
    _, np = libraries()
    out = run([*command, "--width", str(WIDTH), "--height", str(HEIGHT), "-o", "-"], stdin=subprocess.DEVNULL,
              capture_output=True, timeout=timeout)
    if out.returncode:
        busy = re.search(rb"in use|busy|failed to acquire", out.stderr, re.I)
        missing = re.search(rb"no cameras available", out.stderr, re.I)
        raise RuntimeError("BUSY" if busy else "NO_CAMERA" if missing else "CAMERA_ERROR")
    data = np.frombuffer(out.stdout, np.uint8)
    size = len(data) // frames
    stride = size * 2 // 3 // HEIGHT
    if stride < WIDTH or len(data) != frames * (stride * HEIGHT * 3 // 2):
        raise RuntimeError("UNEXPECTED_SIZE")
    return [data[i * size:i * size + stride * HEIGHT].reshape(HEIGHT, stride)[:, :WIDTH] for i in range(frames)]


def still(*options, run=subprocess.run):
    return capture(["rpicam-still", "-n", *options, "--encoding", "yuv420"], 1, 30, run)[0]


def automatic(run=subprocess.run):
    """A quick picture if that settles it, otherwise one with time for the automatic exposure to adjust."""
    gray = still("-t", "300", run=run)
    if gray.mean() < CLEARLY_DARK or QUICK_OK[0] <= gray.mean() <= QUICK_OK[1]:
        return gray
    return still("-t", "1500", run=run)


def night(frames=NIGHT_FRAMES, run=subprocess.run):
    """Average 1 s frames from one camera process, so its slow start is paid once. Returns (picture, method).

    The video tool has hung on long exposures (once in 25 runs), so it gets little time and a fallback.
    """
    _, np = libraries()
    try:
        shots = capture(["rpicam-vid", "-n", "-t", "0", "--frames", str(frames), "--mode", f"{WIDTH}:{HEIGHT}:10", "--shutter",
                         "1000000", "--gain", "16", "--awbgains", "1.5,1.5", "--framerate", "1", "--codec", "yuv420",
                         "--denoise", "cdn_off"], frames, frames + 8, run)
        method = f"{frames} frames of 1 s"
    except (subprocess.TimeoutExpired, RuntimeError) as exc:
        if str(exc) in ("BUSY", "NO_CAMERA"):
            raise
        shots, method = [still("--immediate", "--shutter", "3000000", "--gain", "16", "--awbgains", "1.5,1.5", run=run)], "fallback, one 3 s picture"
    if shots[-1].mean() > 200:  # the light came on during the exposure
        return None, method
    return combine([s.astype(np.float32) for s in shots]), method


def combine(shots):
    _, np = libraries()
    mean = sum(shots) / len(shots)
    # Scale by the median so one bright lamp does not keep the rest of the scene dark.
    return np.clip(mean * 110 / max(float(np.median(mean)), 1), 0, 255).astype(np.uint8)


def view_hash(gray):
    """64 brightness comparisons: enough to recognise the same view, not enough to see it."""
    cv2, _ = libraries()
    small = cv2.resize(cv2.GaussianBlur(gray, (0, 0), 12), (9, 8), interpolation=cv2.INTER_AREA).astype(int)
    return f"{int(''.join('1' if a < b else '0' for row in small for a, b in zip(row, row[1:])), 2):016x}"


def read_scene(use_night=True, image=None):
    from concurrent.futures import ThreadPoolExecutor
    started = time.monotonic()
    result = {"status": "TEXT_READ", "engine": ENGINE, "side": MAX_SIDE, "mode": "auto"}
    try:
        libraries()
        loading = ThreadPoolExecutor(1).submit(Onnx)  # the reader loads while the camera exposes
        if image:  # benchmark replay only, marked so it cannot pass as a live picture
            gray, result["mode"], use_night = libraries()[0].imread(image, 0), "replay", False
            if gray is None:
                raise RuntimeError("NO_IMAGE")
        else:
            gray = automatic()
        result.update(luma_mean=round(float(gray.mean()), 2), luma_std=round(float(gray.std()), 2))
        if result["luma_mean"] < DARK_MEAN and use_night:
            picture, result["night_method"] = night()
            if picture is None:
                gray = automatic()
                result.update(luma_mean=round(float(gray.mean()), 2), luma_std=round(float(gray.std()), 2),
                              night_method="not used, the light changed")
            else:
                gray, result["mode"] = picture, "night"
                result["night_mean"] = round(float(gray.mean()), 2)
        result.update(capture_s=round(time.monotonic() - started, 2), view_hash=view_hash(gray),
                      detail=round(float(resize(gray, 64).std()), 2))
        t = time.monotonic()
        engine = loading.result()
        result["load_wait_s"], t = round(time.monotonic() - t, 2), time.monotonic()
        small = resize(gray, MAX_SIDE)
        result["preprocess"] = PREPROCESS["night" if result["mode"] == "night" else "auto"]
        lines = engine.read(prepare(small, result["preprocess"]))
        result["ocr_s"] = round(time.monotonic() - t, 2)
        kept = [(t, s, b) for t, s, b in lines if sum(c.isalnum() for c in t) >= 2]
        h, w = small.shape
        result["lines"] = [{"text": t, "confidence": round(s, 3), "uncertain": s < MIN_SCORE, "at_edge": min(p[0] for p in b) <= 3 or
                            min(p[1] for p in b) <= 3 or max(p[0] for p in b) >= w - 4 or max(p[1] for p in b) >= h - 4}
                           for t, s, b in sorted(kept, key=lambda x: -x[1])[:MAX_LINES]]
        result["dropped"] = len(lines) - len(result["lines"])
    except subprocess.TimeoutExpired:
        result["status"] = "TIMEOUT"
    except RuntimeError as exc:
        result["status"] = str(exc) if str(exc).isupper() else "OCR_ERROR"
    except (OSError, ImportError) as exc:
        result.update(status="OCR_UNAVAILABLE", detail=str(exc)[:160])
    import resource  # Unix only
    result["peak_MiB"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    result["total_s"] = round(time.monotonic() - started, 2)
    return result


if __name__ == "__main__":
    replay = sys.argv[sys.argv.index("--image") + 1] if "--image" in sys.argv else None
    print(json.dumps(read_scene("--no-night" not in sys.argv, image=replay), ensure_ascii=True))
