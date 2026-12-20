"""MSLP deployment for Raspberry Pi 4. No system installs or RAPTOR files."""
import argparse, contextlib, json, os, shlex, shutil, subprocess, sys, tarfile, tempfile, time, urllib.request
from pathlib import Path
import pi_setup as pi
from rpi.pi_agent import metrics, compare_languages, benchmark

BASE = Path.home()/"physical_ai"
CHECK = """set -eu
test "$(id -un)" = raptor
test "$(hostname -s)" = forge-pi
grep -q 'Raspberry Pi 4 Model B' /proc/device-tree/model
test "$(uname -m)" = aarch64
python3 -E -c 'import sys,venv; assert sys.version_info >= (3,12) and sys.maxsize > 2**32'
test ! -L "$HOME/physical_ai"
"""
REMOTE = CHECK + """
umask 077
mkdir -p "$HOME/physical_ai"
cd "$HOME/physical_ai"
d=$(mktemp -d run.XXXXXXXX)
cd "$d"
pwd
tar xf -
exec "$(command -v python3)" -E -u pi4.py --local --model """
BIN = "https://github.com/ggml-org/llama.cpp/releases/download/b13435/llama-b13435-bin-ubuntu-arm64.tar.gz"
SHA = "9a892f7a3741e116fcdb0ab6f1de3cf72ece97fb143572b575ca48fe7840c40a"
HOST = "raptor@100.67.246.121"
INPUT_PREFIX = "MSLP_INPUT "


def ssh(*options):
    """Build SSH arguments using the configured key path."""
    key = os.environ.get("MSLP_SSH_KEY") or os.environ.get("MALI_SSH_KEY")
    auth = ["-i",key,"-o","IdentitiesOnly=yes"] if key else []
    return ["ssh",*options,"-o","ConnectTimeout=10",*auth,HOST]


MODELS = {"0.6":pi.SHA,"1.7":"b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897"}


ALTERNATIVES = {
    "gemma": ("gemma-3-1b-it","8270790f3ab69fdfe860b7b64008d9a19986d8df7e407bb018184caa08798ebd"),
    "llama": ("Llama-3.2-1B-Instruct","3f5a22426976ab26cfe84dba63c1d08391717abb1af893e10f1b2968d862dcc1"),
}


LARGE = {
    "qwen": ("Qwen3-4B","f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a"),
    "llama": ("Llama-3.2-3B-Instruct","6c99cc00ae910f6a532a80022cb4bc1939094527a089c29294b841c0bd87f74d"),
}


def compare_camera(exe, large=None):
    from rpi.pi_camera import plan_cover, review_cover
    from rpi.pi_agent import constrained_choice
    failures = []
    targets = [("Qwen3-1.7B",MODELS["1.7"]),*ALTERNATIVES.values()]
    if large:
        targets = list(LARGE.values()) if large=="both" else [LARGE[large]]
    for name,sha in targets:
        print("Testing",name,flush=True)
        if metrics(os.getpid())["MemAvailable_KiB"] < 2100*1024:
            sys.exit("Low available memory. Retry when RAPTOR is idle.")
        file = name+"-Q4_K_M.gguf"
        summary = {"model":name}
        def evaluate(pid):
            durations = []
            def choose(prompt,question,schema):
                start = time.monotonic()
                value = constrained_choice(prompt,question,schema,single_message=True)
                durations.append(time.monotonic()-start)
                return value
            review_cover(pid,choose,scores=summary)
            plan_cover(pid,choose,scores=summary)
            summary.update(inference_seconds=round(sum(durations),2),
                           request_seconds=[round(t,2) for t in durations],
                           peak_MiB=round(metrics(pid).get("VmHWM_KiB",0)/1024,1))
            return True
        try:
            path = fetch(f"https://huggingface.co/unsloth/{name}-GGUF/resolve/main/{file}",BASE/file,sha)
            if large:
                required = (path.stat().st_size+1048575)//1048576 + 768
                available = metrics(os.getpid()).get("MemAvailable_KiB",0)//1024
                print(f"RAM: {available} MiB available, {required} MiB requested",flush=True)
                if available < required:
                    raise RuntimeError("Insufficient RAM margin. Model skipped.")
                pi.local(None,(exe,path),evaluate,guard=summary)
            else:
                pi.local(None,(exe,path),evaluate)
        except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError) as error:
            failures.append(name)
            summary["error"] = str(error)
        line = json.dumps(summary)
        print("RESULT",line,flush=True)
        with (pi.ROOT/"camera-comparison.jsonl").open("a",encoding="utf8") as log:
            print(line,file=log)
        if summary.get("memory_stop"):
            break
    if failures:
        sys.exit("Incomplete runs: "+", ".join(failures))


AGENT_PORT = 8765
AGENT_THREADS = 3


def agent_flags(args):
    flags = [f"--ask {shlex.quote(q)}" for q in args.ask or ()]
    if args.cycles:
        flags.append(f"--cycles {args.cycles}")
    if args.no_llm:
        flags.append("--no-llm")
    if args.threads != AGENT_THREADS:
        flags.append(f"--threads {args.threads}")
    if getattr(args,"wifi_sudo",False):
        flags.append("--wifi-sudo")
    if getattr(args,"service",False):
        flags.append("--service")
    if getattr(args,"watch",False):
        flags.append(f"--watch --looks {args.looks}")
    if getattr(args,"label_bench",None):
        flags.append(f"--label-bench {args.label_bench}")
    if getattr(args,"fault_bench",None):
        flags.append(f"--fault-bench {args.fault_bench}")
    return " ".join([next((f"--{m}" for m in ("assistant","investigate","explore") if getattr(args,m,False)),"--agent"), *flags])


def free_port(first, tries=10):
    import socket
    for port in range(first, first+tries):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1",port))
                return port
            except OSError:
                continue
    sys.exit(f"No free local port from {first} for the dashboard")


PC_PORT = 11503


def pair_pc(args):
    """Start the loopback helper on this PC. The Pi reaches it only through this SSH connection."""
    if not getattr(args,"assistant",False) or getattr(args,"no_pc",False):
        return None,[],None
    import pc_compute
    server,link = pc_compute.serve()
    return server,["-R",f"127.0.0.1:{PC_PORT}:127.0.0.1:{link['port']}"],json.dumps({"port":PC_PORT,"token":link["token"]}).encode()


def add_file(archive, name, data):
    """Put a private file in the deployment archive, so a token never appears on a command line."""
    import io
    buffer = io.BytesIO(archive)
    with tarfile.open(fileobj=buffer,mode="a") as tar:
        info = tarfile.TarInfo(name)
        info.size,info.mode = len(data),0o600
        tar.addfile(info,io.BytesIO(data))
    return buffer.getvalue()


def start_service(args):
    """Deploy and start the assistant detached on the Pi. It keeps running without this PC."""
    script = REMOTE.replace('exec "$(command -v python3)" -E -u pi4.py --local --model ','')
    flags = agent_flags(args)
    script += ('python3 -I -B -c \'import sys; sys.path.insert(0,"."); import pathlib; from rpi import pi_record; '
               'sys.exit(pi_record.locked(pathlib.Path.home()/"physical_ai/agent.lock"))\' '
               '|| { echo "An assistant session is already running. Use --connect."; exit 1; }\n'
               f'setsid nohup python3 -E -u pi4.py --local --model both {flags} > /dev/null 2> service.err < /dev/null &\n'
               'echo $! > ~/physical_ai/service.pid\n'
               'for i in $(seq 40); do python3 -I -c \'import socket; socket.create_connection(("127.0.0.1",8765),1)\' 2>/dev/null '
               '&& { echo "Service running, PID $(cat ~/physical_ai/service.pid)"; exit 0; }; sleep 1; done; '
               'echo "Service did not answer"; tail -5 service.err; exit 1\n')
    return subprocess.run(ssh("-T")+[script],input=package(agent=True)).returncode


STOP_SERVICE = CHECK + '''
f="$HOME/physical_ai/service.pid"
test -f "$f" || { echo "No service PID file"; exit 1; }
p=$(cat "$f")
tr '\\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q 'pi4.py .*--service' || { echo "Service is not running"; rm -f "$f"; exit 0; }
kill -TERM "$p"
for i in $(seq 30); do kill -0 "$p" 2>/dev/null || { echo "Service stopped"; rm -f "$f"; exit 0; }; sleep 1; done
echo "Service is still finishing its current step"; exit 1
'''


def connect(args):
    """Open the dashboard of a running service and lend it this PC until Ctrl+C."""
    server,tunnel,link = pair_pc(args)
    port = free_port(args.dashboard_port)
    script = ('umask 077; f="$HOME/physical_ai/pc_link.json"; trap \'rm -f "$f"\' EXIT HUP TERM INT; '
              'head -c '+str(len(link or b""))+' > "$f"; echo "Connected. Press Ctrl+C to disconnect. The service keeps running."; cat > /dev/null')
    print(f"Dashboard: http://127.0.0.1:{port}",flush=True)
    try:
        with subprocess.Popen(ssh("-T","-o","ServerAliveInterval=15","-o","ServerAliveCountMax=3","-L",
                                  f"127.0.0.1:{port}:127.0.0.1:{AGENT_PORT}",*tunnel)+[CHECK+script],stdin=subprocess.PIPE) as proc:
            try:
                proc.stdin.write(link or b"")
                proc.stdin.flush()
                return proc.wait()
            except KeyboardInterrupt:
                proc.stdin.close()
                return proc.wait(timeout=10)
    finally:
        if server:
            import pc_compute
            pc_compute.close(server)


def relay_agent(args):
    """Run the agent on the Pi: typed lines go to its stdin, its dashboard comes back over SSH."""
    server,tunnel,link = pair_pc(args)
    try:
        return relay(args,tunnel,link)
    finally:
        if server:
            import pc_compute
            pc_compute.close(server)


def relay(args, tunnel=(), link=None):
    import threading
    archive = package(agent=True)
    if link:
        archive = add_file(archive,"pc_link.json",link)
    port = free_port(args.dashboard_port)
    command = REMOTE.replace("tar xf -",f"head -c {len(archive)} > code.tar\ntar xf code.tar")+"both "+agent_flags(args)
    print(f"Dashboard (when the Pi reports it started): http://127.0.0.1:{port}",flush=True)
    with subprocess.Popen(ssh("-T","-o","ServerAliveInterval=15","-o","ServerAliveCountMax=3",
                              "-L",f"127.0.0.1:{port}:127.0.0.1:{AGENT_PORT}",*tunnel)+[command],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        def forward():
            try:
                proc.stdin.write(archive)
                proc.stdin.flush()
                if not (args.ask or args.cycles or args.fault_bench or args.label_bench):
                    for line in sys.stdin:
                        proc.stdin.write(line.encode("utf8"))
                        proc.stdin.flush()
                    proc.stdin.close()
            except (OSError,ValueError):
                pass
        threading.Thread(target=forward,daemon=True).start()
        try:
            for raw in proc.stdout:
                line = raw.decode("utf8",errors="replace").rstrip()
                if line=="MSLP_PROMPT":
                    print("ask> ",end="",flush=True)
                else:
                    print(line,flush=True)
        except KeyboardInterrupt:
            proc.terminate()
        return proc.wait()


def package(raptor=False, live=False, auto=False, agent=False):
    extra = ["rpi/pi_raptor.py"] if raptor else []
    if live or auto:
        extra.extend(["rpi/pi_live.py","rpi/pi_imu.py"])
    if auto:
        extra.extend(["rpi/pi_auto.py","rpi/pi_uwb.py"])
    if agent:
        extra.extend(["rpi/pi_live.py","rpi/pi_imu.py","rpi/pi_uwb.py","rpi/pi_state.py","rpi/pi_tools.py","rpi/pi_memory.py",
                      "rpi/pi_physical_agent.py","rpi/pi_router.py","rpi/pi_dashboard.py","console.html","rpi/pi_assistant.py","rpi/pi_activity.py","rpi/pi_planner.py",
                      "rpi/pi_investigate.py","rpi/pi_investigate_bench.py",
                      "rpi/pi_explore.py","rpi/pi_explore_bench.py","rpi/pi_ocr.py","rpi/pi_wifi.py","rpi/pi_places.py","rpi/pi_textguard.py","rpi/pi_record.py",
                      *sorted("engineering/"+f.name for f in (pi.ROOT/"engineering").glob("*.py"))])
    return subprocess.check_output(["tar","-cf","-","pi4.py","rpi/pi_inventory.py","rpi/pi_camera.py",*extra,*pi.FILES],cwd=pi.ROOT)


def auto_remote():
    from uuid import uuid4
    log = pi.ROOT/("sensor-check-"+uuid4().hex[:12]+".jsonl")
    print("Windows report",log,flush=True)
    archive = package(auto=True)
    command = ssh("-T","-o","ServerAliveInterval=15","-o","ServerAliveCountMax=3")+[REMOTE+"both --auto"]
    with log.open("x",encoding="utf8") as out, subprocess.Popen(
            command,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(archive)
            proc.stdin.close()
        except BrokenPipeError:
            return proc.wait() or 1
        finished = False
        for raw in proc.stdout:
            line = raw.decode("utf8",errors="replace").rstrip()
            print(line,flush=True)
            if line.startswith("{"):
                record = json.loads(line)
                print(line,file=out,flush=True)
                finished = record.get("finished") is True
        return proc.wait() or (0 if finished else 1)


def interactive_prompt(message):
    print(INPUT_PREFIX+message,flush=True)
    line = sys.stdin.readline()
    return line.strip() if line else "q"


def relay_live(raptor=False, live=False):
    archive = package(raptor,live)
    # Separate the binary archive from subsequent operator responses on stdin.
    command = REMOTE.replace("tar xf -",f"head -c {len(archive)} > code.tar\ntar xf code.tar")
    command += "both --live" if live else "both --raptor" if raptor else "both --live-cover"
    with subprocess.Popen(ssh("-T")+[command],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(archive)
            proc.stdin.flush()
            for raw in proc.stdout:
                line = raw.decode("utf8",errors="replace").rstrip()
                if line.startswith(INPUT_PREFIX):
                    reply = input(line.removeprefix(INPUT_PREFIX)+" ").strip().lower()
                    if raptor or live:
                        proc.stdin.write((reply+"\n").encode("utf8"))
                        proc.stdin.flush()
                        continue
                    proc.stdin.write((reply if reply in ("","y") else "q").encode()+b"\n")
                    proc.stdin.flush()
                else:
                    print(line,flush=True)
        except (BrokenPipeError,EOFError):
            pass
        finally:
            proc.stdin.close()
        return proc.wait()


def raptor_run():
    from rpi import pi_raptor
    from rpi.pi_agent import constrained_choice, read_only_choice
    print("Reading archived Demo1 outputs...",flush=True)
    report = pi_raptor.recorded(pi_raptor.ROOT)
    def ask(pid):
        return pi_raptor.interact(report,interactive_prompt,constrained_choice,read_only_choice)
    run_cached_qwen(ask)


def run_cached_qwen(ask, **options):
    path = BASE/"Qwen3-1.7B-Q4_K_M.gguf"
    if not path.is_file() or not (BASE/"llama-b13435.tar.gz").is_file():
        sys.exit("Cached Qwen3 1.7B and llama-server required.")
    if path.is_symlink() or pi.digest(path)!=MODELS["1.7"]:
        sys.exit("Qwen3 1.7B checksum mismatch")
    if metrics(os.getpid()).get("MemAvailable_KiB",0)<2100*1024:
        sys.exit("Insufficient available memory")
    pi.local(None,(runtime(),path),ask,**{"guard":{},**options})


def live_cover_run():
    from rpi.pi_camera import live_cover
    from functools import partial
    path = BASE/"Qwen3-4B-Q4_K_M.gguf"
    archive = BASE/"llama-b13435.tar.gz"
    if not path.is_file() or not archive.is_file():
        sys.exit("Offline demo requires cached Qwen3 4B and llama-server files.")
    exe = runtime()
    print("Verifying cached Qwen3 4B...",flush=True)
    if path.is_symlink() or pi.digest(path)!=LARGE["qwen"][1]:
        sys.exit("Qwen3 4B checksum mismatch")
    required = (path.stat().st_size+1048575)//1048576 + 768
    if metrics(os.getpid()).get("MemAvailable_KiB",0)//1024 < required:
        sys.exit("Insufficient available RAM for the camera demo.")
    guard = {}
    try:
        pi.local(None,(exe,path),partial(live_cover,prompt=interactive_prompt),guard=guard)
    finally:
        print("Session metrics",guard,flush=True)


def fetch(url, dest, sha):
    if dest.exists():
        if dest.is_symlink() or pi.digest(dest)!=sha:
            raise ValueError(f"Unexpected existing file: {dest}")
        return dest
    print("Downloading",dest.name,flush=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        part = Path(tmp)/"download"
        with urllib.request.urlopen(url,timeout=120) as resp, part.open("wb") as f:
            shutil.copyfileobj(resp,f,1<<20)
        if pi.digest(part)!=sha:
            raise ValueError(f"SHA256 mismatch: {dest.name}")
        part.rename(dest)
    return dest


def runtime():
    archive = fetch(BIN,BASE/"llama-b13435.tar.gz",SHA)
    folder = pi.ROOT/"bin"
    if not folder.exists():
        with tempfile.TemporaryDirectory(dir=pi.ROOT) as tmp:
            with tarfile.open(archive) as tar:
                tar.extractall(Path(tmp)/"bin",filter="data")
            (Path(tmp)/"bin").rename(folder)
    exe, = folder.rglob("llama-server")
    os.environ["LD_LIBRARY_PATH"] = str(exe.parent)
    subprocess.run([str(exe),"--version"],check=True)
    return exe


def enter_env(env, interpreter=Path("/proc/self/exe")):
    if Path(sys.prefix).resolve() == env.resolve():
        return
    if "--env-started" in sys.argv:
        sys.exit(f"Virtual environment did not activate: {sys.prefix} (expected {env})")
    # A bare 'python' in argv[0] can lose the interpreter path on Linux.
    base = str(interpreter.resolve(strict=True))
    subprocess.run([base, "-I", "-m", "venv", "--without-pip", str(env)], check=True)
    python = str(env/"bin/python")
    print("Starting", python, flush=True)
    os.execv(python, [python, "-E", "-u", *sys.argv, "--env-started"])


def run(args):
    subprocess.run(["sh","-c",CHECK],check=True)
    if pi.ROOT.parent != BASE or BASE.is_symlink():
        sys.exit("Expected an isolated run directory in ~/physical_ai")
    enter_env(pi.ROOT/".venv")
    os.environ.update(XDG_CACHE_HOME=str(pi.ROOT/"cache"),TMPDIR=str(pi.ROOT))
    if shutil.disk_usage(BASE).free < 3*1024**3:
        sys.exit("Need 3 GiB free")
    if args.assistant:
        from rpi import pi_assistant
        os.nice(10)
        sys.exit(pi_assistant.start(BASE, args, runtime, MODELS))
    if args.agent or args.investigate or args.explore:
        from rpi import pi_physical_agent as physical
        extra, context = {}, physical.CONTEXT
        if args.investigate:
            from rpi import pi_investigate
            extra["make"], context = pi_investigate.Investigator, pi_investigate.InvestigationLLM.context
        if args.explore:
            from rpi import pi_explore
            from functools import partial
            extra["make"], context = pi_explore.Explorer, pi_explore.ExploreLLM.context
            if args.wifi_sudo:
                extra["make"] = partial(pi_explore.Explorer,wifi_sudo=True)
                extra["make"].LLM = pi_explore.ExploreLLM
        if args.watch:
            extra["job"] = lambda agent: agent.watch(args.looks)
        if args.label_bench:
            from rpi.pi_explore_bench import labels
            extra["job"] = lambda agent: labels(agent,args.label_bench)
        if args.fault_bench:
            from rpi.pi_investigate_bench import compare
            extra["job"] = lambda agent: compare(agent,args.fault_bench)
        guard, cache = {}, BASE/"prompt_cache"
        cache.mkdir(mode=0o700,exist_ok=True)
        options = physical.server_args(cache,args.threads,context)
        code = physical.main(args.ask or (),args.cycles,not args.no_llm,
                             lambda ask: run_cached_qwen(ask,guard=guard,server_args=options),AGENT_PORT,
                             cache=cache,identity=MODELS["1.7"]+SHA,**extra)
        print("GUARD | "+json.dumps(guard),flush=True)
        sys.exit(code)
    if args.auto:
        from rpi.pi_auto import session
        from rpi.pi_agent import constrained_choice
        return session(pi.ROOT/"sensor-check.jsonl",run_cached_qwen,constrained_choice)
    if args.live:
        from rpi.pi_live import interact
        from rpi.pi_agent import constrained_choice
        return run_cached_qwen(lambda pid: interact(interactive_prompt,constrained_choice))
    if args.raptor:
        return raptor_run()
    if args.live_cover:
        return live_cover_run()
    exe = runtime()
    if args.large_camera:
        return compare_camera(exe,args.large_camera)
    if args.compare_camera:
        return compare_camera(exe)
    failures = []
    for size in MODELS if args.model=="both" else [args.model]:
        if metrics(os.getpid())["MemAvailable_KiB"] < (1200 if size=="0.6" else 2100)*1024:
            sys.exit("Low available RAM. Retry when RAPTOR is idle.")
        file = f"Qwen3-{size}B-Q4_K_M.gguf"
        model = fetch(f"https://huggingface.co/unsloth/Qwen3-{size}B-GGUF/resolve/main/{file}",BASE/file,MODELS[size])
        print("Qwen3",size,"B",flush=True)
        if args.plan_cover:
            from rpi.pi_camera import plan_cover
            pi.local(None,(exe,model),plan_cover)
            return
        if args.review_cover:
            from rpi.pi_camera import review_cover
            pi.local(None,(exe,model),review_cover)
            return
        if args.camera_demo:
            from rpi.pi_camera import demo
            pi.local(None,(exe,model),demo)
            return
        if args.assess:
            from rpi.pi_inventory import assess
            pi.local(None,(exe,model), assess)
            return
        if args.session:
            pi.local(args.session,(exe,model))
            return
        log = pi.ROOT/f"test-{size}-{time.time_ns()}.log"
        print(log,flush=True)
        try:
            with log.open("x",encoding="utf8") as output, contextlib.redirect_stdout(output):
                evaluate = compare_languages if args.compare else benchmark
                if args.verify:
                    from functools import partial
                    evaluate = partial(compare_languages, verify=True)
                pi.local(None,(exe,model), evaluate)
        except SystemExit as err:
            failures.append(size)
            print(err)
        finally:
            print(log.read_text(encoding="utf8"),flush=True)
    if failures:
        sys.exit("Below test threshold: "+", ".join(failures))


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--local",action="store_true")
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--assistant",action="store_true",help="MSLP assistant with persistent IMU and location missions and on-demand inference")
    modes.add_argument("--agent",action="store_true",help="MSLP diagnostics on the Pi with English questions and a local dashboard")
    modes.add_argument("--investigate",action="store_true",help="Diagnose a problem step by step with up to 5 experiments")
    modes.add_argument("--explore",action="store_true",help="Read signs and Wi-Fi names, suggest the kind of place and compare with memory")
    modes.add_argument("--auto",action="store_true",help="Run three unattended camera, MPU6500 and T2 checks and save a report")
    modes.add_argument("--live",action="store_true",help="Check one camera frame, MPU6500 samples and USB metadata per scan with local Qwen advice")
    modes.add_argument("--raptor",action="store_true",help="Ask Qwen about archived Demo1 results on the Pi")
    modes.add_argument("--recompute",action="store_true",help="Recompute Demo1 from raw inputs using the Pi RAPTOR engine")
    modes.add_argument("--imu-a",action="store_true",help="Check the original RAPTOR IMU-A with its saved accelerometer profile")
    modes.add_argument("--imu-poses",action="store_true",help="Measure three stationary MPU6500 poses on Enter")
    modes.add_argument("--imu-motion",action="store_true",help="Guided MPU6500 relative motion test")
    modes.add_argument("--check-imu",action="store_true",help="Read MPU6500 identity and samples without configuration changes")
    modes.add_argument("--check-uwb",action="store_true",help="Read T2 packets for four seconds on a single J-Link CDC port")
    modes.add_argument("--live-cover",action="store_true",help="Offline interactive OV5647 demo with cached Qwen3 4B")
    modes.add_argument("--large-camera",choices=["qwen","llama","both"],help="Replay 7 cases on Pi 4 using Qwen3 4B or Llama 3.2 3B")
    modes.add_argument("--compare-camera",action="store_true",help="Replay the same 7 cases on Qwen, Gemma and Llama without capture")
    modes.add_argument("--plan-cover",action="store_true",help="Compare camera follow-up proposals with a reference policy, no capture")
    modes.add_argument("--review-cover",action="store_true",help="Classify recorded medians and synthetic controls without opening a camera")
    modes.add_argument("--cover-test",action="store_true",help="Interactive open/covered/open test with 3 frames per phase")
    modes.add_argument("--camera-demo", action="store_true", help="Allow one suggested OV5647 frame check and review statistics")
    modes.add_argument("--check-camera",action="store_true",help="Capture one OV5647 frame on the Pi and return statistics only")
    modes.add_argument("--assess", action="store_true", help="Suggest one sensor check using passive inventory")
    modes.add_argument("--discover", action="store_true", help="Read OS inventory without deploying or starting models")
    modes.add_argument("--compare",action="store_true",help="Compare Turkish and English on matched intent tests")
    modes.add_argument("--verify",action="store_true",help="Run 12 original and 6 new English cases")
    p.add_argument("--env-started",action="store_true",help=argparse.SUPPRESS)
    p.add_argument("--model",choices=["both",*MODELS],default="both")
    p.add_argument("--session",type=Path)
    p.add_argument("--ask",action="append",help="With --agent or --investigate: ask this and exit (repeatable)")
    p.add_argument("--fault-bench",choices=["dev","test"],help="With --investigate: compare Qwen, rules and random choice on SIMULATED faults")
    p.add_argument("--label-bench",choices=["dev","test","replay","guard"],help="With --explore: compare Qwen and word rules on labelled texts, or replay SIMULATED signs")
    p.add_argument("--wifi-sudo",action="store_true",help="With --explore: list nearby networks with sudo -n, if the Pi owner allowed it")
    p.add_argument("--watch",action="store_true",help="With --explore: look again and again and compare with memory (Enter, p, q)")
    p.add_argument("--looks",type=int,default=0,help="With --watch: stop after N looks, 0 = until q")
    p.add_argument("--cycles",type=int,default=0,help="With --agent: run N complete diagnostics and exit")
    p.add_argument("--no-llm",action="store_true",help="With --agent: deterministic rules only, for comparison")
    p.add_argument("--threads",type=int,choices=[2,3],default=AGENT_THREADS,help="With --agent: CPU threads for Qwen")
    p.add_argument("--dashboard-port",type=int,default=AGENT_PORT,help="With --agent: local dashboard port")
    p.add_argument("--service",action="store_true",help="With --assistant: run detached on the Pi, without this terminal")
    p.add_argument("--connect",action="store_true",help="Open the dashboard of a running service and offer this PC for computing")
    p.add_argument("--stop-service",action="store_true",help="Stop the detached assistant on the Pi")
    p.add_argument("--no-pc",action="store_true",help="With --assistant or --connect: do not offer this PC for computing")
    a = p.parse_args()
    if a.connect or a.stop_service:
        if a.local or a.assistant or a.ask or a.service or a.connect==a.stop_service:
            p.error("Use --connect or --stop-service alone")
        if a.stop_service:
            sys.exit(subprocess.run(ssh("-T")+[STOP_SERVICE]).returncode)
        a.assistant = True
        sys.exit(connect(a))
    if a.service and (not a.assistant or a.ask):
        p.error("--service needs --assistant and no --ask")
    if a.assistant:
        if a.cycles or a.session or a.model!="both" or a.watch or a.looks or a.label_bench or a.fault_bench:
            p.error("--assistant uses --ask, --no-llm and optional --wifi-sudo")
        if not a.local:
            sys.exit(start_service(a) if a.service else relay_agent(a))
        sys.exit(run(a))
    if (a.ask or a.cycles or a.no_llm) and not (a.agent or a.investigate or a.explore):
        p.error("--ask and --no-llm need --agent, --investigate or --explore")
    if (a.wifi_sudo or a.label_bench or a.watch) and not a.explore:
        p.error("--wifi-sudo, --watch and --label-bench need --explore")
    if a.watch and (a.ask or a.label_bench) or not 0 <= a.looks <= 1000 or (a.looks and not a.watch):
        p.error("--watch works alone, with --looks 0 to 1000")
    if (a.cycles and not a.agent) or (a.fault_bench and not a.investigate):
        p.error("--cycles needs --agent, --fault-bench needs --investigate")
    if a.agent or a.investigate or a.explore:
        if a.model!="both" or a.session:
            p.error("This mode uses cached Qwen3 1.7B and fresh measurements only")
        if a.ask and a.cycles:
            p.error("Use --ask or --cycles, not both")
        if not 0 <= a.cycles <= 50:
            p.error("--cycles must be 0 to 50")
        if not a.local:
            sys.exit(relay_agent(a))
    if a.auto:
        if a.model!="both" or a.session:
            p.error("--auto uses fresh measurements only")
        if not a.local:
            sys.exit(auto_remote())
    if a.live:
        if a.model!="both" or a.session:
            p.error("--live uses cached Qwen3 1.7B and fresh measurements only")
        if not a.local:
            sys.exit(relay_live(live=True))
    if a.raptor or a.recompute:
        if a.model!="both" or a.session:
            p.error("Use these modes without --model or --session")
        if a.recompute:
            if a.local:
                p.error("Run --recompute from the PC")
            sys.exit(subprocess.run(ssh("-T")+[
                                     CHECK+"exec python3 -I -B -u - --recompute"],
                                    input=(pi.ROOT/"rpi/pi_raptor.py").read_bytes()).returncode)
        if not a.local:
            sys.exit(relay_live(True))
    if a.live_cover:
        if a.model!="both" or a.session:
            p.error("--live-cover uses Qwen3 4B and fresh frames")
        if not a.local:
            sys.exit(relay_live())
    if a.large_camera and (a.model!="both" or a.session):
        p.error("--large-camera selects its own models and replay cases")
    if a.compare_camera and (a.model!="both" or a.session):
        p.error("--compare-camera runs all three models without --session")
    if (a.assess or a.camera_demo or a.review_cover or a.plan_cover) and a.model=="both":
        a.model = "1.7"
    if a.discover or a.check_camera or a.cover_test or a.check_imu or a.imu_motion or a.imu_poses or a.imu_a or a.check_uwb:
        if a.session or a.local:
            p.error("Device checks run from the PC without a session")
        if a.cover_test or a.imu_poses:
            # Keep SSH stdin connected to the user's terminal for each prompt.
            import base64, zlib
            source = (pi.ROOT/("rpi/pi_imu.py" if a.imu_poses else "rpi/pi_camera.py")).read_bytes()
            task = "pose_test" if a.imu_poses else "cover_test"
            encoded = base64.b64encode(zlib.compress(source)).decode("ascii")
            command = CHECK + ("exec python3 -I -B -u -c 'import base64,zlib; "
                               "__name__=\"camera_test\"; "
                               f'exec(zlib.decompress(base64.b64decode("{encoded}"))); '
                               f"print(json.dumps({task}(),indent=2))'")
            sys.exit(subprocess.run(ssh("-tt")+[command]).returncode)
        script = "rpi/pi_imu.py" if a.check_imu or a.imu_motion or a.imu_a else "rpi/pi_camera.py" if a.check_camera else "rpi/pi_inventory.py"
        if a.check_uwb:
            script = "rpi/pi_uwb.py"
        source = (pi.ROOT/script).read_bytes()
        sys.exit(subprocess.run(ssh("-T")+[
                                 CHECK+"exec python3 -I -B -u -"+(" --motion" if a.imu_motion else " --imu-a" if a.imu_a else "")],input=source).returncode)
    if (a.compare or a.verify or a.assess or a.camera_demo or a.review_cover or a.plan_cover) and a.session:
        p.error("Benchmark modes cannot run with --session")
    if a.session and (not a.local or a.model=="both"):
        p.error("--session requires --local and a single model")
    if a.local:
        run(a)
    else:
        command = REMOTE+a.model+(" --compare" if a.compare else "")
        if a.verify:
            command += " --verify"
        if a.assess:
            command += " --assess"
        if a.camera_demo:
            command += " --camera-demo"
        if a.review_cover:
            command += " --review-cover"
        if a.plan_cover:
            command += " --plan-cover"
        if a.compare_camera:
            command += " --compare-camera"
        if a.large_camera:
            command += " --large-camera "+a.large_camera
        sys.exit(subprocess.run(ssh("-T")+[command],input=package()).returncode)
