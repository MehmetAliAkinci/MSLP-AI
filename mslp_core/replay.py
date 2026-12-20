import collections
import json
import math
import statistics


def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def vector(x):
    return isinstance(x, list) and len(x) == 3 and all(map(finite, x))


def rows(path):
    with path.open(encoding='utf-8') as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError('not an object')
                yield row
            except ValueError as e:
                raise ValueError(f'{path.name}:{line_no}: malformed record') from e


def summarize_imu(path):
    acc, gyro, times = [], [], []
    rejected = 0
    for r in rows(path / 'inputs.jsonl'):
        if r.get('kind') != 'imu':
            continue
        if not (vector(r.get('acc_g')) and vector(r.get('gyro_dps')) and finite(r.get('t_ns'))):
            rejected += 1
            continue
        acc.append(r['acc_g']); gyro.append(r['gyro_dps']); times.append(r['t_ns'])
    if not times:
        return {'status': 'NO_DATA', 'valid_samples': 0, 'invalid_samples': rejected}
    dt = [(b-a)/1e9 for a,b in zip(times,times[1:])]
    pos = [d for d in dt if d>0]
    norms = [math.sqrt(sum(v*v for v in a)) for a in acc]
    def axis_summary(v):
        return {'mean': [round(statistics.mean(c), 5) for c in zip(*v)], 'std': [round(statistics.pstdev(c), 5) for c in zip(*v)]}
    return {'status': 'RECORDED_DATA', 'valid_samples': len(times), 'invalid_samples': rejected,
            'duration_s': round((max(times)-min(times))/1e9, 3), 'median_rate_hz': round(1/statistics.median(pos), 2) if pos else None,
            'nonpositive_intervals': len(dt)-len(pos), 'max_gap_ms': round(max(pos)*1000, 3) if pos else None,
            'acc_g': axis_summary(acc), 'gyro_dps': axis_summary(gyro),
            'acc_norm_g_mean': round(statistics.mean(norms),5), 'acc_norm_g_std': round(statistics.pstdev(norms),5),
            'note': 'Session-wide statistics include possible motion; means are not inferred sensor biases. No raw IMU position integrated.'}


def valid_anchor(value):
    return (type(value) is int or
            isinstance(value, str) and value.strip().upper() not in ('', 'UNKNOWN', 'NULL', 'NONE'))


def summarize_uwb(path):
    statuses = collections.Counter(); usable = collections.Counter(); anchors = collections.defaultdict(collections.Counter)
    packets = 0
    for r in rows(path / 'inputs.jsonl'):
        if r.get('kind') != 'uwb':
            continue
        packets += 1; good = set()
        for a in r.get('packet', {}).get('ranges', []):
            status = str(a.get('status', 'UNKNOWN')); aid = str(a.get('anchor_id', 'UNKNOWN'))
            statuses[status] += 1; anchors[aid][status] += 1
            distance = a.get('distance_mm')
            if status == 'OK' and valid_anchor(a.get('anchor_id')) and finite(distance) and distance > 0:
                good.add(aid.strip())
        usable[len(good)] += 1
    return {'status': 'RECORDED_DATA' if packets else 'NO_DATA', 'packets': packets,
            'range_status_counts': dict(statuses), 'anchor_status_counts': dict(anchors), 'usable_anchor_count_histogram': dict(usable),
            'packets_with_3_or_more_ok_ranges': sum(n for k,n in usable.items() if k>=3),
            'note': 'Three usable ranges are a necessary count check, not proof of good geometry or accuracy.'}


def summarize_estimates(path):
    counts = collections.Counter(); last = None; last_valid = None; valid = 0
    for r in rows(path / 'outputs.jsonl'):
        if r.get('kind') != 'estimate' or r.get('source') != 'uwb':
            continue
        status = str(r.get('status', 'UNKNOWN')); counts[status] += 1
        last = {'status': status, 't_ns': r.get('t_ns'), 'reason': r.get('reason')}
        if status in ('FIX','DEGRADED') and finite(r.get('x_m')) and finite(r.get('y_m')):
            last['has_xy'] = True
            valid += 1
            last_valid = {'x_m': r['x_m'], 'y_m': r['y_m'], 't_ns': r.get('t_ns'), 'status': status, 'frame': 'recorded RAPTOR arena'}
    return {'status': 'RECORDED_DATA' if counts else 'NO_DATA', 'uwb_estimate_status_counts': dict(counts),
            'valid_coordinate_records': valid, 'last_record': last, 'last_recorded_metric_estimate': last_valid,
            'note': 'Prior RAPTOR estimates, not fresh coordinates, not independent ground truth; no RMSE claimed.'}
