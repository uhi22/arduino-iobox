#!/usr/bin/env python3
"""
arduino_pwm_logger.py

Two-phase adaptive sweep to characterise a switching circuit:

  Phase 1 — Coarse ramp (0→255→0, large steps, fast dwell)
             Automatically detects the PWM range containing the transition.

  Phase 2 — Fine ramp (narrow window ±margin around transition, step=1,
             longer dwell for RC settling)
             Run in both directions to reveal hysteresis.

  --measure-tau mode — Steps PWM 0→255, logs A0 continuously for
             --tau-duration seconds, fits an exponential to determine τ.
             Opens a dedicated settling curve plot in the browser.

Usage:
    pip install pyserial plotly
    python arduino_pwm_logger.py [options]
    python arduino_pwm_logger.py --measure-tau

Arguments (all optional):
    --port          Serial port            (default: COM16)
    --baud          Baud rate              (default: 115200)
    --coarse-step   PWM step, coarse phase (default: 10)
    --coarse-dwell  Dwell per step, coarse (default: 1.2 s = 5τ,  τ=224 ms)
    --fine-step     PWM step, fine phase   (default: 1)
    --fine-dwell    Dwell per step, fine   (default: 1.2 s = 5τ,  τ=224 ms)
    --margin        Extra PWM steps around detected transition (default: 30)
    --measure-tau   Run RC time constant measurement instead of sweep
    --tau-duration  Seconds to record settling curve (default: 2.0 s)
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
    p = argparse.ArgumentParser(description="Arduino adaptive PWM sweep logger")
    p.add_argument("--port",         default="COM16",  help="Serial port (default: COM16)")
    p.add_argument("--baud",         type=int,   default=115200, help="Baud rate (default: 115200)")
    p.add_argument("--coarse-step",  type=int,   default=10,   help="PWM increment, coarse sweep (default: 10)")
    p.add_argument("--coarse-dwell", type=float, default=1.2,  help="Dwell per step, coarse sweep (default: 1.2 s = 5τ)")
    p.add_argument("--fine-step",    type=int,   default=1,    help="PWM increment, fine sweep (default: 1)")
    p.add_argument("--fine-dwell",   type=float, default=1.2,  help="Dwell per step, fine sweep (default: 1.2 s = 5τ)")
    p.add_argument("--margin",       type=int,   default=30,   help="PWM steps margin around transition (default: 30)")
    p.add_argument("--measure-tau",  action="store_true",       help="Run RC time constant measurement mode")
    p.add_argument("--tau-duration", type=float, default=2.0,   help="Recording duration for tau measurement (default: 2.0 s)")
    return p.parse_args()


# ── Serial helpers ────────────────────────────────────────────────────────────

def send_pwm(ser, channel, value):
    ser.write(f"PWM{channel} = {value}\n".encode())
    ser.flush()


def read_analog_json(ser, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        raw = ser.readline().decode(errors="replace").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
            if "A0" in data:
                return data
        except json.JSONDecodeError:
            pass
    return None


def flush_input(ser, duration=0.5):
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        ser.read(ser.in_waiting or 1)


def sample(ser, n=3):
    """Request n analog readings via READ command, return averaged (a0, a1)."""
    ser.write(f"READ{n}\n".encode())
    ser.flush()
    s0, s1 = [], []
    for _ in range(n):
        d = read_analog_json(ser)
        if d:
            s0.append(d["A0"])
            s1.append(d["A1"])
    a0 = sum(s0) / len(s0) if s0 else float("nan")
    a1 = sum(s1) / len(s1) if s1 else float("nan")
    return round(a0, 4), round(a1, 4)


# ── Measurement ───────────────────────────────────────────────────────────────

def measure_ramp(ser, pwm_values, t_start, dwell, label, n_samples=3):
    """Sweep through pwm_values, return data lists."""
    timestamps, pwm_out, a0_out, a1_out = [], [], [], []
    print(f"\n--- {label} ---")
    print(f"{'Time (s)':>10}  {'PWM':>6}  {'A0 (V)':>10}  {'A1 (V)':>10}")
    print("-" * 44)

    for pwm in pwm_values:
        send_pwm(ser, 1, pwm)
        time.sleep(dwell)
        a0, a1 = sample(ser, n_samples)
        t = round(time.monotonic() - t_start, 3)
        timestamps.append(t)
        pwm_out.append(pwm)
        a0_out.append(a0)
        a1_out.append(a1)
        print(f"{t:>10.2f}  {pwm:>6}  {a0:>10.4f}  {a1:>10.4f}")

    return timestamps, pwm_out, a0_out, a1_out


def find_transition_pwm(pwm_list, a1_list, direction):
    """
    Return the PWM value where A1 crosses 2.5 V.
    direction: 'fall' (rising PWM) or 'rise' (falling PWM).
    """
    for i in range(len(a1_list) - 1):
        if direction == "fall" and a1_list[i] > 2.5 > a1_list[i+1]:
            return (pwm_list[i] + pwm_list[i+1]) // 2
        if direction == "rise" and a1_list[i] < 2.5 < a1_list[i+1]:
            return (pwm_list[i] + pwm_list[i+1]) // 2
    return None


# ── Auto-zoom helper ──────────────────────────────────────────────────────────

def switching_range(a0_up, a1_up, a0_dn, a1_dn, margin=0.1):
    transition_a0 = [
        a0 for a0, a1 in zip(a0_up + a0_dn, a1_up + a1_dn)
        if 0.5 < a1 < 4.0
    ]
    if not transition_a0:
        return None, None
    return max(0, min(transition_a0) - margin), min(5.5, max(transition_a0) + margin)


# ── Chart ─────────────────────────────────────────────────────────────────────

def build_and_show(coarse_up, coarse_dn, fine_up, fine_dn, window):
    UP_COARSE = "#A8C8E8"
    DN_COARSE = "#A8B8C8"
    UP_A0     = "#E8834C"
    DN_A0     = "#A04000"
    UP_A1     = "#9B59B6"
    DN_A1     = "#5B2C6F"
    UP_FINE   = "#E84C4C"
    DN_FINE   = "#8B0000"

    fig = make_subplots(
        rows=2, cols=2,
        column_widths=[0.55, 0.45],
        row_heights=[0.5, 0.5],
        vertical_spacing=0.12,
        horizontal_spacing=0.12,
        subplot_titles=(
            "PWM1 over Time",
            "A1 vs. A0  —  fine sweep (hysteresis)",
            "A0 & A1 over Time",
            "",
        ),
        specs=[
            [{"type": "scatter"}, {"type": "scatter", "rowspan": 2}],
            [{"type": "scatter"}, None],
        ],
    )

    # ── Top-left: PWM vs time (coarse + fine) ────────────────────────────────
    for d, color, name in [
        (coarse_up, UP_COARSE, "Coarse up"),
        (coarse_dn, DN_COARSE, "Coarse down"),
        (fine_up,   UP_FINE,   "Fine up"),
        (fine_dn,   DN_FINE,   "Fine down"),
    ]:
        fig.add_trace(go.Scatter(
            x=d["timestamps"], y=d["pwm"], mode="lines", name=name,
            line=dict(color=color, width=2),
        ), row=1, col=1)

    # ── Bottom-left: voltages vs time ─────────────────────────────────────────
    for d, color, name in [
        (coarse_up, UP_A0,  "A0 coarse up"),
        (coarse_dn, DN_A0,  "A0 coarse dn"),
        (fine_up,   "#FF6600", "A0 fine up"),
        (fine_dn,   "#CC3300", "A0 fine dn"),
    ]:
        fig.add_trace(go.Scatter(
            x=d["timestamps"], y=d["a0"], mode="lines", name=name,
            line=dict(color=color, width=1.5),
        ), row=2, col=1)
    for d, color, name in [
        (coarse_up, UP_A1,  "A1 coarse up"),
        (coarse_dn, DN_A1,  "A1 coarse dn"),
        (fine_up,   "#CC44FF", "A1 fine up"),
        (fine_dn,   "#660099", "A1 fine dn"),
    ]:
        fig.add_trace(go.Scatter(
            x=d["timestamps"], y=d["a1"], mode="lines", name=name,
            line=dict(color=color, width=1.5, dash="dot"),
        ), row=2, col=1)

    # ── Right: XY — fine sweep only, zoomed ──────────────────────────────────
    fig.add_trace(go.Scatter(
        x=fine_up["a0"], y=fine_up["a1"],
        mode="lines+markers", name="Fine rising",
        line=dict(color=UP_FINE, width=2),
        marker=dict(size=6, symbol="arrow-up", angleref="previous"),
    ), row=1, col=2)
    fig.add_trace(go.Scatter(
        x=fine_dn["a0"], y=fine_dn["a1"],
        mode="lines+markers", name="Fine falling",
        line=dict(color=DN_FINE, width=2, dash="dash"),
        marker=dict(size=6, symbol="arrow-down", angleref="previous"),
    ), row=1, col=2)

    # Auto-zoom XY to fine transition region
    x_min, x_max = switching_range(fine_up["a0"], fine_up["a1"],
                                   fine_dn["a0"], fine_dn["a1"], margin=0.05)
    if x_min is not None:
        fig.update_xaxes(range=[x_min, x_max], row=1, col=2)
        fig.update_yaxes(range=[-0.2, 5.2],    row=1, col=2)

    # Add vertical annotation for detected window
    if window:
        for v, label in [(window[0], "win low"), (window[1], "win high")]:
            fig.add_vline(x=v / 255 * 5.0, line=dict(color="grey", dash="dot", width=1),
                          row=1, col=2)  # approximate A0 position

    # ── Axis labels ───────────────────────────────────────────────────────────
    fig.update_xaxes(title_text="Time (s)",          row=1, col=1)
    fig.update_xaxes(title_text="Time (s)",          row=2, col=1)
    fig.update_xaxes(title_text="A0 (V)",            row=1, col=2)
    fig.update_yaxes(title_text="PWM (0–255)",       range=[-10, 265], row=1, col=1)
    fig.update_yaxes(title_text="Voltage (V)",       range=[-0.1, 5.5], row=2, col=1)
    fig.update_yaxes(title_text="A1 (V)",            row=1, col=2)

    fig.update_layout(
        title=dict(
            text=f"Adaptive PWM Sweep  —  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            font=dict(size=18),
        ),
        height=720,
        hovermode="closest",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="left", x=0,
                    font=dict(size=10)),
        template="plotly_white",
    )

    tmp = tempfile.NamedTemporaryFile(suffix=".html", prefix="arduino_pwm_", delete=False)
    out_path = Path(tmp.name)
    fig.write_html(str(out_path), include_plotlyjs="cdn")
    print(f"\nChart written to {out_path}")
    webbrowser.open(out_path.as_uri())
    print("Browser opened.")




# ── RC time constant measurement ──────────────────────────────────────────────

def measure_tau(ser, duration, t_start):
    """
    Step PWM1 from 0 to 255, then record A0 continuously for `duration`
    seconds. Returns (times_rel, a0_values) where times_rel[0] ≈ 0.
    """
    import math

    # Ensure filter starts fully discharged
    send_pwm(ser, 1, 0)
    time.sleep(1.0)
    flush_input(ser)

    print("\n--- τ measurement: stepping PWM 0 → 255 ---")
    print(f"Recording A0 for {duration} s ...")

    # Fire the step
    send_pwm(ser, 1, 255)
    t_step = time.monotonic()

    times_rel, a0_vals = [], []
    deadline = t_step + duration
    while time.monotonic() < deadline:
        d = read_analog_json(ser, timeout=0.5)
        if d:
            t_rel = round(time.monotonic() - t_step, 4)
            times_rel.append(t_rel)
            a0_vals.append(d["A0"])
            print(f"  t={t_rel:6.3f}s  A0={d['A0']:.4f} V")

    send_pwm(ser, 1, 0)   # reset

    # ── Fit V(t) = V_inf * (1 - exp(-t/tau)) ────────────────────────────────
    # Use V_inf = last quartile average as steady-state estimate
    n = len(a0_vals)
    if n < 4:
        print("Not enough samples for fit.")
        return times_rel, a0_vals, None, None

    v_inf = sum(a0_vals[3*n//4:]) / len(a0_vals[3*n//4:])
    v0    = a0_vals[0]

    # Linear regression on ln(V_inf - V(t)) = ln(V_inf - V0) - t/tau
    # Only use points where (v_inf - v) > 0 and t > 0
    log_pts = [(t, math.log(v_inf - v))
               for t, v in zip(times_rel, a0_vals)
               if t > 0 and (v_inf - v) > 1e-4]

    if len(log_pts) < 3:
        print("Too few valid points for exponential fit.")
        return times_rel, a0_vals, v_inf, None

    # Least-squares fit of  y = a + b*t  →  tau = -1/b
    n_fit = len(log_pts)
    sum_t  = sum(p[0] for p in log_pts)
    sum_y  = sum(p[1] for p in log_pts)
    sum_tt = sum(p[0]**2 for p in log_pts)
    sum_ty = sum(p[0]*p[1] for p in log_pts)
    denom  = n_fit * sum_tt - sum_t**2
    if abs(denom) < 1e-12:
        return times_rel, a0_vals, v_inf, None

    b = (n_fit * sum_ty - sum_t * sum_y) / denom
    tau = round(-1.0 / b, 5) if b < 0 else None

    return times_rel, a0_vals, v_inf, tau


def show_tau_plot(times_rel, a0_vals, v_inf, tau):
    """Open an interactive settling curve plot with the exponential fit overlay."""
    import math

    fig = make_subplots(
        rows=1, cols=2,
        column_widths=[0.6, 0.4],
        subplot_titles=(
            "A0 Settling Curve  (step PWM 0→255)",
            "Linearised fit  ln(V∞ − V(t))",
        ),
    )

    # Raw data
    fig.add_trace(go.Scatter(
        x=times_rel, y=a0_vals,
        mode="lines+markers", name="A0 measured",
        line=dict(color="#E8834C", width=2), marker=dict(size=4),
    ), row=1, col=1)

    # Fitted curve
    if tau and v_inf:
        t_fit = [i * max(times_rel) / 200 for i in range(201)]
        v_fit = [v_inf * (1 - math.exp(-t / tau)) for t in t_fit]
        fig.add_trace(go.Scatter(
            x=t_fit, y=v_fit,
            mode="lines", name=f"Fit  τ={tau*1000:.1f} ms",
            line=dict(color="#2196F3", width=2, dash="dash"),
        ), row=1, col=1)

        # τ annotation lines
        tau_v = v_inf * (1 - math.exp(-1))   # V at t=τ  ≈ 63.2% of V∞
        fig.add_shape(type="line", x0=tau, x1=tau, y0=0, y1=tau_v,
                      line=dict(color="grey", dash="dot"), row=1, col=1)
        fig.add_shape(type="line", x0=0, x1=tau, y0=tau_v, y1=tau_v,
                      line=dict(color="grey", dash="dot"), row=1, col=1)
        fig.add_annotation(x=tau, y=tau_v / 2,
                           text=f"τ = {tau*1000:.1f} ms", showarrow=False,
                           xanchor="left", font=dict(color="grey"), row=1, col=1)

    # Linearised plot  ln(V∞ - V) vs t
    log_pts = [(t, math.log(v_inf - v))
               for t, v in zip(times_rel, a0_vals)
               if t > 0 and (v_inf - v) > 1e-4]
    if log_pts:
        fig.add_trace(go.Scatter(
            x=[p[0] for p in log_pts],
            y=[p[1] for p in log_pts],
            mode="markers", name="ln(V∞−V)",
            marker=dict(color="#9B59B6", size=4),
        ), row=1, col=2)
        if tau:
            # Regression line
            b = -1 / tau
            a = sum(p[1] for p in log_pts) / len(log_pts) - b * sum(p[0] for p in log_pts) / len(log_pts)
            t0, t1 = log_pts[0][0], log_pts[-1][0]
            fig.add_trace(go.Scatter(
                x=[t0, t1], y=[a + b*t0, a + b*t1],
                mode="lines", name="Linear fit",
                line=dict(color="#2196F3", width=2),
            ), row=1, col=2)

    fig.update_xaxes(title_text="Time (s)", row=1, col=1)
    fig.update_xaxes(title_text="Time (s)", row=1, col=2)
    fig.update_yaxes(title_text="A0 Voltage (V)", row=1, col=1)
    fig.update_yaxes(title_text="ln(V∞ − V(t))", row=1, col=2)

    title = f"RC Time Constant  —  τ = {tau*1000:.1f} ms" if tau else "RC Time Constant Measurement"
    fig.update_layout(
        title=dict(text=title, font=dict(size=18)),
        height=480,
        hovermode="x unified",
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, x=0),
    )

    tmp = tempfile.NamedTemporaryFile(suffix=".html", prefix="arduino_tau_", delete=False)
    out_path = Path(tmp.name)
    fig.write_html(str(out_path), include_plotlyjs="cdn")
    print(f"Chart written to {out_path}")
    webbrowser.open(out_path.as_uri())
    print("Browser opened.")

# ── Main ─────────────────────────────────────────────────────────────────────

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
    t_start = time.monotonic()

    # ── τ measurement mode ────────────────────────────────────────────────────
    if args.measure_tau:
        times_rel, a0_vals, v_inf, tau = measure_tau(ser, args.tau_duration, t_start)
        ser.close()
        print("\n── RC Time Constant ─────────────────────────────")
        if v_inf: print(f"  V∞ (steady-state A0) : {v_inf:.4f} V")
        if tau:
            print(f"  τ                    : {tau*1000:.2f} ms")
            print(f"  5τ (settle to 99.3%) : {tau*5000:.1f} ms")
            print(f"  Recommended dwell    : {tau*5*1000:.0f} ms  (5τ)")
        else:
            print("  Could not determine τ — check signal quality.")
        print("─────────────────────────────────────────────────")
        print("\nBuilding chart ...")
        show_tau_plot(times_rel, a0_vals, v_inf, tau)
        return

    # ── Phase 1: coarse sweep up ──────────────────────────────────────────────
    coarse_pwm_up = list(range(0, 256, args.coarse_step))
    if coarse_pwm_up[-1] != 255:
        coarse_pwm_up.append(255)

    ts, pwm, a0, a1 = measure_ramp(
        ser, coarse_pwm_up, t_start, args.coarse_dwell,
        "Phase 1a — Coarse UP (0→255)", n_samples=1)
    coarse_up = dict(timestamps=ts, pwm=pwm, a0=a0, a1=a1)

    # Detect transition on rising ramp
    t_off_pwm = find_transition_pwm(pwm, a1, "fall")
    if t_off_pwm is None:
        print("WARNING: no transition found on coarse up-ramp — check wiring.")
        t_off_pwm = 128

    # ── Phase 1b: coarse sweep down ───────────────────────────────────────────
    coarse_pwm_dn = list(reversed(coarse_pwm_up))

    ts, pwm, a0, a1 = measure_ramp(
        ser, coarse_pwm_dn, t_start, args.coarse_dwell,
        "Phase 1b — Coarse DOWN (255→0)", n_samples=1)
    coarse_dn = dict(timestamps=ts, pwm=pwm, a0=a0, a1=a1)

    t_on_pwm = find_transition_pwm(pwm, a1, "rise")
    if t_on_pwm is None:
        t_on_pwm = t_off_pwm

    # ── Compute fine window ───────────────────────────────────────────────────
    win_lo = max(0,   min(t_off_pwm, t_on_pwm) - args.margin)
    win_hi = min(255, max(t_off_pwm, t_on_pwm) + args.margin)
    est_duration = (win_hi - win_lo) / args.fine_step * args.fine_dwell * 2
    print(f"\nTransition detected: UP PWM≈{t_off_pwm},  DOWN PWM≈{t_on_pwm}")
    print(f"Fine sweep window  : PWM {win_lo}–{win_hi}  (±{args.margin} margin)")
    print(f"Estimated time     : {win_hi - win_lo + 1} steps × {args.fine_dwell} s × 2 dirs"
          f"  ≈  {est_duration:.0f} s")

    # ── Phase 2: fine sweep up ────────────────────────────────────────────────
    fine_pwm_up = list(range(win_lo, win_hi + 1, args.fine_step))

    # Set PWM to start of window and pause for RC to settle
    send_pwm(ser, 1, win_lo)
    time.sleep(1.0)
    flush_input(ser)

    ts, pwm, a0, a1 = measure_ramp(
        ser, fine_pwm_up, t_start, args.fine_dwell,
        f"Phase 2a — Fine UP ({win_lo}→{win_hi})", n_samples=5)
    fine_up = dict(timestamps=ts, pwm=pwm, a0=a0, a1=a1)

    # ── Phase 2: fine sweep down ──────────────────────────────────────────────
    fine_pwm_dn = list(reversed(fine_pwm_up))

    send_pwm(ser, 1, win_hi)
    time.sleep(1.0)
    flush_input(ser)

    ts, pwm, a0, a1 = measure_ramp(
        ser, fine_pwm_dn, t_start, args.fine_dwell,
        f"Phase 2b — Fine DOWN ({win_hi}→{win_lo})", n_samples=5)
    fine_dn = dict(timestamps=ts, pwm=pwm, a0=a0, a1=a1)

    ser.close()

    # ── Report thresholds ─────────────────────────────────────────────────────
    def find_threshold_v(a0_list, a1_list, direction):
        for i in range(len(a1_list) - 1):
            if direction == "fall" and a1_list[i] > 2.5 > a1_list[i+1]:
                return round((a0_list[i] + a0_list[i+1]) / 2, 4)
            if direction == "rise" and a1_list[i] < 2.5 < a1_list[i+1]:
                return round((a0_list[i] + a0_list[i+1]) / 2, 4)
        return None

    t_off_v = find_threshold_v(fine_up["a0"], fine_up["a1"], "fall")
    t_on_v  = find_threshold_v(fine_dn["a0"], fine_dn["a1"], "rise")

    print("\n── Switching thresholds (fine sweep) ────────────")
    if t_off_v: print(f"  Switch-OFF (A0 rising) : {t_off_v:.4f} V")
    if t_on_v:  print(f"  Switch-ON  (A0 falling): {t_on_v:.4f} V")
    if t_off_v and t_on_v:
        print(f"  Hysteresis band        : {abs(t_off_v - t_on_v):.4f} V")
    print("─────────────────────────────────────────────────")

    print("\nMeasurement complete. Building chart ...")
    build_and_show(coarse_up, coarse_dn, fine_up, fine_dn,
                   window=(win_lo, win_hi))


if __name__ == "__main__":
    main()
