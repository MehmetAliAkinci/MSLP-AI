"""EggClub read-only diagnostics CLI and compatibility imports."""
import argparse
import json
from pathlib import Path

from mali_core import planner, session as runtime
from mali_core.devices import discover_pc, scan_wifi, camera_ocr
from mali_core.replay import rows, summarize_estimates, summarize_imu, summarize_uwb
from mali_core.planner import CATALOG, _chat


class Session(runtime.Session):
    def __init__(self, path=None, wifi=False, camera=False, camera_index=0):
        super().__init__(path, wifi, camera, camera_index, inventory=discover_pc)


def choose(session, model):
    return planner.choose(session, model, chat=_chat)


def run(session, mode, model, emit):
    return runtime.run(session, mode, model, emit, selector=choose)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=['ai','baseline'],default='baseline'); p.add_argument('--model',default='qwen3:4b')
    p.add_argument('--session',type=Path,help='Existing RAPTOR session directory, read-only')
    p.add_argument('--wifi',action='store_true',help='Opt in to reading visible SSIDs (included in local log)')
    p.add_argument('--camera',action='store_true',help='Opt in to local single-frame OCR (OCR text logged)')
    p.add_argument('--camera-index',type=int,default=0); p.add_argument('--log',type=Path,default=Path('physical_ai_v02.jsonl'))
    p.add_argument('--report', action='store_true', help='Offline Turkish replay summary only, without device discovery or log writes')
    a=p.parse_args()
    if a.report and (not a.session or a.wifi or a.camera or a.mode != 'baseline'):
        p.error('--report requires --session and baseline mode without live sources')
    if a.session and not all((a.session/n).is_file() for n in ['inputs.jsonl','outputs.jsonl']): p.error('Session must contain inputs.jsonl and outputs.jsonl')
    if a.report:
        from mali_core.report import render
        from mali_core.diagnosis import diagnose
        try:
            result = diagnose({"uwb_health": summarize_uwb(a.session),
                               "estimate_health": summarize_estimates(a.session)}, True)
            print(render(a.session.name, result))
        except (ValueError, OSError) as error:
            p.error(str(error))
        return
    if a.session and a.log.resolve().is_relative_to(a.session.resolve()): p.error('Log must not be written inside the replay session')
    with a.log.open('w',encoding='utf-8') as f:
        def emit(event):
            line=json.dumps(event,ensure_ascii=True,allow_nan=False); print(line,flush=True); f.write(line+'\n'); f.flush()
        try:
            run(Session(a.session,a.wifi,a.camera,a.camera_index),a.mode,a.model,emit)
        except Exception as e:
            emit({'status':'ERROR','type':type(e).__name__,'message':str(e),'mode':a.mode}); raise SystemExit(1)


if __name__=='__main__': main()
