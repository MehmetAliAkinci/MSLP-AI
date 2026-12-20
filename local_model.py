"""Run project-owned Qwen3 4B using an isolated local Ollama process."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / 'models' / 'ollama'
MODEL = 'qwen3:4b'
PORT = 11501
URL = f'http://127.0.0.1:{PORT}'


def request(path, body=None, timeout=5):
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type':'application/json'})
    # Local endpoint only; do not use an environment HTTP proxy.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as response:
        return json.load(response)


def start():
    exe = shutil.which('ollama')
    if not exe:
        raise RuntimeError('Ollama executable is not on PATH.')
    manifest = MODEL_DIR / 'manifests/registry.ollama.ai/library/qwen3/4b'
    if not manifest.is_file():
        raise RuntimeError('Project-local Qwen3 4B model is missing.')
    for layer in [json.loads(manifest.read_text())['config'], *json.loads(manifest.read_text())['layers']]:
        f = MODEL_DIR / 'blobs' / layer['digest'].replace(':','-')
        if not f.is_file() or f.stat().st_size != layer['size']:
            raise RuntimeError(f'Missing or truncated model blob: {f.name}')
    home = ROOT / '.runtime-home'; home.mkdir(exist_ok=True)
    (home/'.ollama').mkdir(exist_ok=True)
    env = dict(os.environ, OLLAMA_HOST=f'127.0.0.1:{PORT}', OLLAMA_MODELS=str(MODEL_DIR),
               OLLAMA_NO_CLOUD='true', OLLAMA_NOPRUNE='true', OLLAMA_NOHISTORY='true',
               USERPROFILE=str(home), HOME=str(home), NO_PROXY='127.0.0.1,localhost')
    log = (ROOT/'ollama_local.log').open('wb')
    try:
        proc = subprocess.Popen([exe,'serve'], env=env, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    finally:
        log.close()
    deadline=time.monotonic()+30
    try:
        while time.monotonic()<deadline:
            if proc.poll() is not None:
                raise RuntimeError(f'Local Ollama exited ({proc.returncode}). See ollama_local.log.')
            try:
                tags=request('/api/tags',timeout=2)
                if proc.poll() is None and any(m.get('name')==MODEL for m in tags.get('models',[])):
                    return proc
            except (OSError, ValueError):
                pass
            time.sleep(.5)
        raise RuntimeError('Project Ollama did not become reachable. See ollama_local.log.')
    except BaseException:
        stop(proc)
        raise


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait(timeout=5)


def smoke():
    result=request('/api/chat',{'model':MODEL,'stream':False,'think':False,
        'format':{'type':'object','properties':{'tool':{'type':'string','enum':['discover']},'reason':{'type':'string'}},'required':['tool','reason'],'additionalProperties':False},
        'messages':[{'role':'system','content':'Choose the only permitted engineering tool, discover. Reply with a JSON object and a reason of at most 15 words.'},{'role':'user','content':'Find what hardware is available.'}],
        'options':{'temperature':0,'num_ctx':4096,'num_predict':80}}, timeout=180)
    decision=json.loads(result['message']['content'])
    if decision.get('tool')!='discover' or not isinstance(decision.get('reason'),str):
        raise RuntimeError('Model emitted invalid tool decision')
    out={'status':'PASS','model_reported':result.get('model'),'decision':decision,'total_duration_ns':result.get('total_duration')}
    (ROOT/'model_smoke.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
    print(json.dumps(out,indent=2),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--session',type=Path,help='Optional RAPTOR replay to run after smoke test')
    args=p.parse_args()
    proc=None
    try:
        proc=start()
        print(f'Project model ready at {URL}',flush=True)
        smoke()
        if args.session:
            env=dict(os.environ,PHYSICAL_AI_OLLAMA_URL=URL,NO_PROXY='127.0.0.1,localhost')
            return subprocess.call([sys.executable,str(ROOT/'physical_ai.py'),'--mode','ai','--session',str(args.session),'--log',str(ROOT/'ai_replay_v02.jsonl')],env=env)
        return 0
    except Exception as e:
        print(f'ERROR: {e}',file=sys.stderr,flush=True); return 1
    finally:
        if proc is not None:
            if proc.poll() is None:
                try:
                    request('/api/generate',{'model':MODEL,'prompt':'','keep_alive':0},timeout=10)
                except (OSError,ValueError):
                    pass
            stop(proc)


if __name__=='__main__': raise SystemExit(main())
