import time

from . import devices, planner
from .replay import summarize_imu, summarize_uwb, summarize_estimates
from .diagnosis import diagnose


class Session:
    def __init__(self, path=None, wifi=False, camera=False, camera_index=0, *, inventory=None):
        self.inventory = inventory or devices.discover_pc
        self.path = path
        self.camera_index = camera_index
        self.pending = ['discover'] + (['imu_health','uwb_health','estimate_health'] if path else []) + (['wifi'] if wifi else []) + (['camera'] if camera else [])
        self.observations = {}

    def allowed(self):
        if 'discover' in self.pending:
            return ['discover']
        return list(self.pending) or ['finish']

    def call(self, tool):
        if tool not in self.allowed():
            raise ValueError('Tool not permitted: ' + tool)
        if tool == 'discover':
            out = {'pc': self.inventory(), 'replay': self.path.name if self.path else None,
                   'sources': ['REAL RECORDED RAPTOR'] if self.path else [], 'live_metric_position': False}
        elif tool in ('imu_health','uwb_health','estimate_health'):
            out = {'data_source':'REAL RECORDED RAPTOR', **{'imu_health':summarize_imu,'uwb_health':summarize_uwb,'estimate_health':summarize_estimates}[tool](self.path)}
        elif tool == 'wifi':
            out = {'data_source':'LIVE PC', **devices.scan_wifi()}
        elif tool == 'camera':
            out = {'data_source':'LIVE PC', **devices.camera_ocr(self.camera_index)}
        else:
            out = diagnose(self.observations, self.path is not None)
        if tool != 'finish': self.pending.remove(tool)
        self.observations[tool] = out
        return out


def run(session, mode, model, emit, selector=planner.choose):
    for _ in range(8):
        start = time.monotonic()
        d = selector(session,model) if mode == 'ai' else {'tool':session.allowed()[0], 'reason':'Deterministic baseline'}
        if not isinstance(d,dict) or d.get('tool') not in session.allowed() or not isinstance(d.get('reason'),str):
            raise ValueError('Invalid model decision; nothing executed')
        tool = d['tool']; output = session.call(tool)
        emit({'tool':tool,'reason':d['reason'],'output':output,'elapsed_s':round(time.monotonic()-start,3),'mode':mode})
        if tool == 'finish': return output
    raise RuntimeError('Action budget exceeded')
