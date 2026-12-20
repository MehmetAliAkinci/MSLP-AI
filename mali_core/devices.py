import json
import shutil
import subprocess


def command(args, timeout=25, data=None):
    import locale
    result = subprocess.run(args, input=data, capture_output=True, timeout=timeout)
    return result.returncode, result.stdout.decode(locale.getpreferredencoding(False), errors="replace")


def registered_usb(reason):
    """Fallback: OS registrations are historical, not evidence of current presence."""
    try:
        import winreg
        devices = []
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Enum\USB') as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                family = winreg.EnumKey(root, i)
                with winreg.OpenKey(root, family) as key:
                    for j in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key, winreg.EnumKey(key, j)) as dev:
                                def get(name):
                                    try: return winreg.QueryValueEx(dev, name)[0]
                                    except OSError: return None
                                name = get('FriendlyName') or get('DeviceDesc') or family
                                devices.append({'name': str(name).split(';')[-1], 'class': get('Class') or 'USB', 'hardware_family': family, 'status': 'PRESENCE_UNKNOWN'})
                        except OSError:
                            continue
        unique = list({(d['hardware_family'],d['name']):d for d in devices}.values())
        return {'status':'REGISTERED_ONLY', 'devices':unique, 'reason':reason,
                'note':'Windows USB registry entries may describe disconnected hardware; sensor identity and live presence are not verified.'}
    except (OSError, ImportError):
        return {'status':'UNAVAILABLE', 'reason':reason}


def discover_pc():
    """Enumerate OS-visible devices; a bus/device name is not proof of sensor identity."""
    ps = "$ErrorActionPreference='Stop'; Get-CimInstance Win32_PnPEntity | Where-Object {$_.PNPClass -in @('Camera','Image','Ports','Net','Sensor')} | Select-Object Name,PNPClass,Status | ConvertTo-Json -Compress"
    try:
        code, out = command(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', ps])
        if code:
            return registered_usb(f'PnP query failed ({code})')
        devices = json.loads(out) if out.strip() else []
        if isinstance(devices, dict):
            devices = [devices]
        return {'status': 'OK', 'devices': [{'name': d.get('Name'), 'class': d.get('PNPClass'), 'status': d.get('Status')} for d in devices],
                'note': 'OS inventory only; serial/USB presence does not identify a sensor or prove readiness.'}
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return registered_usb(type(e).__name__)


def scan_wifi():
    """Explicit opt-in; no connection attempt, no coordinates inferred."""
    try:
        code, out = command(['netsh', 'wlan', 'show', 'networks'])
        names = []
        for line in out.splitlines():
            left, sep, right = line.strip().partition(':')
            if sep and left.upper().startswith('SSID ') and left[5:].strip().isdigit() and right.strip():
                names.append(right.strip())
        return {'status': ('OK' if names else 'NO_OBSERVATIONS') if code == 0 else 'UNAVAILABLE', 'ssids': sorted(set(names)),
                'command_exit_code':code,
                'note': 'Network names alone cannot establish geographic location.'}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {'status': 'UNAVAILABLE', 'reason': type(e).__name__}


def camera_ocr(index=0):
    """Opt-in single image, no image persisted, local OCR only."""
    tesseract = shutil.which('tesseract')
    if not tesseract:
        return {'status': 'UNAVAILABLE', 'reason': 'Tesseract executable not found; camera was not opened.'}
    try:
        import cv2
    except ImportError:
        return {'status': 'UNAVAILABLE', 'reason': 'OpenCV not installed.'}
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    try:
        ok, frame = cap.read() if cap.isOpened() else (False, None)
        if not ok:
            return {'status': 'UNAVAILABLE', 'reason': 'No camera frame'}
        ok, enc = cv2.imencode('.png', frame)
        if not ok:
            return {'status': 'UNAVAILABLE', 'reason': 'Frame encoding failed'}
        code, txt = command([tesseract, 'stdin', 'stdout'], data=enc.tobytes())
        return {'status': 'OK' if code == 0 else 'UNAVAILABLE', 'text': txt.strip()[:1000] if code == 0 else '', 'note': 'OCR text is an unverified clue, not a coordinate.'}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {'status': 'UNAVAILABLE', 'reason': type(e).__name__}
    finally:
        cap.release()
