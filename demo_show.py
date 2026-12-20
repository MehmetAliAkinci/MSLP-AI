"""Build the single-file offline presentation using the local Windows Qwen model."""
import argparse
import json
from pathlib import Path
import re

from engineering import motion_learning as ml
from engineering.providers import Ollama, Router

ROOT = Path(__file__).resolve().parent


def generate(router=None):
    folder = ROOT / ".runtime"
    folder.mkdir(exist_ok=True)
    report = ml.compact(ml.experiment(folder / "showcase.sqlite3", router))
    output = folder / ("MSLP-Qwen.html" if report["model_hint"] else "MSLP-offline.html")
    html = (ROOT / "console.html").read_text(encoding="utf8")
    start = '<script type="application/json" id="motionSnapshot">'
    encoded = json.dumps(report, allow_nan=False).replace("<", "\\u003c")
    page, count = re.subn(re.escape(start) + r".*?</script>", lambda _: start + encoded + "</script>",
                          html, count=1, flags=re.S)
    if count != 1:
        raise ValueError("Missing dashboard snapshot slot")
    output.write_text(page, encoding="utf8")
    print(json.dumps(report, indent=2), flush=True)
    print(output, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qwen", action="store_true")
    args = parser.parse_args()
    if args.qwen:
        import local_model
        proc = local_model.start()
        try:
            generate(Router([Ollama(local_model.URL, local_model.MODEL, keep_alive=0)]))
        finally:
            local_model.stop(proc)
    else:
        generate()
