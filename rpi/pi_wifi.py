"""Read-only Wi-Fi observation. Never connects and never changes a setting.

Listing nearby networks needs root on Linux. Without it only the network in use can be
read, and the result says so. With --sudo the one command in SCAN is run through
'sudo -n', which works only if the owner of the Pi has allowed it.
"""
import hashlib
import json
import re
import subprocess
import sys
import unicodedata

IW = "/usr/sbin/iw"
SCAN = ("dev", "{}", "scan")
FRESH_MS = 30_000
MAX_NETWORKS = 40


def clean_ssid(raw):
    """Decode iw's \\xNN escapes. The result is untrusted text: no control characters, at most 32."""
    data = re.sub(rb"\\x([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]), raw.encode("utf8", "surrogateescape"))
    text = data.decode("utf8", "replace")
    return " ".join("".join(c if unicodedata.category(c)[0] != "C" else " " for c in text).split())[:32]


def key(bssid):
    """Stable short name for an access point, so records hold no hardware address."""
    # Preserve the stored access-point IDs used to match earlier place observations.
    return hashlib.sha256(b"mali:" + bssid.lower().encode()).hexdigest()[:12]


def radio(bssid, freq):
    """One transmitter usually announces several names with addresses that differ only in the last digit."""
    return key(f"{bssid.lower()[:-1]}/{freq}")


def parse_scan(text):
    networks = []
    for block in re.split(r"(?m)^BSS ", text)[1:]:
        bssid = block[:17]
        signal = re.search(r"^\s*signal: (-?[\d.]+) dBm", block, re.M)
        ssid = re.search(r"^\s*SSID: ?(.*)$", block, re.M)
        freq = re.search(r"^\s*freq: ([\d.]+)", block, re.M)
        seen = re.search(r"^\s*last seen: (\d+) ms ago", block, re.M)
        if re.fullmatch(r"[0-9a-f:]{17}", bssid) and signal:
            networks.append({"ap": key(bssid), "ssid": clean_ssid(ssid[1]) if ssid else "", "signal_dbm": float(signal[1]),
                             "freq_mhz": int(float(freq[1])) if freq else None, "age_ms": int(seen[1]) if seen else None,
                             "connected": "-- associated" in block.split("\n", 1)[0],
                             "radio": radio(bssid, int(float(freq[1])) if freq else None)})
    return sorted(networks, key=lambda n: -n["signal_dbm"])


def parse_link(text):
    bssid = re.search(r"Connected to ([0-9a-f:]{17})", text)
    signal = re.search(r"signal: (-?\d+) dBm", text)
    if not bssid or not signal:
        return None
    ssid, freq = re.search(r"^\s*SSID: ?(.*)$", text, re.M), re.search(r"freq: ([\d.]+)", text)
    return {"ap": key(bssid[1]), "ssid": clean_ssid(ssid[1]) if ssid else "", "signal_dbm": float(signal[1]),
            "freq_mhz": int(float(freq[1])) if freq else None, "age_ms": 0, "connected": True,
            "radio": radio(bssid[1], int(float(freq[1])) if freq else None)}


def check(use_sudo=False, run=subprocess.run):
    def iw(*args, prefix=(), timeout=15):
        return run([*prefix, IW, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="surrogateescape",
                   timeout=timeout)
    try:
        listing = iw("dev").stdout
        names = re.findall(r"Interface (\S+)", listing)
        if not names:
            return {"status": "NO_WIFI_INTERFACE"}
        name = names[0]
        link = parse_link(iw("dev", name, "link").stdout)
        command = [part.format(name) for part in SCAN]
        scan = iw(*command, prefix=("sudo", "-n") if use_sudo else ())
        if scan.returncode == 0:
            found = [n for n in parse_scan(scan.stdout) if (n["age_ms"] or 0) <= FRESH_MS][:MAX_NETWORKS]
            if link and not any(n["ap"] == link["ap"] for n in found):
                found.append(link)
            return {"status": "SCANNED", "coverage": "nearby", "networks": found}
        reason = "scanning needs root" if "not permitted" in scan.stderr or "password" in scan.stderr else \
            "interface busy" if "busy" in scan.stderr else "scan failed"
        # The kernel's old scan results are not used: their signal can be hours old.
        return {"status": "LINK_ONLY" if link else "NO_CURRENT_NETWORK", "coverage": "connected network only",
                "reason": reason, "networks": [link] if link else []}
    except subprocess.TimeoutExpired:
        return {"status": "TIMEOUT"}
    except OSError as exc:
        return {"status": "COMMAND_ERROR", "reason": str(exc)[:120]}


if __name__ == "__main__":
    print(json.dumps(check("--sudo" in sys.argv), indent=2))
