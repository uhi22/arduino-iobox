# -*- coding: utf-8 -*-
"""
find_connections.py
===================
Probes which analog inputs (A0-A3) are wired to which digital outputs
(DOUT0=D13, DOUT1=D12) on the arduino-iobox.

Method
------
For each DOUT channel:
  1. Set it HIGH (5 V).
  2. Read all analog inputs.
  3. Set it LOW (0 V).
  4. Read all analog inputs again.
  5. Any analog channel whose voltage changes significantly between
     HIGH and LOW is considered connected to that DOUT.

Requirements
------------
    pip install pyserial
"""

import sys
import io
import time
import json
import serial
import serial.tools.list_ports

# Force UTF-8 output on Windows
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# ── Configuration ─────────────────────────────────────────────────────────────
BAUD_RATE       = 115200
TIMEOUT_S       = 2.0
SETTLE_S        = 2.0       # wait after port open for Arduino reset
SWITCH_SETTLE_S = 0.05      # wait after toggling a DOUT before reading
THRESHOLD_V     = 0.5       # minimum voltage change to count as "connected"
ANALOG_CHANNELS = ["A0", "A1", "A2", "A3"]
DOUT_CHANNELS   = [0, 1]    # DOUT0=D13, DOUT1=D12

# ── Colour helpers ────────────────────────────────────────────────────────────
GREEN  = "\033[92m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
RESET  = "\033[0m"

import ctypes
try:
    ctypes.windll.kernel32.SetConsoleMode(ctypes.windll.kernel32.GetStdHandle(-11), 7)
except Exception:
    pass

# ── Port discovery ────────────────────────────────────────────────────────────
def find_arduino_port():
    for port in serial.tools.list_ports.comports():
        vid = port.vid
        desc = (port.description or "").lower()
        mfr  = (port.manufacturer or "").lower()
        arduino_vids = {0x2341, 0x0403, 0x1A86, 0x10C4, 0x1B4F}
        if vid in arduino_vids:
            return port.device, port.description
        if any(k in desc or k in mfr for k in ("arduino", "ftdi", "ch340", "cp210", "usb serial")):
            return port.device, port.description
    return None, None

# ── Serial helpers ────────────────────────────────────────────────────────────
def send_json(ser, command: str):
    ser.reset_input_buffer()
    ser.write((command + "\n").encode())
    deadline = time.time() + TIMEOUT_S
    while time.time() < deadline:
        line = ser.readline().decode(errors="replace").strip()
        if line:
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                return None
    return None

def set_dout(ser, channel: int, value: int):
    send_json(ser, f"DOUT{channel} = {value}")
    time.sleep(SWITCH_SETTLE_S)

def read_analog(ser) -> dict:
    """Return dict of {channel: voltage} for A0-A3."""
    data = send_json(ser, "READ")
    if data is None:
        return {}
    return {k: v for k, v in data.items() if k in ANALOG_CHANNELS}

# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print("=" * 60)
    print("  arduino-iobox — connection finder")
    print("  Probing DOUT0/DOUT1 -> A0..A3")
    print("=" * 60)

    # Find port
    port, desc = find_arduino_port()
    if port is None:
        print("ERROR: No Arduino COM port found.")
        sys.exit(1)
    print(f"\n  {YELLOW}INFO{RESET}  {port}  ({desc})")

    # Open port
    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=TIMEOUT_S)
    except serial.SerialException as e:
        print(f"ERROR: Could not open {port}: {e}")
        sys.exit(1)

    print(f"  {YELLOW}INFO{RESET}  Waiting {SETTLE_S} s for Arduino reset ...")
    time.sleep(SETTLE_S)
    ser.reset_input_buffer()

    # Reset all DOUTs to LOW before starting
    for ch in DOUT_CHANNELS:
        set_dout(ser, ch, 0)

    # Results: connections[dout_ch] = list of connected analog channels
    connections = {ch: [] for ch in DOUT_CHANNELS}
    # Raw measurements for display
    measurements = {}

    print()
    for dout_ch in DOUT_CHANNELS:
        print(f"  {CYAN}Probing DOUT{dout_ch} ...{RESET}")

        # Ensure all other DOUTs are LOW
        for other in DOUT_CHANNELS:
            if other != dout_ch:
                set_dout(ser, other, 0)

        # Read with DOUT LOW
        set_dout(ser, dout_ch, 0)
        v_low = read_analog(ser)

        # Read with DOUT HIGH
        set_dout(ser, dout_ch, 1)
        v_high = read_analog(ser)

        # Reset to LOW
        set_dout(ser, dout_ch, 0)

        measurements[dout_ch] = {"low": v_low, "high": v_high}

        for ch in ANALOG_CHANNELS:
            vl = v_low.get(ch, 0.0)
            vh = v_high.get(ch, 0.0)
            delta = abs(vh - vl)
            marker = f"  {GREEN}<-- CONNECTED (delta={delta:.3f} V){RESET}" if delta >= THRESHOLD_V else f"  (delta={delta:.3f} V)"
            print(f"    {ch}: LOW={vl:.3f} V  HIGH={vh:.3f} V{marker}")
            if delta >= THRESHOLD_V:
                connections[dout_ch].append(ch)

        print()

    ser.close()

    # Summary
    print("=" * 60)
    print("  Connection Summary")
    print("=" * 60)
    any_found = False
    for dout_ch, analog_chs in connections.items():
        if analog_chs:
            any_found = True
            for ach in analog_chs:
                print(f"  {GREEN}DOUT{dout_ch} (D{'13' if dout_ch == 0 else '12'})  -->  {ach}{RESET}")
        else:
            print(f"  DOUT{dout_ch} (D{'13' if dout_ch == 0 else '12'})  -->  (no analog input connected)")

    if not any_found:
        print()
        print("  No connections detected.")
        print("  Check wiring or lower THRESHOLD_V if using a voltage divider.")

    print()


if __name__ == "__main__":
    main()
