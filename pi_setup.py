"""Deploy only the Pi code, never PC models, credentials, or recordings."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import threading
import urllib.request
from pathlib import Path
from rpi.pi_agent import HTTP, MODEL_ALIAS, URL, benchmark, metrics, select, answer

ROOT = Path(__file__).resolve().parent
CACHE = Path.home() / 'mslp-pi' / 'runtime'
LEGACY_CACHE = Path.home() / 'mali-pi' / 'runtime'
MODEL = "Qwen3-0.6B-Q4_K_M.gguf"
SHA = "ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a"
SOURCE = "https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/main/"+MODEL
CHECK = "grep -q 'Raspberry Pi 3 Model B' /proc/device-tree/model && test $(uname -m) = aarch64 && python3 -c 'import sys;sys.exit(sys.maxsize<2**32)'"
FILES = ["pi_setup.py","rpi/__init__.py","rpi/pi_agent.py","mslp_core/__init__.py","mslp_core/replay.py",
         "mslp_core/diagnosis.py","mslp_core/report.py"]


def deploy(host):
    ssh = ["ssh","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=6",host]
    subprocess.run(ssh+[CHECK+" && free -m && df -h ~"],check=True)
    code = "set -e; umask 077; mkdir -p ~/mslp-pi; cd ~/mslp-pi; d=$(mktemp -d run.XXXXXXXX); echo $d; cd $d; tar xf -; python3 -u pi_setup.py --local"
    archive = subprocess.check_output(["tar","-cf","-",*FILES],cwd=ROOT)
    subprocess.run(ssh+[code],input=archive,check=True)


def digest(path, check=None):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1<<20),b""):
            if check:
                check()
            h.update(chunk)
    return h.hexdigest()


def install():
    cache = LEGACY_CACHE if not CACHE.exists() and LEGACY_CACHE.is_dir() else CACHE
    cache.mkdir(parents=True, exist_ok=True)
    model = cache/MODEL
    exe = cache/"llama.cpp/build/bin/llama-server"
    if not exe.exists():
        missing = [x for x in ("git","cmake","c++","make") if not shutil.which(x)]
        if missing:
            raise SystemExit("Missing build tools: "+", ".join(missing))
        if shutil.disk_usage(cache).free < 2*1024**3:
            raise SystemExit("Less than 2 GiB free for build and model")
    if not model.exists():
        tmp = model.with_suffix(".part")
        with urllib.request.urlopen(SOURCE,timeout=90) as response, tmp.open("wb") as out:
            shutil.copyfileobj(response,out,1<<20)
        if digest(tmp) != SHA:
            raise SystemExit("Incorrect model SHA256")
        tmp.replace(model)
    elif digest(model) != SHA:
        raise SystemExit("Cached model SHA256 mismatch")
    if not exe.exists():
        src = cache/"llama.cpp"
        if not src.exists():
            subprocess.run(["git","clone","--depth","1","--branch","v1.2.0","https://github.com/ggml-org/llama.cpp.git",str(src)],check=True)
        subprocess.run(["cmake","-S",str(src),"-B",str(src/"build"),"-DCMAKE_BUILD_TYPE=Release",
                        "-DLLAMA_BUILD_TESTS=OFF","-DLLAMA_BUILD_SERVER=ON","-DLLAMA_BUILD_WEBUI=OFF",
                        "-DLLAMA_CURL=OFF","-DGGML_NATIVE=ON"],check=True)
        subprocess.run(["cmake","--build",str(src/"build"),"--target","llama-server","-j","1"],check=True)
    return exe,model


def watch_memory(proc, stop, stats):
    while not stop.is_set() and proc.poll() is None:
        reading = metrics(proc.pid)
        available = reading.get("MemAvailable_KiB",0)//1024
        stats["min_available_MiB"] = min(available, stats.get("min_available_MiB",available))
        if "temp_C" in reading:
            stats["max_temp_C"] = max(reading["temp_C"], stats.get("max_temp_C",0))
        if available < stats.get("reserve_mib",512) or (
                "max_temp" in stats and reading.get("temp_C",100) >= stats["max_temp"]):
            stats["memory_stop"] = True
            proc.terminate()
            return
        stop.wait(0.5)


def local(session, runtime=None, evaluate=benchmark, *, guard=None, server_args=None, control=None, port=11502):
    if runtime is None:
        subprocess.run(["sh","-c",CHECK],check=True)
        runtime = install()
    exe,model = runtime
    print("Before load",metrics(os.getpid()))
    start = time.monotonic()
    stop = threading.Event()
    watcher = None
    url = URL if port == 11502 else f"http://127.0.0.1:{port}"
    with (ROOT/"server.log").open("ab") as log:
        proc = subprocess.Popen([str(exe),"-m",str(model),
            *(server_args or ("-t","3","-c","512","-b","32","-ub","32","-np","1")),"--host","127.0.0.1","--port",str(port),"--alias",MODEL_ALIAS,"--jinja"],
            stdout=log,stderr=subprocess.STDOUT)
        try:
            if control:
                control.attach(proc)
            if guard is not None:
                watcher = threading.Thread(target=watch_memory,args=(proc,stop,guard),daemon=True)
                watcher.start()
            while time.monotonic()-start < 180:
                if proc.poll() is not None:
                    raise RuntimeError("llama-server stopped. See server.log")
                try:
                    with HTTP.open(url+"/health",timeout=2) as r:
                        if json.load(r).get("status")=="ok" and proc.poll() is None:
                            break
                except (OSError,ValueError):
                    pass
                if control:
                    control.cancelled.wait(1)
                    control.check()
                else:
                    time.sleep(1)
            else:
                raise TimeoutError("Model load timeout")
            print("Startup seconds",round(time.monotonic()-start,2),metrics(proc.pid))
            if session:
                while True:
                    q = input("Soru (çıkmak için Enter): ").strip()
                    if not q:
                        break
                    intent = select(q)
                    print("Model |",intent,answer(intent,session))
            elif not evaluate(proc.pid):
                raise SystemExit("Benchmark failed")
        finally:
            stop.set()
            if watcher is not None:
                watcher.join()
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            if control:
                control.detach(proc)
                control.check()
            if guard is not None and guard.get("memory_stop"):
                raise RuntimeError("Resource guard stopped this model: low RAM, heat or missing telemetry")


if __name__=="__main__":
    p = argparse.ArgumentParser()
    dest = p.add_mutually_exclusive_group(required=True)
    dest.add_argument("--host", choices=["jarvis","jarvis-ethernet"])
    dest.add_argument("--local", action="store_true")
    p.add_argument("--session",type=Path)
    args = p.parse_args()
    if args.host and args.session:
        p.error("Use --session on the Pi only")
    try:
        if args.host:
            deploy(args.host)
        else:
            local(args.session)
    except (subprocess.CalledProcessError,OSError) as e:
        sys.exit(str(e))
