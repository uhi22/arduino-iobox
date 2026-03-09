#!/usr/bin/env python3
"""
transfer_function.py

Measures the DC transfer functions PWM0→A0, A1, A2 by sweeping
the PWM0 duty cycle from 0 to 255 and back, waiting for the RC filters
to settle at each step before recording A0, A1 and A2.

Displays two plots in the browser:
  1. PWM duty cycle, A0, A1 and A2 voltage vs time
  2. A1 vs A0 and A2 vs A0 (X-Y transfer curves)

Usage:
    pip install pyserial plotly
    python transfer_function.py [--port COM16] [--steps 80] [--settle 0.5]

Arguments (all optional):
    --port      Serial port                        (default: COM16)
    --baud      Baud rate                          (default: 115200)
    --steps     Number of PWM steps in sweep       (default: 80)
    --settle    Settle time per step in seconds    (default: 0.5 s)
"""

import argparse
import json
import time
import sys
import tempfile
import webbrowser
from datetime import datetime
from pathlib import Path

try:
    import serial
except ImportError:
    sys.exit("pyserial not found.  Run:  pip install pyserial")

try:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
except ImportError:
    sys.exit("plotly not found.  Run:  pip install plotly")


# ── CLI arguments ─────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="DC transfer function sweep PWM0 → A0 / A1 / A2")
    p.add_argument("--port",   default="COM16", help="Serial port (default: COM16)")
    p.add_argument("--baud",   type=int, default=115200, help="Baud rate (default: 115200)")
    p.add_argument("--steps",  type=int, default=80,
                   help="Number of PWM steps in each sweep direction (default: 80)")
    p.add_argument("--settle", type=float, default=0.5,
                   help="Settle time per step in seconds (default: 0.5 s)")
    return p.parse_args()


# ── Serial helpers ────────────────────────────────────────────────────────────

def send_pwm(ser, pwm_ch, value):
    ser.write(f"PWM{pwm_ch} = {value}\n".encode())
    ser.flush()


def read_analog_json(ser, timeout=1.0):
    """Read lines until a valid JSON object containing A0, A1 and A2 is found."""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        raw = ser.readline().decode(errors="replace").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
            if "A0" in data and "A1" in data and "A2" in data:
                return data
        except json.JSONDecodeError:
            pass
    return None


def flush_input(ser, duration=0.5):
    deadline = time.perf_counter() + duration
    while time.perf_counter() < deadline:
        ser.read(ser.in_waiting or 1)


# ── Sweep ─────────────────────────────────────────────────────────────────────

def sweep(ser, steps, settle):
    """
    Sweep PWM0 from 0→255→0 in `steps` increments.
    At each step, wait `settle` seconds for all RC filters to settle,
    then take one averaged reading (3 samples) to reduce ADC noise.
    Returns (times, pwm_values, a0_values, a1_values, a2_values).
    """
    pwm_levels_up   = [round(i * 255 / (steps - 1)) for i in range(steps)]
    pwm_levels_down = pwm_levels_up[-2:0:-1]
    pwm_levels      = pwm_levels_up + pwm_levels_down

    times, pwm_vals, a0_vals, a1_vals, a2_vals = [], [], [], [], []

    print(f"\n{'PWM':>6}  {'t (s)':>8}  {'A0 (V)':>10}  {'A1 (V)':>10}  {'A2 (V)':>10}")
    print("-" * 54)

    t_start = time.perf_counter()

    for pwm in pwm_levels:
        send_pwm(ser, 0, pwm)
        time.sleep(settle)

        # Average 3 back-to-back readings to reduce ADC noise
        a0_acc, a1_acc, a2_acc, count = 0.0, 0.0, 0.0, 0
        for _ in range(3):
            ser.write(b"READ1\n")
            ser.flush()
            d = read_analog_json(ser, timeout=1.0)
            if d:
                a0_acc += d["A0"]
                a1_acc += d["A1"]
                a2_acc += d["A2"]
                count  += 1

        if count == 0:
            print(f"  WARNING: no reading at PWM={pwm}, skipping.")
            continue

        t_rel = round(time.perf_counter() - t_start, 3)
        a0    = round(a0_acc / count, 4)
        a1    = round(a1_acc / count, 4)
        a2    = round(a2_acc / count, 4)

        times.append(t_rel)
        pwm_vals.append(pwm)
        a0_vals.append(a0)
        a1_vals.append(a1)
        a2_vals.append(a2)

        print(f"  {pwm:>4}  {t_rel:>8.3f}  {a0:>10.4f}  {a1:>10.4f}  {a2:>10.4f}")

    send_pwm(ser, 0, 0)
    return times, pwm_vals, a0_vals, a1_vals, a2_vals


# ── Chart ─────────────────────────────────────────────────────────────────────

def show_plot(times, pwm_vals, a0_vals, a1_vals, a2_vals):
    """
    Two-panel plot:
      Left  — PWM duty cycle, A0, A1 and A2 voltages vs time
      Right — A1 vs A0 and A2 vs A0 (X-Y transfer curves, up/down sweep)
    """
    fig = make_subplots(
        rows=1, cols=2,
        column_widths=[0.55, 0.45],
        subplot_titles=(
            "PWM0, A0, A1 and A2 over time",
            "Transfer curves  A0 → A1 and A0 → A2",
        ),
    )

    # Scale PWM 0–255 to 0–5 V for visual comparison with analog voltages
    pwm_v = [p * 5.0 / 255 for p in pwm_vals]

    # Find split index between up and down sweep
    max_idx = pwm_vals.index(max(pwm_vals))

    # ── Left: time-domain traces ──────────────────────────────────────────────
    fig.add_trace(go.Scatter(
        x=times, y=pwm_v,
        mode="lines+markers", name="PWM0 (scaled to V)",
        line=dict(color="#888888", width=1.5, dash="dot"),
        marker=dict(size=4),
    ), row=1, col=1)

    fig.add_trace(go.Scatter(
        x=times, y=a0_vals,
        mode="lines+markers", name="A0",
        line=dict(color="#E8834C", width=2),
        marker=dict(size=4),
    ), row=1, col=1)

    fig.add_trace(go.Scatter(
        x=times, y=a1_vals,
        mode="lines+markers", name="A1",
        line=dict(color="#2ECC71", width=2),
        marker=dict(size=4),
    ), row=1, col=1)

    fig.add_trace(go.Scatter(
        x=times, y=a2_vals,
        mode="lines+markers", name="A2",
        line=dict(color="#9B59B6", width=2),
        marker=dict(size=4),
    ), row=1, col=1)

    # ── Right: X-Y transfer curves ────────────────────────────────────────────

    # A1 vs A0 — up sweep
    fig.add_trace(go.Scatter(
        x=a0_vals[:max_idx + 1], y=a1_vals[:max_idx + 1],
        mode="lines+markers", name="A1 vs A0 (up)",
        line=dict(color="#2ECC71", width=2),
        marker=dict(size=4),
    ), row=1, col=2)

    # A1 vs A0 — down sweep
    fig.add_trace(go.Scatter(
        x=a0_vals[max_idx:], y=a1_vals[max_idx:],
        mode="lines+markers", name="A1 vs A0 (down)",
        line=dict(color="#2ECC71", width=2, dash="dash"),
        marker=dict(size=4),
    ), row=1, col=2)

    # A2 vs A0 — up sweep
    fig.add_trace(go.Scatter(
        x=a0_vals[:max_idx + 1], y=a2_vals[:max_idx + 1],
        mode="lines+markers", name="A2 vs A0 (up)",
        line=dict(color="#9B59B6", width=2),
        marker=dict(size=4),
    ), row=1, col=2)

    # A2 vs A0 — down sweep
    fig.add_trace(go.Scatter(
        x=a0_vals[max_idx:], y=a2_vals[max_idx:],
        mode="lines+markers", name="A2 vs A0 (down)",
        line=dict(color="#9B59B6", width=2, dash="dash"),
        marker=dict(size=4),
    ), row=1, col=2)

    # ── Labels & layout ───────────────────────────────────────────────────────
    fig.update_xaxes(title_text="Time (s)",   row=1, col=1)
    fig.update_yaxes(title_text="Voltage (V)", row=1, col=1)
    fig.update_xaxes(title_text="A0 (V)",     row=1, col=2)
    fig.update_yaxes(title_text="A1, A2 (V)", row=1, col=2)

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    fig.update_layout(
        title=dict(text=f"DC Transfer Function  PWM0 → A0 / A1 / A2  ·  {ts}", font=dict(size=16)),
        height=520,
        hovermode="x unified",
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, x=0),
    )

    tmp      = tempfile.NamedTemporaryFile(suffix=".html", prefix="transfer_fn_", delete=False)
    out_path = Path(tmp.name)
    fig.write_html(str(out_path), include_plotlyjs="cdn")
    print(f"\nChart written to {out_path}")
    webbrowser.open(out_path.as_uri())
    print("Browser opened.")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    args = parse_args()

    print(f"Connecting to {args.port} at {args.baud} baud ...")
    try:
        ser = serial.Serial(args.port, args.baud, timeout=1)
    except serial.SerialException as e:
        sys.exit(f"Cannot open port: {e}")

    print("Waiting for Arduino to boot ...")
    time.sleep(2)
    flush_input(ser)

    print("Discharging filters (PWM0=0) ...")
    send_pwm(ser, 0, 0)
    time.sleep(1.5)
    flush_input(ser)

    times, pwm_vals, a0_vals, a1_vals, a2_vals = sweep(ser, args.steps, args.settle)
    ser.close()

    if not times:
        sys.exit("No samples received — check wiring and serial port.")

    print("\nBuilding chart ...")
    show_plot(times, pwm_vals, a0_vals, a1_vals, a2_vals)


if __name__ == "__main__":
    main()