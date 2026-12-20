"""Operator-supervised RAPTOR Test 9 v2 drive pulses over the identified ESP32 UART."""
import argparse
from dataclasses import asdict, dataclass
import json
import re
import signal
import subprocess
import time

from engineering import drive_preview
from rpi.pi_wheel_demo import pi_inference, validated

PORT = "/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0"
BAUD = 115200
HEARTBEAT_S = .25
PULSE_TICKS = 2
COMMANDS = {
    "forward": b"I 30\n",
    "backward": b"G 30\n",
    "left": b"L 60\n",
    "right": b"R 60\n",
}
STOP = b"S\n"
NUM = rb"(-?\d+(?:\.\d+)?)"
# Test 9 v2 reports two wheel target/measured pairs and unwrapped "donus" and "yol" fields.
TELEMETRY = re.compile(
    rb"^([A-Z]+)\s+\| SOL\s+" + NUM + rb"/\s*" + NUM + rb" rpm[^|]*\| SAG\s+"
    + NUM + rb"/\s*" + NUM + rb" rpm[^|]*\| x\s+" + NUM + rb"\s+y\s+" + NUM
    + rb" cm\s+donus\s+" + NUM + rb"\s+yol\s+" + NUM + rb" cm\s*\|"
)


@dataclass(frozen=True)
class Wheels:
    mode: str
    left_target_rpm: float
    left_rpm: float
    right_target_rpm: float
    right_rpm: float
    x_cm: float
    y_cm: float
    heading_deg: float
    path_cm: float

    def idle(self):
        return (self.mode == "DUR" and self.left_target_rpm == self.right_target_rpm == 0
                and max(abs(self.left_rpm), abs(self.right_rpm)) <= 1)


def parse(line):
    match = TELEMETRY.match(line.strip())
    if match:
        mode, *rates = match.groups()
        return Wheels(mode.decode("ascii"), *map(float, rates))
    return None


def settle(port, *, timeout=1.5, reject_moving=False):
    """Require consecutive fresh stopped samples from the supported telemetry format."""
    port.reset_input_buffer()
    deadline = time.monotonic() + timeout
    previous_idle = False
    while time.monotonic() < deadline:
        sample = parse(port.readline(256))
        if sample is None:
            continue
        if reject_moving and not sample.idle():
            raise RuntimeError("Wheel telemetry indicates motion or a nonzero target")
        if sample.idle() and previous_idle:
            return sample
        previous_idle = sample.idle()
    raise RuntimeError("No fresh consecutive stopped-wheel samples from RAPTOR Test 9 v2")


def write(port, payload):
    if port.write(payload) != len(payload):
        raise OSError("Serial write was incomplete")


def pulse(port, intent, *, wait=time.sleep):
    """Execute one bounded command and require fresh stop telemetry before returning."""
    if intent == "stop":
        write(port, STOP)
        return settle(port)
    command = COMMANDS.get(intent)
    if command is None:
        raise ValueError("Unsupported drive intent")
    settle(port, reject_moving=True)
    try:
        for _ in range(PULSE_TICKS):
            write(port, command)
            wait(HEARTBEAT_S)
    finally:
        write(port, STOP)
    return settle(port)


def open_controller():
    import serial

    for command in (["pgrep", "-f", "[p]i_bridge.py"], ["fuser", PORT]):
        if subprocess.run(command, capture_output=True).returncode != 1:
            raise RuntimeError("The Wi-Fi bridge or another process may own the ESP32 serial port")
    port = serial.Serial(port=None, baudrate=BAUD, timeout=.12, write_timeout=.2, exclusive=True)
    port.dtr = port.rts = False
    port.port = PORT
    port.open()
    try:
        time.sleep(2)
    except BaseException:
        port.close()
        raise
    return port


def interpret(prompt, use_model):
    intent = drive_preview.known_intent(prompt)
    if intent or not use_model:
        return intent or "unsupported", "Rules"
    messages = [{"role": "system", "content": drive_preview.PROMPT}, {"role": "user", "content": prompt}]
    model, raw = pi_inference(messages, drive_preview.SCHEMA, print)
    if validated(raw, drive_preview.SCHEMA):
        return raw["intent"], model
    return "unsupported", model


def interactive(port, use_model):
    print("One short pulse per command. Use go front, go back, start, stop, turn left, turn right, or quit.")
    while True:
        prompt = input("RAPTOR> ").strip()
        if prompt.lower() in ("quit", "exit"):
            return
        if not 0 < len(prompt) <= 120:
            print("Enter one instruction, up to 120 characters.")
            continue
        intent, source = interpret(prompt, use_model)
        print(f"{source}: {intent}")
        if intent == "unsupported":
            continue
        if source != "Rules" and intent != "stop" and input("Type MOVE to run this pulse: ").strip() != "MOVE":
            continue
        print(pulse(port, intent))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--armed", action="store_true", help="Enable supervised motion after terminal confirmation")
    parser.add_argument("--qwen", action="store_true", help="Interpret paraphrases with local Qwen when armed")
    args = parser.parse_args()
    def interrupted(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    try:
        with open_controller() as port:
            print(json.dumps(asdict(settle(port, reject_moving=True))))
            if args.armed:
                print("Have an operator next to the robot with access to the motor power cutoff. Keep the path clear.")
                if input("Type ARM to enable short drive pulses: ").strip() == "ARM":
                    interactive(port, args.qwen)
    except (EOFError, KeyboardInterrupt):
        return
    except (ImportError, OSError, RuntimeError, ValueError, IndexError, KeyError, TypeError) as error:
        parser.exit(1, f"RAPTOR drive exited: {error}\n")


if __name__ == "__main__":
    main()
