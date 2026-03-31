# -*- coding: utf-8 -*-
"""
test_iobox.py
=============
Self-test script for arduino-iobox firmware on Windows.

Automatically finds the Arduino on a COM port, then exercises every command:
  - READ  (analog inputs A0–A5)
  - PWMx = value  (PWM outputs 0–5)
  - OUTx = value  (digital outputs 0–1)
  - INx           (digital inputs 0–1)

Prints a PASS / FAIL summary for each test.

Requirements:
    pip install pyserial
"""

import sys
import io
import time
import json
import serial
import serial.tools.list_ports

# Force UTF-8 output on Windows (avoids CP1252 UnicodeEncodeError)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# ── Configuration ─────────────────────────────────────────────────────────────
BAUD_RATE    = 115200
TIMEOUT_S    = 2.0          # seconds to wait for a single response line
SETTLE_S     = 2.0          # seconds to wait after opening port (Arduino reset)
PWM_CHANNELS = 6            # PWM0 … PWM5
OUT_CHANNELS = 2            # OUT0 … OUT1
IN_CHANNELS  = 2            # IN0  … IN1

# ── Colour helpers (Windows ANSI via virtual terminal) ────────────────────────
GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
RESET  = "\033[0m"

def ok(msg):  print(f"  {GREEN}PASS{RESET}  {msg}")
def fail(msg): print(f"  {RED}FAIL{RESET}  {msg}")
def info(msg): print(f"  {YELLOW}INFO{RESET}  {msg}")

# ── Enable ANSI colours on Windows ───────────────────────────────────────────
import ctypes
try:
    kernel32 = ctypes.windll.kernel32
    kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
except Exception:
    pass  # not critical

# ── Port discovery ────────────────────────────────────────────────────────────
def find_arduino_port():
    """Return the first COM port that looks like an Arduino / FTDI adapter."""
    candidates = []
    for port in serial.tools.list_ports.comports():
        desc = (port.description or "").lower()
        mfr  = (port.manufacturer or "").lower()
        vid  = port.vid  # USB vendor ID (int or None)
        # Common VIDs: Arduino LLC 0x2341, FTDI 0x0403, CH340 0x1A86, CP210x 0x10C4
        arduino_vids = {0x2341, 0x0403, 0x1A86, 0x10C4, 0x1B4F}
        if vid in arduino_vids:
            candidates.append((port.device, f"VID 0x{vid:04X} — {port.description}"))
        elif any(k in desc or k in mfr for k in ("arduino", "ftdi", "ch340", "cp210", "usb serial")):
            candidates.append((port.device, port.description))

    if not candidates:
        return None, None
    # Prefer the last enumerated port (usually the most recently plugged device)
    return candidates[-1]


# ── Low-level serial helpers ──────────────────────────────────────────────────
def send(ser, command: str) -> str:
    """Send a command and return the first non-empty response line."""
    ser.reset_input_buffer()
    ser.write((command + "\n").encode())
    deadline = time.time() + TIMEOUT_S
    while time.time() < deadline:
        line = ser.readline().decode(errors="replace").strip()
        if line:
            return line
    return ""


def send_json(ser, command: str):
    """Send a command and parse the JSON response. Returns dict or None."""
    raw = send(ser, command)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


# ── Individual test routines ──────────────────────────────────────────────────
def test_read(ser):
    print("\n-- READ (analog inputs) " + "-"*37)
    data = send_json(ser, "READ")
    if data is None:
        fail("No valid JSON response to READ")
        return False
    expected_keys = {"A0", "A1", "A2", "A3", "A4", "A5"}
    missing = expected_keys - data.keys()
    if missing:
        fail(f"Missing keys in response: {missing}  got: {data}")
        return False
    for k, v in data.items():
        if not isinstance(v, (int, float)):
            fail(f"Key {k} has non-numeric value: {v!r}")
            return False
        if not (0.0 <= v <= 5.5):
            fail(f"Key {k} value {v} V out of plausible range [0, 5.5]")
            return False
    ok(f"READ → {data}")
    return True


def test_read_multiple(ser, n=3):
    print(f"\n-- READ{n} (multiple readings) " + "-"*31)
    ser.reset_input_buffer()
    ser.write(f"READ{n}\n".encode())
    lines = []
    deadline = time.time() + TIMEOUT_S * n
    while time.time() < deadline and len(lines) < n:
        line = ser.readline().decode(errors="replace").strip()
        if line:
            lines.append(line)
    if len(lines) != n:
        fail(f"Expected {n} lines, got {len(lines)}")
        return False
    for i, line in enumerate(lines):
        try:
            json.loads(line)
        except json.JSONDecodeError:
            fail(f"Line {i+1} is not valid JSON: {line!r}")
            return False
    ok(f"READ{n} → received {n} valid JSON lines")
    return True


def test_pwm(ser):
    print("\n-- PWMx = value (PWM outputs) " + "-"*32)
    all_ok = True
    test_values = [0, 128, 255]
    for ch in range(PWM_CHANNELS):
        for val in test_values:
            cmd = f"PWM{ch} = {val}"
            data = send_json(ser, cmd)
            key = f"PWM{ch}"
            if data is None or key not in data or data[key] != val:
                fail(f"{cmd!r} → unexpected response: {data!r}")
                all_ok = False
            else:
                ok(f"{cmd!r} → {data}")
        # Reset to 0 after test
        send(ser, f"PWM{ch} = 0")
    return all_ok


def test_dout(ser):
    print("\n-- DOUTx = value (digital outputs) " + "-"*26)
    all_ok = True
    for ch in range(OUT_CHANNELS):
        for val in [1, 0]:
            cmd = f"DOUT{ch} = {val}"
            data = send_json(ser, cmd)
            key = f"DOUT{ch}"
            if data is None or key not in data or data[key] != val:
                fail(f"{cmd!r} → unexpected response: {data!r}")
                all_ok = False
            else:
                ok(f"{cmd!r} → {data}")
    return all_ok


def test_din(ser):
    print("\n-- DINx (digital inputs) " + "-"*36)
    all_ok = True
    for ch in range(IN_CHANNELS):
        cmd = f"DIN{ch}"
        data = send_json(ser, cmd)
        key = f"DIN{ch}"
        if data is None or key not in data or data[key] not in (0, 1):
            fail(f"{cmd!r} → unexpected response: {data!r}")
            all_ok = False
        else:
            level = "HIGH (pull-up, pin open)" if data[key] == 1 else "LOW (pin pulled to GND)"
            ok(f"{cmd!r} → {data}  ({level})")
    return all_ok


def test_error_handling(ser):
    print("\n-- Error handling " + "-"*42)
    all_ok = True
    bad_commands = [
        ("GARBAGE",        "unknown command"),
        ("PWM9 = 0",       "invalid PWM channel"),
        ("PWM0 = 999",     "PWM value out of range"),
        ("PWM0",           "missing '='"),
        ("DOUT9 = 0",      "invalid DOUT channel"),
        ("DOUT0 = 5",      "DOUT value out of range"),
        ("DIN9",           "invalid DIN channel"),
    ]
    for cmd, expected_fragment in bad_commands:
        raw = send(ser, cmd)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            fail(f"{cmd!r} → non-JSON response: {raw!r}")
            all_ok = False
            continue
        err = data.get("error", "")
        if expected_fragment.lower() in err.lower():
            ok(f"{cmd!r} → {data}")
        else:
            fail(f"{cmd!r} → expected error containing {expected_fragment!r}, got: {data!r}")
            all_ok = False
    return all_ok


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print("=" * 60)
    print("  arduino-iobox self-test")
    print("=" * 60)

    # 1. Find port
    port, desc = find_arduino_port()
    if port is None:
        print(f"\n{RED}ERROR{RESET}: No Arduino / FTDI COM port found.")
        print("  Connect the Arduino and re-run, or specify the port manually.")
        sys.exit(1)
    info(f"Found: {port}  ({desc})")

    # 2. Open serial connection
    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=TIMEOUT_S)
    except serial.SerialException as e:
        print(f"\n{RED}ERROR{RESET}: Could not open {port}: {e}")
        sys.exit(1)

    info(f"Opened {port} at {BAUD_RATE} baud — waiting {SETTLE_S} s for Arduino reset …")
    time.sleep(SETTLE_S)
    ser.reset_input_buffer()

    # 3. Run tests
    results = {}
    results["READ"]           = test_read(ser)
    results["READ3"]          = test_read_multiple(ser, 3)
    results["PWM"]            = test_pwm(ser)
    results["DOUT"]           = test_dout(ser)
    results["DIN"]            = test_din(ser)
    results["Error handling"] = test_error_handling(ser)

    ser.close()

    # 4. Summary
    print("\n" + "=" * 60)
    print("  Summary")
    print("=" * 60)
    all_passed = True
    for name, passed in results.items():
        status = f"{GREEN}PASS{RESET}" if passed else f"{RED}FAIL{RESET}"
        print(f"  {status}  {name}")
        if not passed:
            all_passed = False

    print()
    if all_passed:
        print(f"  {GREEN}All tests passed.{RESET}")
        sys.exit(0)
    else:
        print(f"  {RED}Some tests FAILED — check output above.{RESET}")
        sys.exit(1)


if __name__ == "__main__":
    main()
