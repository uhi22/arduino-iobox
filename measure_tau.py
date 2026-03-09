#!/usr/bin/env python3
"""
arduino_tau.py

Measures the RC time constant (τ) of the PWM low-pass filter on four channels.
Channel mapping: PWM1→A0, PWM2→A1, PWM3→A2, PWM4→A3.

Method (per channel):
  1. Set PWMn = 0 and wait for An to fully discharge.
  2. Step PWMn to 255 and log An continuously for --duration seconds.
  3. Fit  V(t) = V∞ · (1 − e^(−t/τ))  via least-squares linear regression
     on the linearised form  ln(V∞ − V(t)) = const − t/τ.
  4. Open an interactive browser chart with all four settling curves
     overlaid in a single plot.

Usage:
    pip install pyserial plotly
    python arduino_tau.py [--port COM16] [--duration 2.0]

Arguments (all optional):
    --port      Serial port               (default: COM16)
    --baud      Baud rate                 (default: 115200)
    --duration  Recording time after step (default: 2.0 s)

Note:
    time.perf_counter() is used throughout for timestamping because it maps
    to QueryPerformanceCounter on Windows, giving sub-microsecond resolution.
    time.monotonic() has only ~15 ms tick resolution on Windows and produces
    duplicate timestamps when readings arrive faster than one per tick.
"""

import argparse
import json
import math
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
except ImportError:
    sys.exit("plotly not found.  Run:  pip install plotly")


# ── Channel map ───────────────────────────────────────────────────────────────

# Each entry: (PWM channel number, ADC channel name)
CHANNELS = [
    (0, "A0"),
    (1, "A1"),
    (2, "A2"),
    (3, "A3"),
]

CHANNEL_COLORS = ["#E8834C", "#2ECC71", "#E74C3C", "#9B59B6"]


# ── CLI arguments ─────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="Arduino RC time constant measurement (4 channels)")
    p.add_argument("--port",     default="COM16", help="Serial port (default: COM16)")
    p.add_argument("--baud",     type=int,   default=115200, help="Baud rate (default: 115200)")
    p.add_argument("--duration", type=float, default=2.0,   help="Recording duration after step (default: 2.0 s)")
    return p.parse_args()


# ── Serial helpers ────────────────────────────────────────────────────────────

def send_pwm(ser, pwm_ch, value):
    ser.write(f"PWM{pwm_ch} = {value}\n".encode())
    ser.flush()


def read_analog_json(ser, adc_ch, timeout=1.0):
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        raw = ser.readline().decode(errors="replace").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
            if adc_ch in data:
                return data
        except json.JSONDecodeError:
            pass
    return None


def flush_input(ser, duration=0.5):
    deadline = time.perf_counter() + duration
    while time.perf_counter() < deadline:
        ser.read(ser.in_waiting or 1)


# ── Measurement ───────────────────────────────────────────────────────────────

def measure_channel(ser, pwm_ch, adc_ch, duration):
    """
    Discharge via PWMn=0, then step to 255 and record adc_ch for duration seconds.

    Two-phase sampling strategy:
      Phase 1 — Burst: immediately after the step, request READ50 in one command.
                The Arduino sends 50 readings back-to-back with no inter-command
                latency, capturing the fast exponential rise at maximum throughput.
                time.perf_counter() is used so that each reading gets a unique,
                high-resolution timestamp even when readings arrive faster than
                the ~15 ms Windows timer tick of time.monotonic().
      Phase 2 — Poll:  once the burst is consumed, continue at ~10 Hz until
                `duration` seconds have elapsed to document the settled plateau.
    """
    print(f"\n── Channel PWM{pwm_ch} → {adc_ch} {'─'*40}")
    print(f"  Discharging (PWM{pwm_ch}=0) ...")
    send_pwm(ser, pwm_ch, 0)
    time.sleep(1.5)
    flush_input(ser)

    print(f"  Stepping PWM{pwm_ch} 0 → 255, recording {adc_ch} for {duration} s ...")
    print(f"  {'t (s)':>8}  {adc_ch+' (V)':>10}")
    print(f"  {'-'*22}")

    # Step and immediately fire the burst request before any Python overhead
    send_pwm(ser, pwm_ch, 255)
    t_step = time.perf_counter()
    ser.write(b"READ50\n")
    ser.flush()

    times_rel, v_samples = [], []

    # ── Phase 1: drain the 50-reading burst ──────────────────────────────────
    for _ in range(50):
        d = read_analog_json(ser, adc_ch, timeout=2.0)
        if d and adc_ch in d:
            t_rel = round(time.perf_counter() - t_step, 4)
            v     = d[adc_ch]
            times_rel.append(t_rel)
            v_samples.append(v)
            print(f"  {t_rel:>8.4f}  {v:>10.4f}")

    # ── Phase 2: continue polling at ~10 Hz until duration expires ────────────
    deadline = t_step + duration
    while time.perf_counter() < deadline:
        ser.write(b"READ1\n")
        ser.flush()
        d = read_analog_json(ser, adc_ch, timeout=0.5)
        if d and adc_ch in d:
            t_rel = round(time.perf_counter() - t_step, 4)
            v     = d[adc_ch]
            times_rel.append(t_rel)
            v_samples.append(v)
            print(f"  {t_rel:>8.4f}  {v:>10.4f}")
        time.sleep(0.08)

    send_pwm(ser, pwm_ch, 0)
    return times_rel, v_samples


def measure_all(ser, duration):
    results = {}
    for pwm_ch, adc_ch in CHANNELS:
        times_rel, v_samples = measure_channel(ser, pwm_ch, adc_ch, duration)
        results[adc_ch] = (times_rel, v_samples)
    return results


# ── Exponential fit ───────────────────────────────────────────────────────────

def fit_tau(times_rel, v_samples):
    n = len(v_samples)
    if n < 4:
        return None, None

    # Steady-state: average of last 25% of samples
    v_inf = sum(v_samples[3*n//4:]) / len(v_samples[3*n//4:])

    # Only use points on the rising slope: above noise floor and below 99% of V∞.
    # Points at or above 99% V∞ are in the flat plateau and carry no τ information;
    # including them pulls the regression slope toward zero, grossly inflating τ.
    log_pts = [
        (t, math.log(v_inf - v))
        for t, v in zip(times_rel, v_samples)
        if t > 0 and (v_inf - v) > 1e-4 and v < 0.99 * v_inf
    ]

    if len(log_pts) < 3:
        return v_inf, None

    n_fit  = len(log_pts)
    sum_t  = sum(p[0] for p in log_pts)
    sum_y  = sum(p[1] for p in log_pts)
    sum_tt = sum(p[0]**2 for p in log_pts)
    sum_ty = sum(p[0]*p[1] for p in log_pts)
    denom  = n_fit * sum_tt - sum_t**2

    if abs(denom) < 1e-12:
        return v_inf, None

    b   = (n_fit * sum_ty - sum_t * sum_y) / denom
    tau = round(-1.0 / b, 6) if b < 0 else None
    return v_inf, tau


# ── Chart ─────────────────────────────────────────────────────────────────────

def show_plot(results, fits):
    """
    Single plot: measured voltage vs time for all four channels overlaid.
    """
    fig = go.Figure()

    for (pwm_ch, adc_ch), color in zip(CHANNELS, CHANNEL_COLORS):
        times_rel, v_samples = results[adc_ch]
        _, tau = fits[adc_ch]
        label = f"{adc_ch}  (τ = {tau*1000:.2f} ms)" if tau else adc_ch
        fig.add_trace(go.Scatter(
            x=times_rel, y=v_samples,
            mode="lines+markers",
            name=label,
            line=dict(color=color, width=2),
            marker=dict(size=4),
        ))

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    fig.update_layout(
        title=dict(text=f"RC Settling Curves — 4 channels  ·  {ts}", font=dict(size=16)),
        xaxis_title="Time (s)",
        yaxis_title="Voltage (V)",
        height=500,
        hovermode="x unified",
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, x=0),
    )

    tmp      = tempfile.NamedTemporaryFile(suffix=".html", prefix="arduino_tau_", delete=False)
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

    results = measure_all(ser, args.duration)
    ser.close()

    fits = {}
    for _, adc_ch in CHANNELS:
        times_rel, v_samples = results[adc_ch]
        if not v_samples:
            print(f"WARNING: No samples received for {adc_ch} — check wiring.")
            fits[adc_ch] = (None, None)
        else:
            fits[adc_ch] = fit_tau(times_rel, v_samples)

    # ── Summary table ─────────────────────────────────────────────────────────
    print("\n── RC Time Constants ─────────────────────────────────────────────")
    print(f"  {'Channel':<10} {'V∞ (V)':>10} {'τ (ms)':>10} {'5τ (ms)':>10}")
    print(f"  {'-'*44}")
    for pwm_ch, adc_ch in CHANNELS:
        v_inf, tau = fits[adc_ch]
        v_str   = f"{v_inf:.4f}"    if v_inf else "  n/a  "
        tau_str = f"{tau*1000:.2f}" if tau   else "  n/a  "
        tau5str = f"{tau*5000:.1f}" if tau   else "  n/a  "
        print(f"  PWM{pwm_ch}→{adc_ch}    {v_str:>10} {tau_str:>10} {tau5str:>10}")
    print("──────────────────────────────────────────────────────────────────")

    print("\nBuilding chart ...")
    show_plot(results, fits)


if __name__ == "__main__":
    main()