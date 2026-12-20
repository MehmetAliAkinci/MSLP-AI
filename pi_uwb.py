# Parser copied from RAPTOR UWB/communication/protocol.py for isolated deployment.
"""RAPTOR package JSONL protocol; no RF command/firmware assumptions."""
import json
from pathlib import Path
from statistics import median
import time
from collections import Counter
import os

STATUSES = {'OK', 'TIMEOUT', 'INVALID', 'RADIO_ERROR', 'SYNC_LOST'}

def integer(value, low=0, high=0xffffffff):
    return type(value) is int and low <= value <= high

def parse(line):
    obj = json.loads(line)
    if not isinstance(obj, dict):
        raise ValueError('packet must be object')
    if 'error' in obj or obj.get('diag') == 'boot':
        return obj
    if not integer(obj.get('tag_id'), 1, 8) or not integer(obj.get('sequence')) or not integer(obj.get('timestamp_ms')):
        raise ValueError('invalid header')
    set_id = obj.get('set_id')
    ids = list(range(1, 7)) if set_id is None else list(range(4*set_id-3, 4*set_id+1)) if integer(set_id, 1, 2) else []
    ranges = obj.get('ranges')
    if not ids or not isinstance(ranges, list) or len(ranges) != len(ids):
        raise ValueError('invalid set/range count')
    for expected, r in zip(ids, ranges):
        if not isinstance(r, dict) or type(r.get('anchor_id')) is not int or r['anchor_id'] != expected or r.get('status') not in STATUSES:
            raise ValueError('invalid anchor/status')
        if r['status'] == 'OK':
            if not integer(r.get('distance_mm'), 0, 100000) or not integer(r.get('timestamp_ms')):
                raise ValueError('invalid distance/timestamp')
            if (obj['timestamp_ms'] - r['timestamp_ms']) & 0xffffffff >= 100:
                raise ValueError('stale device result')
        elif r.get('distance_mm') is not None or r.get('timestamp_ms') is not None:
            raise ValueError('unavailable result must be null')
    return obj


def summarize(lines):
    seen, distances = set(), {}
    outcomes = Counter()
    per_frame = Counter()
    invalid = other = peak = 0
    for line in lines:
        try:
            packet = parse(line)
        except (ValueError, TypeError, RecursionError):
            invalid += 1
            continue
        if 'error' in packet or packet.get('diag')=='boot' or packet.get('tag_id')!=2:
            other += 1
            continue
        key = (packet['sequence'],packet['timestamp_ms'])
        if key in seen:
            continue
        seen.add(key)
        valid = [r for r in packet['ranges'] if r['status']=='OK' and r['distance_mm']>0]
        outcomes.update(r['status'] if r.get('distance_mm')!=0 else 'ZERO_DISTANCE' for r in packet['ranges'])
        per_frame[len(valid)] += 1
        peak = max(peak,len(valid))
        for r in valid:
            distances.setdefault(r['anchor_id'],[]).append(r['distance_mm'])
    status = ('RANGES_RECEIVED' if distances else 'T2_NO_VALID_RANGES' if seen else
              'NO_T2_PACKETS' if invalid or other else 'NO_COMPLETE_LINES')
    return dict(status=status, t2_packets=len(seen),invalid_lines=invalid,other_lines=other,
                max_anchors_per_packet=peak,position='NOT_COMPUTED',range_statuses=dict(outcomes),
                packets_by_valid_anchor_count=dict(per_frame),
                raw_ranges={f'A{k}':dict(samples=len(v),median_m=median(v)/1000)
                            for k,v in sorted(distances.items())})


def capture(port):
    deadline = time.monotonic()+4
    buffer = b''
    while time.monotonic()<deadline:
        buffer += port.read(1024)
        while b'\n' in buffer:
            line,_,buffer = buffer.partition(b'\n')
            if line.strip():
                yield line
        if len(buffer)>4096:
            buffer = b''


def candidates(root=Path('/sys/class/tty')):
    for tty in root.glob('ttyACM[0-9]*'):
        for parent in (tty/'device').resolve().parents:
            if (parent/'idVendor').exists():
                identity = [(parent/k).read_text().strip() for k in ('idVendor','idProduct')]
                if identity==['1366','0105']:
                    yield '/dev/'+tty.name
                break


def in_use(port):
    # Also detect readers that did not take pyserial's advisory lock.
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            for fd in (proc/'fd').iterdir():
                try:
                    if os.readlink(fd)==port:
                        return True
                except OSError:
                    continue
        except OSError:
            continue
    return False


def check():
    try:
        ports = list(candidates())
        if len(ports)!=1:
            return dict(status='NO_UNIQUE_JLINK', candidates=ports)
        if in_use(ports[0]):
            return dict(status='BUSY')
        import serial
        with serial.Serial(ports[0],115200,timeout=.2,exclusive=True) as port:
            return dict(port=ports[0],**summarize(capture(port)))
    except ImportError:
        return dict(status='PYSERIAL_UNAVAILABLE')
    except OSError as exc:
        return dict(status='PORT_BUSY_OR_IO_ERROR',detail=str(exc))


if __name__=='__main__':
    print(json.dumps(check(),indent=2))

